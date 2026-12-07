"""Publish only ranked chart membership, independently of artwork locks."""
import os,json,base64,concurrent.futures,time
from datetime import datetime,timezone
import requests
TMDB="https://api.themoviedb.org/3"
API="https://api.github.com/repos/Junior2237/rex-poster-test"
FILE="apple_tv_combined_rankings.json"
HEAD={"Authorization":"Bearer "+os.environ["TMDB_TOKEN"].strip(),"Accept":"application/json"}
PUB={"Authorization":"Bearer "+os.environ["PUBLISH_TOKEN"].strip(),"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28"}
SCAN_PAGES=160
CHARTS=(("trending-movies","trending/movie/day","movie"),("trending-tv","trending/tv/day","tv"),("popular-movies","movie/popular","movie"),("popular-tv","tv/popular","tv"))
def get(url,headers,params=None):
    attempts=5
    for attempt in range(attempts):
        try:
            r=requests.get(url,headers=headers,params=params,timeout=20)
        except requests.exceptions.SSLError:
            raise
        except (requests.exceptions.ConnectionError,requests.exceptions.Timeout) as error:
            if attempt+1==attempts:
                raise
            reason=type(error).__name__
        else:
            if (r.status_code not in (408,429) and r.status_code<500) or attempt+1==attempts:
                r.raise_for_status()
                return r.json()
            reason=f"HTTP {r.status_code}"
        page=(params or {}).get("page")
        delay=2**(attempt+1)
        print(f"RANKINGS_FETCH_RETRY: {url} page={page}: {reason}; retrying in {delay}s",flush=True)
        time.sleep(delay)
def fetch_chart(spec):
    label,endpoint,kind=spec
    rows=[];seen=set()
    for page in range(1,SCAN_PAGES+1):
        data=get(TMDB+"/"+endpoint,HEAD,{"language":"en-US","page":page})
        items=data.get("results",[])
        if not items:break
        for row in items:
            ident=row.get("id")
            if not isinstance(ident,int) or ident<=0 or ident in seen:continue
            seen.add(ident)
            rows.append({"id":ident,"media_type":kind,"title":row.get("title") or row.get("name") or "Untitled","release_date":row.get("release_date") or row.get("first_air_date") or "","chart":label,"chartRank":len(rows)+1})
        if page>=data.get("total_pages",SCAN_PAGES):break
    return label,rows
def merge_charts(feeds):
    merged=[];seen=set()
    for i in range(max((len(x) for x in feeds),default=0)):
        for feed in feeds:
            if i>=len(feed):continue
            row=feed[i];key=(row["media_type"],row["id"])
            if key in seen:continue
            seen.add(key);merged.append(row)
    return merged
def publish_rankings(out):
    endpoint=API+"/contents/"+FILE
    generated_at=datetime.now(timezone.utc)
    encoded=base64.b64encode((json.dumps({**out,"generatedAt":generated_at.isoformat()},separators=(",",":"),ensure_ascii=False)+"\n").encode()).decode()
    for attempt in range(5):
        r=requests.get(endpoint,headers=PUB,params={"ref":"main"},timeout=30)
        sha=None
        if r.status_code==200:
            entry=r.json();sha=entry["sha"]
            content=entry.get("content")
            if not content:
                content=get(API+"/git/blobs/"+sha,PUB)["content"]
            previous=json.loads(base64.b64decode(content))
            if all(previous.get(key)==value for key,value in out.items()):
                return "RANKINGS_UNCHANGED"
            if attempt and all(key in previous for key in out):
                try:
                    newer=datetime.fromisoformat(previous.get("generatedAt",""))
                    if newer.tzinfo is not None and newer>generated_at:
                        return "RANKINGS_ALREADY_REFRESHED"
                except (TypeError,ValueError):
                    pass
        elif r.status_code!=404:
            r.raise_for_status()
        payload={"message":"Refresh combined Apple TV rankings","content":encoded,"branch":"main"}
        if sha:payload["sha"]=sha
        r=requests.put(endpoint,headers=PUB,json=payload,timeout=30)
        if r.status_code==409 and attempt<4:
            print("RANKINGS_PUBLISH_CONFLICT: rereading the destination before retry",flush=True)
            time.sleep(2**attempt)
            continue
        r.raise_for_status()
        return "RANKINGS_PUBLISHED"
assert [r["id"] for r in merge_charts([[{"id":1,"media_type":"movie"},{"id":3,"media_type":"movie"}],[{"id":2,"media_type":"tv"},{"id":1,"media_type":"movie"}]])]==[1,2,3]
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
    fetched=list(pool.map(fetch_chart,CHARTS))
counts={label:len(feed) for label,feed in fetched}
if any(not count for count in counts.values()):raise RuntimeError("Incomplete charts; retain previous ranking")
rows=merge_charts([feed for _,feed in fetched])
out={"schemaVersion":1,"scanPages":SCAN_PAGES,"chart":"tmdb/combined-trending-popular","chartCounts":counts,"chartRows":rows}
print(publish_rankings(out),len(rows),counts,flush=True)
