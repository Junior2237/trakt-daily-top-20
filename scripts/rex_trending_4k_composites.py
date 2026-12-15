"""Publish native 4K still + matching logo fallback on an isolated Rex data branch."""
import base64, concurrent.futures, csv, hashlib, io, json, os, re, subprocess, time
from datetime import datetime, timezone

import cv2
import numpy as np
import requests
import rex_daily_trending_artwork as shared

ROOT = "https://api.github.com/repos/Junior2237/rex-poster-test"
RAW = "https://raw.githubusercontent.com/Junior2237/rex-poster-test/refs/heads/"
BRANCH = "rex-trending-composites"
MANIFEST = "trending_4k_composites.json"
PATH = re.compile(r"/[A-Za-z0-9_-]+\.(?:jpg|jpeg|png|webp)$", re.I)
SOURCES = {"movie:1515392":"/uOzMDJN7qnvTWhqA15QWVxk3nvm.jpg","movie:1003596":"/tXNt66khUBZcusc22INKCeGRr4l.jpg","movie:1625106":"/vuxT3TEvzfMB0PCFVt4O4A4DiDL.jpg","movie:791523":"/kTkAxeGZeAPfjMxtb9LOWs6PHfx.jpg","movie:1437511":"/dA58Q4Sw8MG0JqMIZflopT7Y1l1.jpg","tv:103540":"/sAxx25ijwYQ8xsT56wu2IzvIRss.jpg","movie:1389765":"/3yyo3GsKNYKoQ0MHYZGjsLTZyur.jpg","tv:153312":"/v1d3baYqMfyQKxBHXu5Pmu6vTZ3.jpg","movie:1300968":"/Ac56cVxw43dUY7rUIjadk0ro0xt.jpg","movie:1170608":"/eRTve1oMUT3Ofo5Cwi34cAUuUKI.jpg","movie:969681":"/nueaXhQrAjX1mFDowITYCN5OtPC.jpg","movie:1368337":"/jxNQS1uw9Wd7k237zv5AerO0iz8.jpg"}
SOURCES["tv:324502"] = "/6x0crOma7INCMH1YmrHkYVPtuA2.jpg"
REVISION = 1
# Exact still and logo URLs reviewed against a real studio/distributor asset page.
STUDIO_APPROVALS = {}

def approved(key, record):
    approval=STUDIO_APPROVALS.get(key)
    return bool(approval and approval['source']==record.get('source') and approval['logo']==record.get('logo')
                and approval.get('evidence','').startswith('https://'))
W,H = 3840,2160
EARLY = ((.09,.44),(.63,.44),(.09,.22),(.63,.22),(.36,.44),(.36,.23),(.09,.10),(.63,.10))

def original(path):
    return "https://image.tmdb.org/t/p/original"+path if isinstance(path,str) and PATH.fullmatch(path) else None

def logo_data(path):
    u=original(path)
    if not u or not path.lower().endswith((".png",".webp")):return None
    with requests.get(u,timeout=12,stream=True,allow_redirects=False) as r:
        r.raise_for_status()
        if not r.headers.get("Content-Type","").startswith("image/"):return None
        data=bytearray()
        for part in r.iter_content(65536):
            data.extend(part)
            if len(data)>8_000_000:return None
    logo=cv2.imdecode(np.frombuffer(data,np.uint8),cv2.IMREAD_UNCHANGED)
    if logo is None or logo.ndim!=3 or logo.shape[2]!=4:return None
    ys,xs=np.where(logo[:,:,3]>20)
    if xs.size==0 or (logo[:,:,3]<20).mean()<.04:return None
    logo=logo[ys.min():ys.max()+1,xs.min():xs.max()+1]
    if logo.shape[1]<720 or logo.shape[0]<95:return None
    return logo

def text_found(im):
    thumb=cv2.resize(im,(1536,864),interpolation=cv2.INTER_AREA)
    # Full-frame scan, not the titled workflow's logo-safe crop.
    ok, png=cv2.imencode(".png",thumb)
    if not ok:raise RuntimeError("OCR input")
    for psm in ("11","12"):
        out=subprocess.run(["tesseract","stdin","stdout","--psm",psm,"tsv"],input=png.tobytes(),
                           stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=18,check=True,
                           env={**os.environ,"OMP_THREAD_LIMIT":"1"})
        for row in csv.DictReader(io.StringIO(out.stdout.decode("utf8",errors="replace")),delimiter="\t"):
            word=row.get("text") or ""
            if float(row.get("conf") or -1)>=53 and len(re.findall(r"\w",word))>=3:
                return True
    return False

def quality(im):
    h,w=im.shape[:2]
    if w<W or h<H or abs(w/h-16/9)>=.08:return None
    cw,ch=min(w,round(h*16/9)),min(h,round(w*9/16))
    if cw<W or ch<H:return None
    x,y=(w-cw)//2,(h-ch)//2
    crop=im[y:y+ch,x:x+cw]
    thumb=cv2.resize(crop,(640,360),interpolation=cv2.INTER_AREA)
    sharp=float(cv2.Laplacian(cv2.cvtColor(thumb,cv2.COLOR_BGR2GRAY),cv2.CV_32F).var())
    if sharp<750:return None
    fine,cover=shared.fine_detail(crop)
    if fine<.95 or cover<.25:return None
    return cv2.resize(crop,(W,H),interpolation=cv2.INTER_AREA) if (cw,ch)!=(W,H) else crop.copy()

def faces(im):
    gray=cv2.cvtColor(cv2.resize(im,(1280,720),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY)
    gray=cv2.equalizeHist(gray)
    fs=[]
    for name,flip in (("frontalface_default",False),("profileface",False),("profileface",True)):
        model=cv2.CascadeClassifier(cv2.data.haarcascades+"haarcascade_"+name+".xml")
        if model.empty():raise RuntimeError("face model unavailable")
        for x,y,w,h in model.detectMultiScale(cv2.flip(gray,1) if flip else gray,1.1,5,minSize=(28,28)):
            if flip:x=1280-x-w
            fs.append((3*x-48,3*y-48,3*(x+w)+48,3*(y+h)+48))
    return fs

def layout(im,logo,avoid):
    lh,lw=logo.shape[:2]
    scale=min(1,1120/lw,430/lh)
    w,h=round(lw*scale),round(lh*scale)
    if w<720 or h<95:return None
    small=cv2.resize(logo,(w,h),interpolation=cv2.INTER_AREA)
    scores=[]
    for px,py in EARLY:
        x,y=round(px*W),round(py*H)
        if x+w>.93*W or y+h>.665*H:continue
        if any(x<a2 and x+w>a1 and y<b2 and y+h>b1 for (a1,b1,a2,b2) in avoid):continue
        gray=cv2.cvtColor(im[y:y+h,x:x+w],cv2.COLOR_BGR2GRAY)
        lum=cv2.cvtColor(small[:,:,:3],cv2.COLOR_BGR2GRAY)
        active=small[:,:,3]>180
        contrast=float(np.abs(lum[active].astype(float)-gray[active]).mean()) if active.any() else 0
        scores.append((contrast-.18*float(gray.std()),x,y))
    if not scores:return None
    _,x,y=max(scores)
    alpha=small[:,:,3:4].astype(np.float32)/255
    area=im[y:y+h,x:x+w]
    # A narrow soft outline gives dark and light logos readable edges.
    luma=float(cv2.cvtColor(small[:,:,:3],cv2.COLOR_BGR2GRAY)[small[:,:,3]>180].mean())
    glow=cv2.dilate(small[:,:,3],np.ones((11,11),np.uint8))
    glow=cv2.GaussianBlur(glow,(0,0),3).astype(np.float32)[:,:,None]/255*.66
    outline=0 if luma>=100 else 235
    under=area*(1-glow)+outline*glow
    area[:]=np.clip(small[:,:,:3]*alpha+under*(1-alpha),0,255).astype(np.uint8)
    ok,out=cv2.imencode(".jpg",im,[cv2.IMWRITE_JPEG_QUALITY,87])
    if not ok:raise RuntimeError("JPEG encode failed")
    return out.tobytes(),[x,y,x+w,y+h]

def metadata(kind,ident):
    return shared.get(f"{shared.TMDB}/{kind}/{ident}/images",shared.HEAD,{"include_image_language":"en,null"}) or {}

def episode_stills(ident):
    details=shared.get(f"{shared.TMDB}/tv/{ident}",shared.HEAD) or {}
    last=details.get("last_episode_to_air") or {}
    season,ep=last.get("season_number"),last.get("episode_number")
    if not isinstance(season,int) or not season or not isinstance(ep,int):return []
    # Use early episodes of the aired season, not late-episode spoiler frames.
    frames=[]
    for i in range(1,min(2,ep)+1):
        d=shared.get(f"{shared.TMDB}/tv/{ident}/season/{season}/episode/{i}/images",shared.HEAD,{"include_image_language":"null"}) or {}
        frames.extend(d.get("stills",[]))
    return frames

def scan(row):
    key=row["key"]
    kind,ident=key.split(":")
    data=metadata(kind,ident)
    logos=sorted(data.get("logos",[]),key=lambda r:(r.get("iso_639_1")=="en",r.get("width",0),r.get("vote_count",0)),reverse=True)
    logos=[x for x in logos if x.get("iso_639_1") in ("en",None) and x.get("width",0)>=720
           and str(x.get("file_path","")).lower().endswith((".png",".webp"))]
    logos=[(p,logo) for p in [x.get("file_path") for x in logos[:5]] if (logo:=logo_data(p)) is not None]
    if not logos:return "no matching large transparent logo",None
    seen=set()
    def candidates(rows):
        return [original(r.get("file_path")) for r in sorted(rows,key=lambda r:r.get("vote_count",0),reverse=True)
                if not r.get("iso_639_1") and r.get("width",0)>=W and r.get("height",0)>=H]
    def pick(urls):
        for u in urls:
            if not u or u in seen or len(seen)>=18:continue
            seen.add(u)
            if u.rsplit("/",1)[-1] in {p.lstrip("/") for p in shared.REJECTED_PATHS}:continue
            try:im=quality(shared.download(u))
            except (requests.RequestException, ValueError, cv2.error):continue
            if im is None or text_found(im):continue
            avoid=faces(im)
            for path,logo in logos:
                rendered=layout(im.copy(),logo,avoid)
                if rendered:
                    jpg,box=rendered
                    return {"width":W,"height":H,"source":u,"logo":original(path),"box":box},jpg
        return None
    hit=pick([original(SOURCES.get(key))]+candidates(data.get("backdrops",[]))[:10])
    if not hit and kind=="tv":hit=pick(candidates(episode_stills(ident))[:5])
    if not hit:
        for provider,fn in shared.other_galleries(kind,ident).items():
            if provider=="fanart":continue # fan backgrounds/thumbnails are downscaled by that API
            try:
                urls=[r["url"] for r in fn() if r and not r["language"]
                      and r["width"]>=W and r["height"]>=H]
            except (requests.RequestException,RuntimeError):continue
            hit=pick(urls[:3])
            if hit:break
    return ("qualified",hit) if hit else ("no verified 4K textless still with safe placement",None)

def gh(method,path,body=None):
    r=requests.request(method,ROOT+path,headers={"Authorization":"Bearer "+os.environ["PUBLISH_TOKEN"].strip(),
                       "Accept":"application/vnd.github+json"},json=body,timeout=40)
    r.raise_for_status()
    return r.json()

def blob(data):
    return gh("POST","/git/blobs",{"encoding":"base64","content":base64.b64encode(data).decode()})["sha"]

def publish(manifest,art):
    head=gh("GET",f"/git/ref/heads/{BRANCH}")["object"]["sha"]
    tree=gh("GET",f"/git/commits/{head}")["tree"]["sha"]
    files=[{"path":k,"mode":"100644","type":"blob","sha":blob(v)} for k,v in art.items()]
    payload=(json.dumps(manifest,separators=(",",":"))+"\n").encode()
    manifest_blob=blob(payload)
    files.append({"path":MANIFEST,"mode":"100644","type":"blob","sha":manifest_blob})
    tr=gh("POST","/git/trees",{"base_tree":tree,"tree":files})["sha"]
    sha=gh("POST","/git/commits",{"tree":tr,"parents":[head],"message":"Refresh Rex Trending title-logo fallback"})["sha"]
    ref=gh("PATCH",f"/git/refs/heads/{BRANCH}",{"sha":sha,"force":False})
    if ref["object"]["sha"]!=sha:raise RuntimeError("Publish receipt mismatch")
    for attempt in range(4):
        try:
            receipt=gh("GET",f"/git/commits/{sha}")
            tree_receipt=gh("GET",f"/git/trees/{receipt['tree']['sha']}")
            published=next((x for x in tree_receipt["tree"] if x["path"]==MANIFEST),{})
            got=gh("GET",f"/git/blobs/{manifest_blob}")
            if published.get("sha")==manifest_blob and base64.b64decode(got["content"])==payload:
                print("Published and verified",sha,flush=True)
                return
        except requests.RequestException:pass
        time.sleep(2**attempt)
    raise RuntimeError("Manifest not yet readable")

def main():
    cv2.setNumThreads(1)
    shared.HEAD={"Authorization":"Bearer "+os.environ["TMDB_TOKEN"].strip(),"Accept":"application/json"}
    token=os.environ.get("TVDB_API_KEY","").strip()
    if token:
        try:
            req={"apikey":token}
            if os.environ.get("TVDB_PIN"):req["pin"]=os.environ["TVDB_PIN"].strip()
            r=requests.post("https://api4.thetvdb.com/v4/login",json=req,timeout=12)
            r.raise_for_status()
            shared.TVDB_HEADERS={"Authorization":"Bearer "+r.json()["data"]["token"]}
        except (requests.RequestException,KeyError,ValueError):print("TVDB unavailable; other sources continue")
    manifest=shared.get(RAW+"main/apple_tv_today_trending_artwork.json",params={"v":int(time.time())}) or {}
    chart=manifest.get("chart",[])
    everyday=manifest.get("posters",{})
    now=int(time.time())
    generated=datetime.fromisoformat(manifest["generatedAt"].replace("Z","+00:00")).timestamp()
    if not 0<=now-generated<5400 or not 1<=len(chart)<=22 or len({r["key"] for r in chart})!=len(chart) or not all(
        r["rank"]==i and re.fullmatch(r"(?:movie|tv):[1-9]\d*",r["key"]) for i,r in enumerate(chart,1)):
        raise RuntimeError("Invalid or stale daily chart")
    prior=shared.get(RAW+BRANCH+"/"+MANIFEST,params={"v":now}) or {}
    if prior.get("schemaVersion")!=REVISION:prior={}
    cards={k:v for k,v in prior.get("cards",{}).items() if now-v.get("checked",0)<45*86400 and approved(k,v)}
    candidates={k:v for k,v in prior.get("reviewCandidates",{}).items() if now-v.get("checked",0)<7*86400}
    checked={k:v for k,v in prior.get("checked",{}).items() if now-v.get("at",0)<6*3600}
    jobs=[]; pending_files={}; statuses={}
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        for row in chart:
            k=row["key"]
            if k in shared.EXCLUDED_TITLES:statuses[k]="excluded";continue
            if shared.native(everyday.get(k,{}).get("native")):statuses[k]="ready-made";continue
            
            if k in cards:statuses[k]="qualified";continue
            if k in checked and k not in STUDIO_APPROVALS:statuses[k]=checked[k]["reason"];continue
            jobs.append((row,pool.submit(scan,row)))
        for row,f in jobs:
            k=row["key"]
            try:reason,hit=f.result()
            except Exception as exc:
                print("Retry",k,type(exc).__name__,flush=True);statuses[k]="provider check pending";continue
            statuses[k]=reason
            checked[k]={"at":now,"reason":reason}
            if hit:
                record,data=hit
                if not approved(k,record):
                    candidates[k]={**record,"checked":now}
                    statuses[k]="candidate only; studio provenance unverified"
                    checked[k]["reason"]=statuses[k]
                    continue
                record["studioEvidence"]=STUDIO_APPROVALS[k]["evidence"]
                file="trending-composites/"+k.replace(":","-")+"-"+hashlib.sha256(data).hexdigest()[:16]+".jpg"
                pending_files[file]=data
                cards[k]={**record,"file":file,"checked":now}
    if jobs and all(statuses[r["key"]]=="provider check pending" for r,_ in jobs):
        raise RuntimeError("Every new artwork check failed; preserved the previous publication")
    result={"schemaVersion":REVISION,"generatedAt":datetime.now(timezone.utc).isoformat(),
            "chartGeneratedAt":manifest["generatedAt"],"cards":cards,"checked":checked,"statuses":statuses,"reviewCandidates":candidates}
    print(json.dumps([{"title":r["title"],"status":statuses.get(r["key"])} for r in chart],ensure_ascii=False),flush=True)
    publish(result,pending_files)

if __name__=="__main__":main()
