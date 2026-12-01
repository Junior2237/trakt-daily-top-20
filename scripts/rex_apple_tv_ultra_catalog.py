"""Independent Apple TV titled-artwork catalog; never edits textless artwork."""
import os,re,json,time,base64,subprocess,unicodedata,concurrent.futures,math
from datetime import datetime,timezone
from urllib.parse import urlparse,urljoin
import requests,cv2,numpy as np
from difflib import SequenceMatcher
TMDB="https://api.themoviedb.org/3"
PROD="https://raw.githubusercontent.com/Junior2237/rex-poster-test/refs/heads/main/"
API="https://api.github.com/repos/Junior2237/rex-poster-test"
FILE="apple_tv_ultra_landscapes.json"
SAFE_ZONE=(.06,.08,.94,.64)
QUALITY_VERSION=5
MIN_W,MIN_H,MIN_DETAIL=3840,2160,800
MIN_FINE_DETAIL=0.95
MIN_DETAIL_COVERAGE=0.25
SCAN_PAGES=15
AUDIT_BATCH_SIZE=48
AUDIT_WORKERS=8
CHARTS=(("trending-movies","trending/movie/day","movie"),("trending-tv","trending/tv/day","tv"),("popular-movies","movie/popular","movie"),("popular-tv","tv/popular","tv"))
REJECTED_PATHS={"/tPWnJ7aKux8Jw13xTq9cRA2by4o.jpg"}
PRIORITY_KEY="movie:1400940"
HEAD={"Authorization":"Bearer "+os.environ["TMDB_TOKEN"].strip(),"Accept":"application/json"}
PUB={"Authorization":"Bearer "+os.environ["PUBLISH_TOKEN"].strip(),"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28"}
FAN=os.environ.get("FANART_API_KEY","").strip()
TVDB=os.environ.get("TVDB_API_KEY","").strip()
PIN=os.environ.get("TVDB_PIN","").strip()
HOSTS={"tmdb":{"image.tmdb.org"},"fanart":{"assets.fanart.tv"},"tvmaze":{"static.tvmaze.com"},"tvdb":{"artworks.thetvdb.com","thetvdb.com","www.thetvdb.com"}}
ALL=set().union(*HOSTS.values())
cv2.setNumThreads(1)
def get(url,headers=None,params=None):
    for i in range(3):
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
        found={r[entity]["id"] for r in (data.get("data") or []) if isinstance(r,dict) and isinstance(r.get(entity),dict) and r[entity].get("id")}
        if len(found)==1:remote=next(iter(found))
    if not remote:return []
    data=get(f"https://api4.thetvdb.com/v4/{'series' if kind=='tv' else 'movies'}/{remote}/extended",TVDB_HEADERS) or {}
    return [candidate("tvdb",p.get("image"),p.get("language"),p.get("width"),p.get("height"),p.get("score")) for p in ((data.get("data") or {}).get("artworks") or []) if not p.get("width") or not p.get("height") or abs(float(p["width"])/float(p["height"])-16/9)<.08]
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
        if not safe_url(u):raise ValueError("Unapproved image URL")
        with requests.get(u,timeout=30,stream=True,allow_redirects=False) as r:
            if r.is_redirect:
                u=urljoin(u,r.headers["Location"]);continue
            r.raise_for_status()
            if not r.headers.get("Content-Type","").lower().startswith("image/"):raise ValueError("Not image")
            data=bytearray()
            for chunk in r.iter_content(65536):
                data.extend(chunk)
                if len(data)>28*1024*1024:raise ValueError("Image exceeds size limit")
        im=cv2.imdecode(np.frombuffer(data,dtype=np.uint8),cv2.IMREAD_COLOR)
        if im is None:raise ValueError("Decode failed")
        return im
    raise ValueError("Too many redirects")
def fine_detail(im):
    # Evaluate actual image detail at 1920x1080, rather than a small thumbnail.
    gray=cv2.cvtColor(cv2.resize(im,(1920,1080),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY).astype(np.float32)
    smooth=cv2.GaussianBlur(gray,(3,3),.65)
    low=cv2.GaussianBlur(smooth,(0,0),1.5)
    fine=np.abs(smooth-low)
    gx=cv2.Sobel(smooth,cv2.CV_32F,1,0,ksize=3)/8
    gy=cv2.Sobel(smooth,cv2.CV_32F,0,1,ksize=3)/8
    grad=np.sqrt(gx*gx+gy*gy)
    patches=[]
    for y in range(0,1080,180):
        for x in range(0,1920,240):
            p=gray[y:y+180,x:x+240]
            if float(p.std())<8:continue
            f=float(np.mean(fine[y:y+180,x:x+240]))
            g=float(np.mean(grad[y:y+180,x:x+240]))
            patches.append((f,g))
    if len(patches)<6:return 0.,0.
    detail=float(np.median([f for f,g in patches]))
    coverage=sum(f>=MIN_FINE_DETAIL and g>=2 for f,g in patches)/len(patches)
    return detail,coverage

def assess(c,title):
    path="/"+c["url"].rsplit("/",1)[-1] if c["provider"]=="tmdb" else c["url"]
    if path in REJECTED_PATHS:return None
    im=download(c["url"])
    h,w=im.shape[:2]
    if w<MIN_W or h<MIN_H or abs(w/h-16/9)>=.08:return None
    # Match the actual center-cover crop before testing title placement.
    cw=min(w,round(h*16/9));ch=min(h,round(w*9/16))
    ox=(w-cw)//2;oy=(h-ch)//2
    cropped=im[oy:oy+ch,ox:ox+cw]
    scale=min(1,1800/cw)
    thumb=cv2.resize(cropped,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA) if scale<1 else cropped
    gray=cv2.cvtColor(cv2.resize(thumb,(640,360),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY)
    sharp=float(cv2.Laplacian(gray,cv2.CV_32F).var())
    if sharp<MIN_DETAIL:return None
    fine,coverage=fine_detail(cropped)
    if fine<MIN_FINE_DETAIL or coverage<MIN_DETAIL_COVERAGE:return None
    # OCR only sharp, high-detail images, avoiding expensive OCR on rejects.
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
        r=subprocess.run(["tesseract","stdin","stdout","-l","eng","--psm",mode],input=buf.tobytes(),capture_output=True,timeout=20,env={**os.environ,"OMP_THREAD_LIMIT":"1"})
        if r.returncode==0 and re.search(r"\b"+re.escape(target)+r"\b",norm(r.stdout.decode("utf-8","replace"))):
            verified=True
            break
    if not verified:return None
    # Real original dimensions, then image detail. Never artificially upscale.
    # Prefer native UHD, then resolution and measured detail.
    score=2*min(fine/3,2)+2*coverage+min(math.log1p(sharp)/7,2)+.10*math.log2(w*h)
    return {"path":"/"+c["url"].rsplit("/",1)[-1] if c["provider"]=="tmdb" else c["url"],"provider":c["provider"],"width":w,"height":h,"titleCheck":"ocr-title","menuSafe":True,"safeZone":list(SAFE_ZONE),"qualityVersion":QUALITY_VERSION,"score":round(score,4),"detail":round(sharp,2),"fineDetail":round(fine,4),"detailCoverage":round(coverage,4)}
def lang_rank(c):
    return 2 if c.get("language") in ("en","eng") else 1 if c.get("language") in (None,"","00","null") else 0
def audit(row):
    kind,ident=row["media_type"],row["id"];title=row.get("title") or row.get("name") or ""
    key=f"{kind}:{ident}"
    ids=get(f"{TMDB}/{kind}/{ident}/external_ids",HEAD) or {}
    results=[];stats={};native=None;seen_urls=set()
    # Recheck previous high-resolution artwork before exploring alternatives.
    old=LEGACY.get(key,{})
    for field in ("best","native"):
        prev=old.get(field) or {}
        p=prev.get("path","");provider=prev.get("provider")
        url="https://image.tmdb.org/t/p/original"+p if p.startswith("/") else p
        if provider in HOSTS and safe_url(url,provider) and url not in seen_urls:
            seen_urls.add(url)
            try:
                verified=assess({"url":url,"provider":provider},title)
                if verified and not any(x["path"]==verified["path"] for x in results):results.append(verified)
            except Exception:pass
    for provider,fn in [("tmdb",lambda:tmdb_gallery(kind,ident)),("tvmaze",lambda:maze_gallery(kind,ids)),("fanart",lambda:fanart_gallery(kind,ident,ids)),("tvdb",lambda:tvdb_gallery(kind,ids))]:
        try:
            candidates=[c for c in fn() if c]
            candidates.sort(key=lambda c:(lang_rank(c),c["width"]*c["height"],c["votes"]),reverse=True)
            # Probe highest-resolution candidates first; all providers are checked.
            pool=[c for c in candidates if lang_rank(c)>0 and (not c["width"] or c["width"]>=MIN_W) and (not c["height"] or c["height"]>=MIN_H)]
            stats[provider]={"discovered":len(candidates),"checked":0,"verified":0,"status":"not applicable" if provider=="tvmaze" and kind=="movie" else "ok"}
            for c in pool[:100 if key==PRIORITY_KEY else 24]:
                if c["url"] in seen_urls:continue
                seen_urls.add(c["url"])
                stats[provider]["checked"]+=1
                try:
                    verified=assess(c,title)
                    if verified:
                        results.append(verified);stats[provider]["verified"]+=1
                except Exception:continue
        except Exception as e:
            stats[provider]={"status":"error: "+type(e).__name__,"discovered":0,"checked":0,"verified":0}
    results.sort(key=lambda c:(c["score"],c["width"]*c["height"],c["detail"],c["path"]),reverse=True)
    native=next((c for c in results if c["provider"]=="tmdb"),None)
    print(json.dumps({"key":key,"title":title,"providers":stats,"best":results[0] if results else None}),flush=True)
    return key,{"title":title,"best":results[0] if results else None,"native":native,"providers":stats,"checkedAt":datetime.now(timezone.utc).isoformat()}
TVDB_HEADERS=None
if TVDB:
    try:
        data={"apikey":TVDB}
        if PIN:data["pin"]=PIN
        r=requests.post("https://api4.thetvdb.com/v4/login",json=data,timeout=25);r.raise_for_status()
        TVDB_HEADERS={"Authorization":"Bearer "+r.json()["data"]["token"],"Accept":"application/json"}
    except Exception:print("TVDB login unavailable",flush=True)
LEGACY=(get(PROD+"apple_tv_titled_landscapes.json") or {}).get("posters",{})
for key,value in (get(PROD+"apple_tv_menu_safe_landscapes.json") or {}).get("posters",{}).items():
    if value.get("native") or value.get("best"):LEGACY[key]=value
# Four independent ranked charts. Interleave rank positions rather than comparing
# trending and popularity scores, which measure different things.
def fetch_chart(spec):
    label,endpoint,kind=spec
    rows=[];seen=set()
    for page in range(1,SCAN_PAGES+1):
        data=get(TMDB+"/"+endpoint,HEAD,{"language":"en-US","page":page}) or {}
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
            row=feed[i];key=f"{row['media_type']}:{row['id']}"
            if key in seen:continue
            seen.add(key);merged.append(row)
    return merged

assert [r["id"] for r in merge_charts([[{"id":1,"media_type":"movie"},{"id":3,"media_type":"movie"}],[{"id":2,"media_type":"tv"},{"id":1,"media_type":"movie"}]])]==[1,2,3]
# Use the independent rankings snapshot to avoid duplicate chart API work.
snapshot=get(PROD+"apple_tv_combined_rankings.json")
if snapshot and snapshot.get("schemaVersion")==1 and snapshot.get("chart")=="tmdb/combined-trending-popular" and snapshot.get("chartRows") and all(snapshot.get("chartCounts",{}).get(label,0)>0 for label,_,_ in CHARTS):
    rows=snapshot["chartRows"]
    chart_counts=snapshot["chartCounts"]
else:
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        fetched=list(pool.map(fetch_chart,CHARTS))
    chart_counts={label:len(feed) for label,feed in fetched}
    if any(not count for count in chart_counts.values()):
        raise RuntimeError("One or more chart feeds are empty; retaining last valid catalog")
    rows=merge_charts([feed for label,feed in fetched])
print("Combined charts:",chart_counts,"unique candidates:",len(rows),flush=True)
current=requests.get(API+"/contents/"+FILE,headers=PUB,timeout=25)
if current.status_code==200:
    old=current.json();sha=old["sha"]
    if old.get("content"):
        previous=json.loads(base64.b64decode(old["content"]))
    else:
        blob=get(API+"/git/blobs/"+sha,PUB)
        previous=json.loads(base64.b64decode(blob["content"]))
elif current.status_code==404:
    sha=None;previous={"schemaVersion":1,"posters":{}}
else:current.raise_for_status()
posters=previous.get("posters",{})
for key,value in posters.items():
    if value.get("native") or value.get("best"):LEGACY[key]=value
# Lock verified artwork independent of the textless registry. Retry unresolved titles.
def hq(r):
    return bool(r and r.get("path") not in REJECTED_PATHS and r.get("menuSafe") is True and r.get("safeZone")==list(SAFE_ZONE) and r.get("titleCheck")=="ocr-title" and r.get("width",0)>=MIN_W and r.get("height",0)>=MIN_H and abs(r["width"]/r["height"]-16/9)<.08 and r.get("detail",0)>=MIN_DETAIL and r.get("qualityVersion")==QUALITY_VERSION and r.get("fineDetail",0)>=MIN_FINE_DETAIL and r.get("detailCoverage",0)>=MIN_DETAIL_COVERAGE)
def compatible(entry):
    best=entry.get("best") or {}
    native=entry.get("native") or {}
    return (hq(best) and best.get("provider")=="tmdb") or (hq(native) and native.get("provider")=="tmdb")
def compatible_legacy(entry):
    r=entry.get("native") or entry.get("best") or {}
    return r.get("provider")=="tmdb" and r.get("width",0)>=MIN_W and r.get("height",0)>=MIN_H and r.get("detail",0)>=MIN_DETAIL

def needs_audit(row):
    old=posters.get(f"{row['media_type']}:{row['id']}",{})
    if compatible(old):return False
    if any((old.get(field) or {}).get("path") in REJECTED_PATHS for field in ("best","native")):return True
    try:
        last=datetime.fromisoformat(old.get("checkedAt",""))
        if old.get("qualityVersion")==QUALITY_VERSION and (datetime.now(timezone.utc)-last).total_seconds()<86400:return False
    except (ValueError,TypeError):pass
    return True
todo=[r for r in rows if needs_audit(r)]
# Start with known HQ titles for a fast initial safe catalog, then deeper backfill.
todo.sort(key=lambda r: (not compatible_legacy(LEGACY.get(f"{r['media_type']}:{r['id']}",{})), f"{r['media_type']}:{r['id']}"!=PRIORITY_KEY, f"{r['media_type']}:{r['id']}" in posters))
todo=todo[:AUDIT_BATCH_SIZE]
print("AUDIT_BATCH",json.dumps({"selected":len(todo),"batch_limit":AUDIT_BATCH_SIZE,"workers":AUDIT_WORKERS}),flush=True)
if not todo and previous.get("qualityVersion")==QUALITY_VERSION:
    print("ARTWORK_UNCHANGED: no eligible pending audits",flush=True)
    raise SystemExit(0)
# Publish incremental checkpoints; a long audit must not hide already
# qualified artwork. Separate catalog means earlier sources remain untouched.
def publish():
    global sha
    out={"schemaVersion":1,"qualityVersion":QUALITY_VERSION,"safeZone":list(SAFE_ZONE),"minimumWidth":MIN_W,"minimumHeight":MIN_H,"minimumDetail":MIN_DETAIL,"minimumFineDetail":MIN_FINE_DETAIL,"minimumDetailCoverage":MIN_DETAIL_COVERAGE,"scanPages":SCAN_PAGES,"generatedAt":datetime.now(timezone.utc).isoformat(),"chart":"tmdb/combined-trending-popular","chartCounts":chart_counts,"chartRows":rows,"providers":["tmdb","tvdb","fanart","tvmaze"],"posters":posters}
    payload={"message":"Publish independent Apple TV Ultra HQ artwork checkpoint","content":base64.b64encode((json.dumps(out,separators=(",",":"),ensure_ascii=False)+"\n").encode()).decode(),"branch":"main"}
    if sha:payload["sha"]=sha
    r=requests.put(API+"/contents/"+FILE,headers=PUB,json=payload,timeout=60);r.raise_for_status()
    result=r.json();sha=result["content"]["sha"]
    print("Published Ultra HQ checkpoint:",result["commit"]["sha"],"compatible:",sum(compatible(v) for v in posters.values()),flush=True)

completed=0
def revalidate(row):
    key=f"{row['media_type']}:{row['id']}"
    old=posters.get(key,{})
    if compatible(old):return key,old
    result=dict(old)
    for field in ("best","native"):
        prior=old.get(field) or {}
        path=prior.get("path","");provider=prior.get("provider")
        url="https://image.tmdb.org/t/p/original"+path if path.startswith("/") else path
        result[field]=None
        if provider in HOSTS and safe_url(url,provider):
            try:result[field]=assess({"url":url,"provider":provider},row["title"])
            except Exception:pass
    if compatible(result):
        result["qualityVersion"]=QUALITY_VERSION
        result["checkedAt"]=datetime.now(timezone.utc).isoformat()
        return key,result
    return key,old

locked_rows=[row for row in todo if any((posters.get(f"{row['media_type']}:{row['id']}",{}).get(field) or {}).get("path") for field in ("best","native"))]
with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
    changed=False
    for key,value in pool.map(revalidate,locked_rows):
        if posters.get(key)!=value:
            posters[key]=value
            changed=True
# Publish revalidated locks only when changed.
if changed:publish()
todo=[row for row in todo if needs_audit(row)]
with concurrent.futures.ThreadPoolExecutor(max_workers=AUDIT_WORKERS) as pool:
    futures={pool.submit(audit,row):row for row in todo}
    for f in concurrent.futures.as_completed(futures):
        try:
            k,value=f.result()
            value["qualityVersion"]=QUALITY_VERSION
            prior=posters.get(k,{})
            for field in ("best","native"):
                if hq(prior.get(field)):value[field]=prior[field]
            posters[k]=value
            completed+=1
            if k==PRIORITY_KEY or completed%4==0 or (compatible(value) and not compatible(prior)):
                publish()
        except Exception as e:
            print("Audit/checkpoint error:",type(e).__name__,flush=True)
publish()
