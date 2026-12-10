"""Independent Apple TV titled-artwork catalog; never edits textless artwork."""
import os,re,json,time,base64,subprocess,unicodedata,concurrent.futures,math
from datetime import datetime,timezone
from urllib.parse import urlparse,urljoin
import requests,cv2,numpy as np
from difflib import SequenceMatcher
TMDB="https://api.themoviedb.org/3"
PROD="https://raw.githubusercontent.com/Junior2237/rex-poster-test/refs/heads/main/"
API="https://api.github.com/repos/Junior2237/rex-poster-test"
FILE="apple_tv_menu_safe_landscapes.json"
SAFE_ZONE=(.06,.08,.94,.68)
QUALITY_VERSION=3
HEAD={"Authorization":"Bearer "+os.environ["TMDB_TOKEN"].strip(),"Accept":"application/json"}
PUB={"Authorization":"Bearer "+os.environ["PUBLISH_TOKEN"].strip(),"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28"}
FAN=os.environ.get("FANART_API_KEY","").strip()
TVDB=os.environ.get("TVDB_API_KEY","").strip()
PIN=os.environ.get("TVDB_PIN","").strip()
HOSTS={"tmdb":{"image.tmdb.org"},"fanart":{"assets.fanart.tv"},"tvmaze":{"static.tvmaze.com"},"tvdb":{"artworks.thetvdb.com","thetvdb.com","www.thetvdb.com"}}
ALL=set().union(*HOSTS.values())
cv2.setNumThreads(1)
BATCH_SIZE=4
MAX_TITLES=12
SCAN_SECONDS=55*60
deadline=math.inf

class ScanBudgetExpired(Exception):
    pass

def check_budget():
    if time.monotonic()>=deadline:
        raise ScanBudgetExpired()

def get(url,headers=None,params=None):
    for i in range(3):
        check_budget()
        r=requests.get(url,headers=headers,params=params,timeout=25)
        if r.status_code==404:return None
        if r.status_code==429 or r.status_code>=500:
            time.sleep(2**i);continue
        r.raise_for_status();return r.json()
    raise RuntimeError("Provider temporarily unavailable")
def safe_url(u,provider=None):
    if not isinstance(u,str):return False
    p=urlparse(u)
    return p.scheme=="https" and p.hostname in (HOSTS[provider] if provider else ALL) and not p.username and not p.password and p.port in (None,443) and not p.query and not p.fragment and bool(re.fullmatch(r"/[A-Za-z0-9_./%~-]+\.(?:jpg|jpeg|png|webp)",p.path,re.I))
def candidate(provider,url,language=None,width=0,height=0,votes=0):
    if isinstance(url,str) and url.startswith("http://"):url="https://"+url[7:]
    if not safe_url(url,provider):return None
    return {"provider":provider,"url":url,"language":language,"width":int(width or 0),"height":int(height or 0),"votes":float(votes or 0)}
def tmdb_gallery(kind,ident):
    data=get(f"{TMDB}/{kind}/{ident}/images",HEAD,{"include_image_language":"en,null"}) or {}
    return [candidate("tmdb","https://image.tmdb.org/t/p/original"+p["file_path"],p.get("iso_639_1"),p.get("width"),p.get("height"),p.get("vote_average")) for p in data.get("backdrops",[]) if p.get("file_path") and p.get("iso_639_1") in ("en",None)]
def maze_gallery(kind,ids):
    if kind!="tv":return []
    imdb=ids.get("imdb_id");tvdb=ids.get("tvdb_id")
    if not imdb and not tvdb:return []
    show=get("https://api.tvmaze.com/lookup/shows",params={"imdb":imdb} if imdb else {"thetvdb":tvdb})
    if not show:return []
    ext=show.get("externals") or {}
    if not ((imdb and ext.get("imdb")==imdb) or (tvdb and ext.get("thetvdb")==tvdb)):return []
    data=get(f"https://api.tvmaze.com/shows/{show['id']}/images") or []
    out=[]
    for p in data:
        o=(p.get("resolutions") or {}).get("original") or {}
        if p.get("type") in ("background","banner"):out.append(candidate("tvmaze",o.get("url"),None,o.get("width"),o.get("height")))
    return out
def fanart_gallery(kind,ident,ids):
    if not FAN:raise RuntimeError("Fanart credential missing")
    remote=ident if kind=="movie" else ids.get("tvdb_id")
    if not remote:return []
    data=get(f"https://webservice.fanart.tv/v3/{'movies' if kind=='movie' else 'tv'}/{remote}",params={"api_key":FAN}) or {}
    categories=("moviethumb","moviebackground") if kind=="movie" else ("tvthumb","showbackground")
    return [candidate("fanart",p.get("url"),p.get("lang"),votes=p.get("likes")) for category in categories for p in data.get(category,[])]
def tvdb_gallery(kind,ids):
    if not TVDB_HEADERS:raise RuntimeError("TVDB credential missing")
    remote=ids.get("tvdb_id") if kind=="tv" else None
    if not remote and ids.get("imdb_id"):
        data=get("https://api4.thetvdb.com/v4/search/remoteid/"+ids["imdb_id"],TVDB_HEADERS) or {}
        entity="series" if kind=="tv" else "movie"
        found={r[entity]["id"] for r in data.get("data",[]) if isinstance(r.get(entity),dict) and r[entity].get("id")}
        if len(found)==1:remote=next(iter(found))
    if not remote:return []
    data=get(f"https://api4.thetvdb.com/v4/{'series' if kind=='tv' else 'movies'}/{remote}/extended",TVDB_HEADERS) or {}
    return [candidate("tvdb",p.get("image"),p.get("language"),p.get("width"),p.get("height"),p.get("score")) for p in (data.get("data") or {}).get("artworks",[]) if not p.get("width") or not p.get("height") or abs(float(p["width"])/float(p["height"])-16/9)<.08]
def norm(s):
    return " ".join(re.findall(r"[a-z0-9]+",unicodedata.normalize("NFKD",str(s)).encode("ascii","ignore").decode().lower()))
def matches_title(text,title):
    a=norm(text);b=norm(title)
    if not a or not b:return False
    words=b.split()
    if re.search(r"\b"+re.escape(b)+r"\b",a):return True
    # Match an adjacent OCR word window, not unrelated billing or taglines.
    tokens=a.split()
    if len(b)<6:return False
    for n in range(max(1,len(words)-1),len(words)+2):
        for i in range(len(tokens)-n+1):
            window=" ".join(tokens[i:i+n])
            if SequenceMatcher(None,b,window).ratio()>=.88:return True
    return False
assert matches_title("A NETFLIX SERIES NOBODY WANTS THIS","Nobody Wants This")
assert not matches_title("A NETFLIX SERIES COMING SOON","Nobody Wants This")
def download(u):
    for i in range(4):
        check_budget()
        if not safe_url(u):raise ValueError("Unapproved image URL")
        with requests.get(u,timeout=30,stream=True,allow_redirects=False) as r:
            if r.is_redirect:
                u=urljoin(u,r.headers["Location"]);continue
            r.raise_for_status()
            if not r.headers.get("Content-Type","").lower().startswith("image/"):raise ValueError("Not image")
            data=bytearray()
            for chunk in r.iter_content(65536):
                check_budget()
                data.extend(chunk)
                if len(data)>28*1024*1024:raise ValueError("Image exceeds size limit")
        im=cv2.imdecode(np.frombuffer(data,dtype=np.uint8),cv2.IMREAD_COLOR)
        if im is None:raise ValueError("Decode failed")
        return im
    raise ValueError("Too many redirects")
def assess(c,title):
    im=download(c["url"])
    h,w=im.shape[:2]
    if w<1920 or h<1080 or abs(w/h-16/9)>=.08:return None
    scale=min(1,1800/w)
    thumb=cv2.resize(im,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA) if scale<1 else im
    # OCR both sparse poster lettering and connected text. Confirm title, not just any text.
    # Confirm the title survives the TV safe area, rather than only appearing near a clipped edge.
    th,tw=thumb.shape[:2]
    x1,y1,x2,y2=SAFE_ZONE
    safe=thumb[round(th*y1):round(th*y2),round(tw*x1):round(tw*x2)]
    ok,buf=cv2.imencode(".png",safe)
    if not ok:return None
    # Exact normalized title inside the crop: partial title or text below the
    # dock never qualifies. Independent OCR passes cannot concatenate fragments.
    verified=False
    target=norm(title)
    if not target:return None
    for mode in ("11","6"):
        check_budget()
        r=subprocess.run(["tesseract","stdin","stdout","-l","eng","--psm",mode],input=buf.tobytes(),capture_output=True,timeout=20)
        if r.returncode==0 and re.search(r"\b"+re.escape(target)+r"\b",norm(r.stdout.decode("utf-8","replace"))):
            verified=True
            break
    if not verified:return None
    gray=cv2.cvtColor(cv2.resize(thumb,(640,360),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY)
    sharp=float(cv2.Laplacian(gray,cv2.CV_32F).var())
    if sharp<250:return None
    # Real original dimensions, then image detail. Never artificially upscale.
    score=math.log2(w*h)+min(1,math.log1p(sharp)/10)
    return {"path":"/"+c["url"].rsplit("/",1)[-1] if c["provider"]=="tmdb" else c["url"],"provider":c["provider"],"width":w,"height":h,"titleCheck":"ocr-title","menuSafe":True,"safeZone":list(SAFE_ZONE),"score":round(score,4),"detail":round(sharp,2)}
def lang_rank(c):
    return 2 if c.get("language") in ("en","eng") else 1 if c.get("language") in (None,"","00","null") else 0
def audit(row):
    kind,ident=row["media_type"],row["id"];title=row.get("title") or row.get("name") or ""
    key=f"{kind}:{ident}"
    ids=get(f"{TMDB}/{kind}/{ident}/external_ids",HEAD) or {}
    results=[];stats={};native=None
    # Recheck previous high-resolution artwork before exploring alternatives.
    old=LEGACY.get(key,{})
    for field in ("best","native"):
        prev=old.get(field) or {}
        p=prev.get("path","");provider=prev.get("provider")
        url="https://image.tmdb.org/t/p/original"+p if p.startswith("/") else p
        if provider in HOSTS and safe_url(url,provider):
            try:
                verified=assess({"url":url,"provider":provider},title)
                if verified and not any(x["path"]==verified["path"] for x in results):results.append(verified)
            except ScanBudgetExpired:raise
            except Exception:pass
    # All providers were already queried for a prior candidate. For new or
    # unresolved titles, search the complete set of applicable providers.
    if any(x["provider"]=="tmdb" for x in results) and all((old.get("providers",{}).get(p,{}).get("status") in ("ok","not applicable")) for p in HOSTS):
        results.sort(key=lambda c:(c["score"],c["detail"],c["path"]),reverse=True)
        native=next(c for c in results if c["provider"]=="tmdb")
        return key,{"title":title,"best":results[0],"native":native,"providers":old["providers"],"checkedAt":datetime.now(timezone.utc).isoformat(),"recheckedPrior":True}
    for provider,fn in [("tmdb",lambda:tmdb_gallery(kind,ident)),("tvmaze",lambda:maze_gallery(kind,ids)),("fanart",lambda:fanart_gallery(kind,ident,ids)),("tvdb",lambda:tvdb_gallery(kind,ids))]:
        check_budget()
        try:
            candidates=[c for c in fn() if c]
            candidates.sort(key=lambda c:(lang_rank(c),c["width"]*c["height"],c["votes"]),reverse=True)
            # Probe highest-resolution candidates first; all providers are checked.
            pool=[c for c in candidates if lang_rank(c)>0]
            stats[provider]={"discovered":len(candidates),"checked":0,"verified":0,"status":"not applicable" if provider=="tvmaze" and kind=="movie" else "ok"}
            for c in pool[:20]:
                stats[provider]["checked"]+=1
                try:
                    verified=assess(c,title)
                    if verified:
                        results.append(verified);stats[provider]["verified"]+=1
                except ScanBudgetExpired:raise
                except Exception:continue
        except ScanBudgetExpired:raise
        except Exception as e:
            stats[provider]={"status":"error: "+type(e).__name__,"discovered":0,"checked":0,"verified":0}
    results.sort(key=lambda c:(c["score"],c["width"]*c["height"],c["detail"],c["path"]),reverse=True)
    native=next((c for c in results if c["provider"]=="tmdb"),None)
    check_budget()
    print(json.dumps({"key":key,"title":title,"providers":stats,"best":results[0] if results else None}),flush=True)
    return key,{"title":title,"best":results[0] if results else None,"native":native,"providers":stats,"checkedAt":datetime.now(timezone.utc).isoformat()}
TVDB_HEADERS=None
LEGACY={}

def load_inputs():
    global TVDB_HEADERS,LEGACY
    if TVDB:
        try:
            data={"apikey":TVDB}
            if PIN:data["pin"]=PIN
            r=requests.post("https://api4.thetvdb.com/v4/login",json=data,timeout=25);r.raise_for_status()
            TVDB_HEADERS={"Authorization":"Bearer "+r.json()["data"]["token"],"Accept":"application/json"}
        except Exception:print("TVDB login unavailable",flush=True)
    LEGACY=(get(PROD+"apple_tv_titled_landscapes.json") or {}).get("posters",{})
    rows=[];seen=set()
    for page in range(1,11):
        data=get(TMDB+"/trending/all/day",HEAD,{"language":"en-US","page":page}) or {}
        for row in data.get("results",[]):
            if row.get("media_type") not in ("movie","tv") or not row.get("id"):continue
            key=row_key(row)
            if key in seen:continue
            seen.add(key);rows.append(row)
        if page>=data.get("total_pages",10):break
    return rows

def row_key(row):
    return f"{row['media_type']}:{row['id']}"

def read_catalog():
    r=requests.get(API+"/contents/"+FILE,headers=PUB,timeout=25)
    if r.status_code==404:return None,{}
    r.raise_for_status()
    blob=r.json()
    if blob.get("encoding")=="none":
        data=requests.get(API+"/git/blobs/"+blob["sha"],headers=PUB,timeout=25)
        data.raise_for_status()
        encoded=data.json()["content"]
    else:
        encoded=blob["content"]
    catalog=json.loads(base64.b64decode(encoded))
    if catalog.get("schemaVersion")!=1 or not isinstance(catalog.get("posters"),dict):
        raise ValueError("Unexpected published catalog")
    return blob["sha"],catalog["posters"]

def hq(r):
    return bool(r and r.get("menuSafe") is True and r.get("safeZone")==list(SAFE_ZONE) and r.get("titleCheck")=="ocr-title" and r.get("width",0)>=1920 and r.get("height",0)>=1080 and abs(r["width"]/r["height"]-16/9)<.08 and r.get("detail",0)>=250)
def compatible(entry):
    best=entry.get("best") or {}
    native=entry.get("native") or {}
    return (hq(best) and best.get("provider")=="tmdb") or (hq(native) and native.get("provider")=="tmdb")
def compatible_legacy(entry):
    r=entry.get("native") or entry.get("best") or {}
    return r.get("provider")=="tmdb" and r.get("width",0)>=1920 and r.get("height",0)>=1080 and r.get("detail",0)>=250

def last_checked(entry):
    try:return datetime.fromisoformat(entry.get("checkedAt","")).timestamp()
    except (ValueError,TypeError,OverflowError):return 0

def needs_audit(row,posters):
    old=posters.get(row_key(row),{})
    return not compatible(old) and (old.get("qualityVersion")!=QUALITY_VERSION or
        time.time()-last_checked(old)>=86400)

def merge_completed(posters,completed):
    merged=dict(posters)
    for key,value in completed.items():
        prior=merged.get(key,{})
        if compatible(prior) or last_checked(prior)>last_checked(value):
            continue
        value=dict(value,qualityVersion=QUALITY_VERSION)
        for field in ("best","native"):
            if hq(prior.get(field)) and (not hq(value.get(field)) or
                prior[field].get("score",0)>value[field].get("score",0)):
                value[field]=prior[field]
        merged[key]=value
    return merged

def publish_checkpoint(completed):
    for attempt in range(3):
        sha,posts=read_catalog()
        merged=merge_completed(posts,completed)
        if merged==posts:return
        out={"schemaVersion":1,"qualityVersion":QUALITY_VERSION,"safeZone":list(SAFE_ZONE),"minimumWidth":1920,"minimumHeight":1080,"minimumDetail":250,"scanPages":10,"generatedAt":datetime.now(timezone.utc).isoformat(),"chart":"tmdb/trending/all/day","providers":["tmdb","tvdb","fanart","tvmaze"],"posters":merged}
        body=base64.b64encode((json.dumps(out,indent=2,ensure_ascii=False)+"\n").encode()).decode()
        payload={"message":"Checkpoint independent Apple TV menu-safe artwork scan","content":body,"branch":"main"}
        if sha:payload["sha"]=sha
        try:
            r=requests.put(API+"/contents/"+FILE,headers=PUB,json=payload,timeout=45)
        except (requests.ConnectionError,requests.Timeout):
            if attempt==2:raise
        else:
            if 200<=r.status_code<300:
                print("Published Menu-Safe checkpoint:",r.json()["commit"]["sha"],
                    "completed titles:",len(completed),flush=True)
                return
            if attempt==2 or (r.status_code not in (409,422,429) and r.status_code<500):
                r.raise_for_status()
        time.sleep(2**attempt)
    raise RuntimeError("Could not publish Menu-Safe checkpoint")

def scan(rows,posters,run_audit=audit,publish=publish_checkpoint):
    todo=[r for r in rows if needs_audit(r,posters)]
    # Prefer titles without a checkpoint, so unresolved earlier titles cannot
    # fill each run just because their 24-hour retry window elapsed.
    todo.sort(key=lambda r:(last_checked(posters.get(row_key(r),{})),
        not compatible_legacy(LEGACY.get(row_key(r),{}))))
    todo=todo[:MAX_TITLES]
    completed_count=0
    for offset in range(0,len(todo),BATCH_SIZE):
        try:check_budget()
        except ScanBudgetExpired:break
        with concurrent.futures.ThreadPoolExecutor(max_workers=BATCH_SIZE) as pool:
            futures=[pool.submit(run_audit,row) for row in todo[offset:offset+BATCH_SIZE]]
            batch={}
            for f in concurrent.futures.as_completed(futures):
                try:
                    key,value=f.result()
                    batch[key]=value
                except ScanBudgetExpired:
                    print("Title deferred to a later run: scan time budget reached",flush=True)
                except Exception as e:print("Title audit failed:",type(e).__name__,flush=True)
        if batch:
            publish(batch)
            completed_count+=len(batch)
    return completed_count

def main():
    global deadline
    deadline=time.monotonic()+SCAN_SECONDS
    rows=load_inputs()
    _,posters=read_catalog()
    done=scan(rows,posters)
    print("Menu-Safe run finished; completed titles:",done,flush=True)
    if rows and not done and any(needs_audit(row,posters) for row in rows):
        raise RuntimeError("No eligible audits completed; existing catalog retained")

if __name__=="__main__":
    main()
