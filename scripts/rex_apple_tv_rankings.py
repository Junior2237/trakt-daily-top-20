"""Publish only ranked chart membership, independently of artwork locks."""
import os,json,base64,concurrent.futures,time
from datetime import datetime,timezone
import requests
TMDB="https://api.themoviedb.org/3"
API="https://api.github.com/repos/Junior2237/rex-poster-test"
FILE="apple_tv_combined_rankings.json"
HEAD={"Authorization":"Bearer "+os.environ["TMDB_TOKEN"].strip(),"Accept":"application/json"}
PUB={"Authorization":"Bearer "+os.environ["PUBLISH_TOKEN"].strip(),"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28"}
SCAN_PAGES=100
CHARTS=(("trending-movies","trending/movie/day","movie"),("trending-tv","trending/tv/day","tv"),("popular-movies","movie/popular","movie"),("popular-tv","tv/popular","tv"))
def get(url,headers,params=None):
    for attempt in range(3):
        r=requests.get(url,headers=headers,params=params,timeout=20)
        if r.status_code==429 or r.status_code>=500:
            time.sleep(2**attempt);continue
        r.raise_for_status();return r.json()
    raise RuntimeError("Chart provider unavailable")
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
assert [r["id"] for r in merge_charts([[{"id":1,"media_type":"movie"},{"id":3,"media_type":"movie"}],[{"id":2,"media_type":"tv"},{"id":1,"media_type":"movie"}]])]==[1,2,3]
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
    fetched=list(pool.map(fetch_chart,CHARTS))
counts={label:len(feed) for label,feed in fetched}
if any(not count for count in counts.values()):raise RuntimeError("Incomplete charts; retain previous ranking")
rows=merge_charts([feed for _,feed in fetched])
out={"schemaVersion":1,"scanPages":SCAN_PAGES,"chart":"tmdb/combined-trending-popular","chartCounts":counts,"chartRows":rows}
r=requests.get(API+"/contents/"+FILE,headers=PUB,timeout=30)
sha=None
if r.status_code==200:
    entry=r.json();sha=entry["sha"]
    content=entry.get("content")
    if not content:
        blob=get(API+"/git/blobs/"+sha,PUB)
        content=blob["content"]
    previous=json.loads(base64.b64decode(content))
    if all(previous.get(key)==value for key,value in out.items()):
        print("RANKINGS_UNCHANGED",len(rows),counts,flush=True)
        raise SystemExit(0)
elif r.status_code!=404:r.raise_for_status()
out["generatedAt"]=datetime.now(timezone.utc).isoformat()
payload={"message":"Refresh combined Apple TV rankings","content":base64.b64encode((json.dumps(out,separators=(",",":"),ensure_ascii=False)+"\n").encode()).decode(),"branch":"main"}
if sha:payload["sha"]=sha
r=requests.put(API+"/contents/"+FILE,headers=PUB,json=payload,timeout=30);r.raise_for_status()
print("RANKINGS_PUBLISHED",len(rows),counts,flush=True)
