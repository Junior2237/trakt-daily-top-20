"""Dedicated daily chart scanner; original-image checks adapted from the Ultra HQ verifier."""
import base64, concurrent.futures as cf, json, math, os, re, subprocess, threading, time, unicodedata
from datetime import datetime, timezone
from urllib.parse import urlparse, urljoin
import cv2, numpy as np, requests

TMDB = "https://api.themoviedb.org/3"
HOSTS = {"tmdb":{"image.tmdb.org"}, "tvmaze":{"static.tvmaze.com"},
         "fanart":{"assets.fanart.tv"}, "tvdb":{"artworks.thetvdb.com","thetvdb.com","www.thetvdb.com"}}
ALL = set().union(*HOSTS.values())
FAN = ""
TVDB_HEADERS = None
PROVIDER_REVISION = 2
ALT_LIMIT = 2
OCR_SLOTS = threading.BoundedSemaphore(4)
HEAD = {}
cv2.setNumThreads(1)

def verify_title(im, title, path):
    # Automated jobs can never create a manual visual approval.
    return visible_title(im, title) or visible_title(im, title, enhance=True)


EXCLUDED_TITLES={
    "tv:63174",  # Lucifer
    "movie:16871",  # Drag Me to Hell
    "movie:8413",  # Event Horizon
    "movie:713704",  # Evil Dead Rise
    "movie:1461254",  # Salmokji: Whispering Water
    "movie:11906",  # Suspiria
    "movie:764",  # The Evil Dead
    "movie:807172",  # The Exorcist: Believer
}

SAFE_ZONE=(.06,.08,.94,.64)

QUALITY_VERSION=5

MIN_W,MIN_H,MIN_DETAIL=3840,2160,750

MIN_FINE_DETAIL=0.95

MIN_DETAIL_COVERAGE=0.25

def run_ocr(*args,**kwargs):
    with OCR_SLOTS:
        return subprocess.run(*args,**kwargs)

REJECTED_PATHS={"/yNy8KolDIEiBHviy7ovh1Ec8e3e.jpg","/tPWnJ7aKux8Jw13xTq9cRA2by4o.jpg","/hmYRtv9Wgy0bjTS1cQuqUG448kt.jpg","/jZWGMehUzE3JdEBt9aWMP5GXh7A.jpg"}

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

def norm(s):
    return " ".join(re.findall(r"[a-z0-9]+",unicodedata.normalize("NFKD",str(s)).encode("ascii","ignore").decode().lower()))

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

DATE_POLICY=1

TITLE_POLICY=2

MONTH=r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"

DAY=r"(?:0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?"

YEAR=r"(?:19|20)\d{2}"

WEEKDAY=r"(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)"

PROMO=r"(?:coming|premieres?|premiering|releases?|releasing|opens?|opening|streaming|available|in\s+(?:theat(?:er|re)s|cinemas)|only\s+in|on\s+netflix|starts?|from)"

DATE_PATTERNS=[
    re.compile(r"\b"+MONTH+r"\.?\s+(?:"+YEAR+r"|"+DAY+r")(?:\s*,?\s*"+YEAR+r")?\b",re.I),
    re.compile(r"\b"+DAY+r"\s+"+MONTH+r"\.?(?:\s*,?\s*"+YEAR+r")?\b",re.I),
    re.compile(r"(?<!\d)"+YEAR+r"[-/.](?:0?[1-9]|1[0-2])[-/.](?:0?[1-9]|[12]\d|3[01])(?!\d)"),
    re.compile(r"(?<!\d)(?:0?[1-9]|[12]\d|3[01])\s*[/.-]\s*(?:0?[1-9]|[12]\d|3[01])\s*[/.-]\s*(?:"+YEAR+r"|\d{2})(?!\d)"),
    re.compile(r"\b"+PROMO+r"\b[^\n]{0,35}\b(?:"+YEAR+r"|(?:this|next)\s+(?:"+WEEKDAY+r"|week|month|summer|winter|spring|fall|autumn)|"+WEEKDAY+r"|(?:0?[1-9]|1[0-2])\s*[/.-]\s*(?:0?[1-9]|[12]\d|3[01]))\b",re.I),
    # Common date-only promotional lettering: 12.18, 07/17, 17.07.
    # Require a two-digit second component, and valid month/day bounds.
    re.compile(r"(?<![\w\d])(?:(?:0?[1-9]|1[0-2])\s*[./]\s*(?:0[1-9]|[12]\d|3[01])|(?:0?[1-9]|[12]\d|3[01])\s*[./]\s*(?:0[1-9]|1[0-2]))(?![\w\d])"),
]

def promotional_date(text,title):
    t=unicodedata.normalize("NFKD",str(text)).encode("ascii","ignore").decode().lower()
    # Exempt complete official title phrases, not individual numbers or months.
    words=norm(title).split()
    if words:
        pattern=r"(?<!\w)"+r"[\W_]+".join(re.escape(w) for w in words)+r"(?!\w)"
        # Do not erase a standalone year when it is directly preceded by release language.
        def title_replacement(m):
            if len(words)==1 and words[0].isdigit() and re.search(PROMO+r"\s*$",t[max(0,m.start()-35):m.start()],re.I):
                return m.group(0)
            return " "
        t=re.sub(pattern,title_replacement,t)
    # OCR sometimes splits a month and a date onto separate lines.
    t=re.sub(r"\s+"," ",t)
    for pattern in DATE_PATTERNS:
        match=pattern.search(t)
        if match:return match.group(0)
    return None

def scan_release_date(im,title):
    # Whole image plus overlapping upper/lower panels at higher effective detail.
    # Never limit date recognition to the title's menu-safe area.
    h,w=im.shape[:2]
    views=[(im,2400,"11"),(im[:round(h*.60)],3000,"11"),(im[round(h*.40):],3000,"11")]
    for view,max_width,mode in views:
        if view.shape[1]>max_width:
            scale=max_width/view.shape[1]
            view=cv2.resize(view,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA)
        ok,buf=cv2.imencode(".png",view)
        if not ok:raise RuntimeError("Date OCR encoding failed")
        result=run_ocr(["tesseract","stdin","stdout","-l","eng","--psm",mode],input=buf.tobytes(),capture_output=True,timeout=30,env={**os.environ,"OMP_THREAD_LIMIT":"1"})
        if result.returncode!=0:raise RuntimeError("Date OCR failed")
        match=promotional_date(result.stdout.decode("utf-8","replace"),title)
        if match:return match
    return None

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

def visible_title(im,title,zone=SAFE_ZONE,enhance=False):
    # Require prominent, spatially coherent title lettering, not isolated OCR noise.
    h,w=im.shape[:2]
    cw=min(w,round(h*16/9));ch=min(h,round(w*9/16))
    cropped=im[(h-ch)//2:(h-ch)//2+ch,(w-cw)//2:(w-cw)//2+cw]
    x1,y1,x2,y2=zone
    safe=cropped[round(ch*y1):round(ch*y2),round(cw*x1):round(cw*x2)]
    scale=min(1,2200/safe.shape[1])
    if scale<1:safe=cv2.resize(safe,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA)
    if enhance:
        gray=cv2.cvtColor(safe,cv2.COLOR_BGR2GRAY)
        safe=cv2.createCLAHE(clipLimit=2.0,tileGridSize=(8,8)).apply(gray)
    sh,sw=safe.shape[:2]
    fullw=cw*scale;fullh=ch*scale
    target=norm(title)
    if not target:return None
    short=len(target.replace(" ",""))<=3
    tokens=target.split()
    ok,buf=cv2.imencode(".png",safe)
    if not ok:return None
    evidence=[]
    for mode in ("11","6","12"):
        r=run_ocr(["tesseract","stdin","stdout","-l","eng","--psm",mode,"tsv"],input=buf.tobytes(),capture_output=True,timeout=30,env={**os.environ,"OMP_THREAD_LIMIT":"1"})
        if r.returncode!=0:continue
        lines={}
        for raw in r.stdout.decode("utf-8","replace").splitlines()[1:]:
            a=raw.split("\t",11)
            if len(a)!=12 or a[0]!="5" or not norm(a[11]):continue
            try:
                x,y,bw,bh=map(int,a[6:10]);conf=float(a[10])
                if conf<0 or bw<=0 or bh<=0:continue
            except ValueError:continue
            k=tuple(a[1:5]);lines.setdefault(k,[]).append((norm(a[11]),x,y,bw,bh,conf))
        candidates=[]
        for k,words in lines.items():
            candidates.append(words)
            # Permit stacked title lines in the same OCR block, not unrelated regions.
            same=[v for j,v in lines.items() if j[:3]==k[:3] and j!=k and v[0][2]>words[0][2] and v[0][2]-words[-1][2]<=fullh*.16]
            if not short:
                candidates.extend([words+v for v in same])
                if len(same)>1:candidates.append(words+sum(same,[]))
        found=None
        for words in candidates:
            for start in range(len(words)):
                for end in range(start+1,min(len(words),start+len(tokens)+3)+1):
                    part=words[start:end]
                    recognized=" ".join(p[0] for p in part)
                    if recognized!=target and (short or recognized.replace(" ","")!=target.replace(" ","")):continue
                    if short and (start!=0 or end!=len(words)):continue
                    confidence=sum(p[5] for p in part)/len(part)
                    left=min(p[1] for p in part);right=max(p[1]+p[3] for p in part)
                    top=min(p[2] for p in part);bottom=max(p[2]+p[4] for p in part)
                    width=(right-left)/fullw;height=(bottom-top)/fullh
                    letter_height=max(p[4] for p in part)/fullh
                    if confidence<(75 if short else 65) or min(p[5] for p in part)<40:continue
                    if width<(.025 if short else .075) or letter_height<(.045 if short else .032):continue
                    if right>=sw or bottom>=sh or left<=0 or top<=0:continue
                    found={"confidence":round(confidence,2),"width":round(width,4),"height":round(height,4),"letterHeight":round(letter_height,4),"mode":mode,"box":[round(left/fullw,4),round(top/fullh,4),round(right/fullw,4),round(bottom/fullh,4)]}
                    break
                if found:break
            if found:break
        if found:
            evidence.append(found)
            if not short:return {"passes":1,**found}
            for p in evidence[:-1]:
                if max(abs(a-b) for a,b in zip(p["box"],found["box"]))<.025:
                    return {"passes":2,**found}
    return None

def assess(c,title,diagnostic=False):
    path="/"+c["url"].rsplit("/",1)[-1] if c["provider"]=="tmdb" else c["url"]
    reasons=[]
    measurements={}
    def reject():
        print("ARTWORK_REJECTED",json.dumps({"title":title,"provider":c["provider"],
              "path":path,"reasons":reasons,**measurements}),flush=True)
        return None
    if path in REJECTED_PATHS:
        reasons.append("previously_rejected")
        return reject()
    try:
        im=download(c["url"])
    except Exception as exc:
        status=getattr(getattr(exc,"response",None),"status_code",None)
        if status not in (404,410):
            raise RuntimeError("Retry the original artwork download") from exc
        reasons.append("source_missing")
        measurements.update({"httpStatus":status,"errorType":type(exc).__name__})
        return reject()
    h,w=im.shape[:2]
    measurements.update({"width":w,"height":h})
    if w<MIN_W or h<MIN_H:reasons.append("below_4k")
    if abs(w/h-16/9)>=.08:reasons.append("wrong_aspect_ratio")
    if reasons:return reject()
    # Match the actual center-cover crop before testing title placement.
    cw=min(w,round(h*16/9));ch=min(h,round(w*9/16))
    ox=(w-cw)//2;oy=(h-ch)//2
    cropped=im[oy:oy+ch,ox:ox+cw]
    scale=min(1,1800/cw)
    thumb=cv2.resize(cropped,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA) if scale<1 else cropped
    gray=cv2.cvtColor(cv2.resize(thumb,(640,360),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY)
    sharp=float(cv2.Laplacian(gray,cv2.CV_32F).var())
    measurements["detail"]=round(sharp,2)
    if sharp<MIN_DETAIL:reasons.append("low_overall_detail")
    if reasons and not diagnostic:return reject()
    fine,coverage=fine_detail(cropped)
    measurements.update({"fineDetail":round(fine,4),"detailCoverage":round(coverage,4)})
    if fine<MIN_FINE_DETAIL:reasons.append("low_fine_detail")
    if coverage<MIN_DETAIL_COVERAGE:reasons.append("low_detail_coverage")
    if reasons and not diagnostic:return reject()
    try:
        title_evidence=verify_title(im,title,path)
        if not title_evidence:
            reasons.append("title_not_verified_in_safe_area")
            if diagnostic:
                full=visible_title(im,title,zone=(0,0,1,1))
                if full:
                    measurements["fullFrameTitleBox"]=full["box"]
                    x1,y1,x2,y2=full["box"]
                    sx1,sy1,sx2,sy2=SAFE_ZONE
                    reasons[-1]="title_outside_safe_area" if x1<=sx1 or y1<=sy1 or x2>=sx2 or y2>=sy2 else "title_ocr_crop_mismatch"
    except Exception as exc:
        raise RuntimeError("Retry the title check") from exc
    if reasons and not diagnostic:return reject()
    try:
        date=scan_release_date(im,title)
        if date:
            reasons.append("printed_release_date")
            measurements["printedDate"]=date
            print(json.dumps({"DATE_REJECTED":path,"title":title,"date":date}),flush=True)
    except Exception as exc:
        raise RuntimeError("Retry the release-date check") from exc
    if reasons:return reject()
    # Real original dimensions, then image detail. Never artificially upscale.
    # Prefer native UHD, then resolution and measured detail.
    score=2*min(fine/3,2)+2*coverage+min(math.log1p(sharp)/7,2)+.10*math.log2(w*h)
    return {"path":"/"+c["url"].rsplit("/",1)[-1] if c["provider"]=="tmdb" else c["url"],"provider":c["provider"],"width":w,"height":h,"titleCheck":"ocr-title","titlePolicy":TITLE_POLICY,"titleEvidence":title_evidence,"menuSafe":True,"safeZone":list(SAFE_ZONE),"qualityVersion":QUALITY_VERSION,"dateCheck":DATE_POLICY,"score":round(score,4),"detail":round(sharp,2),"fineDetail":round(fine,4),"detailCoverage":round(coverage,4)}

TARGET = "https://api.github.com/repos/Junior2237/rex-poster-test/contents/apple_tv_today_trending_artwork.json"
CATALOG = "https://raw.githubusercontent.com/Junior2237/rex-poster-test/main/apple_tv_ultra_landscapes.json"
RANK_LIMIT = 22
SCAN_LIMIT = 6
CANDIDATES_PER_TITLE = 8
RESCAN_SECONDS = 6 * 3600
EXCLUDED_TITLES.add("tv:4556")

def daily_chart():
    seen, rows = set(), []
    for page in (1, 2):
        data = get(TMDB + "/trending/all/day", HEAD, {"language":"en-US","page":page})
        if not isinstance(data,dict) or not isinstance(data.get("results"),list) or not data["results"]:
            raise RuntimeError("Incomplete combined daily chart")
        for row in data["results"]:
            key = f"{row.get('media_type')}:{row.get('id')}"
            if not re.fullmatch(r"(movie|tv):[1-9]\d*", key) or key in seen:
                continue
            seen.add(key)
            rows.append({"key":key,"title":row.get("title") or row.get("name") or "Untitled","rank":len(rows)+1,"releaseDate":row.get("release_date") or row.get("first_air_date") or ""})
            if len(rows) == RANK_LIMIT:
                return rows
        if data.get("total_pages") == page:
            return rows
    return rows

def native(record):
    return bool(record and record.get("provider") == "tmdb" and
                re.fullmatch(r"/[A-Za-z0-9_-]+\.(?:jpe?g|png|webp)", record.get("path",""), re.I) and
                record.get("path") not in REJECTED_PATHS and
                record.get("qualityVersion") == QUALITY_VERSION and record.get("titlePolicy") == TITLE_POLICY and
                record.get("dateCheck") == 1 and record.get("menuSafe") is True and
                record.get("safeZone") == list(SAFE_ZONE) and record.get("titleCheck") == "ocr-title" and
                record.get("width",0) >= MIN_W and record.get("height",0) >= MIN_H and
                abs(record["width"] / record["height"] - 16/9) < .08 and record.get("detail",0) >= MIN_DETAIL and
                record.get("fineDetail",0) >= MIN_FINE_DETAIL and record.get("detailCoverage",0) >= MIN_DETAIL_COVERAGE and
                isinstance(record.get("titleEvidence"),dict))

def manifest_at(headers):
    r = requests.get(TARGET,headers=headers,params={"ref":"main"},timeout=25)
    if r.status_code == 404:
        return None, {}
    r.raise_for_status()
    obj = r.json()
    old = json.loads(base64.b64decode(obj["content"]))
    if old.get("schemaVersion") != 1 or not isinstance(old.get("entries"),dict):
        raise RuntimeError("Refusing to overwrite an invalid daily manifest")
    return obj["sha"], old

def publish_manifest(headers, sha, value):
    data = base64.b64encode((json.dumps(value,ensure_ascii=False,separators=(",",":"))+"\n").encode()).decode()
    payload = {"branch":"main","message":"Refresh the daily Rex Trending artwork checks","content":data}
    if sha:
        payload["sha"] = sha
    r = requests.put(TARGET,headers=headers,json=payload,timeout=30)
    r.raise_for_status()
    print("Published daily Trending artwork:", r.json()["commit"]["sha"], flush=True)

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

def candidate_key(candidate):
    # Keep existing TMDB progress compatible; external URLs are cross-provider unique.
    return candidate["url"].rsplit("/",1)[-1] if candidate["provider"]=="tmdb" else candidate["url"]

def other_galleries(kind,ident):
    ids = get(f"{TMDB}/{kind}/{ident}/external_ids",HEAD) or {}
    return {
        "tvmaze": lambda:maze_gallery(kind,ids),
        "fanart": lambda:fanart_gallery(kind,ident,ids),
        "tvdb": lambda:tvdb_gallery(kind,ids),
    }

def alternate(candidate):
    return bool(candidate and candidate.get("provider") in {"tvmaze","fanart","tvdb"}
                and safe_url(candidate.get("path"),candidate["provider"])
                and candidate.get("qualityVersion")==QUALITY_VERSION
                and candidate.get("titlePolicy")==TITLE_POLICY
                and candidate.get("dateCheck")==1 and candidate.get("menuSafe") is True
                and candidate.get("safeZone")==list(SAFE_ZONE)
                and candidate.get("width",0)>=MIN_W and candidate.get("height",0)>=MIN_H
                and abs(candidate["width"]/candidate["height"]-16/9)<.08
                and candidate.get("detail",0)>=MIN_DETAIL and candidate.get("fineDetail",0)>=MIN_FINE_DETAIL
                and candidate.get("detailCoverage",0)>=MIN_DETAIL_COVERAGE
                and isinstance(candidate.get("titleEvidence"),dict))

def audit_alternates(kind,ident,title,prior,now):
    state = dict(prior.get("alternates",{}))
    for source,load in other_galleries(kind,ident).items():
        previous = state.get(source,{})
        if alternate(previous.get("best")) or (previous.get("complete") and now-previous.get("checked",0)<RESCAN_SECONDS):
            continue
        if (source=="tvmaze" and kind!="tv") or (source=="fanart" and not FAN) or (source=="tvdb" and not TVDB_HEADERS):
            state[source]={"status":"not applicable" if source=="tvmaze" else "unavailable","checked":now,
                           "complete":True,"candidateCount":0}
            continue
        try:
            candidates={}
            for c in load():
                if not c or c.get("language") not in (None,"","en","eng","00","null"): continue
                w,h=c["width"],c["height"]
                if (w and w<MIN_W) or (h and h<MIN_H) or (w and h and abs(w/h-16/9)>=.08):continue
                candidates[c["url"]]=c
            seen=set(previous.get("tried",[])) if not previous.get("complete") else set()
            pool=sorted(candidates.values(),key=lambda c:(c.get("language") not in ("en","eng"),-c["width"]*c["height"],-c["votes"],c["url"]))
            remaining=[c for c in pool if candidate_key(c) not in seen]
            best=None
            for c in remaining[:ALT_LIMIT]:
                try:
                    art=assess(c,title)
                except RuntimeError:
                    continue
                seen.add(candidate_key(c))
                if alternate(art):
                    best=art
                    break
            state[source]={"status":"verified" if best else "checked","checked":now,"candidateCount":len(pool),
                           "tried":sorted(seen)[-120:],"complete":bool(best) or all(candidate_key(c) in seen for c in remaining)}
            if best: state[source]["best"]=best
        except Exception as exc:
            state[source]={**previous,"status":"retry","checked":now,"complete":False}
            print("Alternate source will retry:",source,kind,ident,type(exc).__name__,flush=True)
    return state

def audit_today(row, prior, now):
    key, title = row["key"],row["title"]
    kind, ident = key.split(":")
    try:
        alternatives=audit_alternates(kind,int(ident),title,prior,now)
    except Exception as exc:
        alternatives=dict(prior.get("alternates",{}))
        print("Alternate lookups will retry:",key,type(exc).__name__,flush=True)
    provider_state={"providerRevision":PROVIDER_REVISION,"alternates":alternatives}
    alternate_pending=len(alternatives)!=3 or any(not a.get("complete") for a in alternatives.values())
    eligible = {}
    for c in tmdb_gallery(kind, int(ident)):
        if not c: continue
        w, h = c["width"], c["height"]
        if w < MIN_W or h < MIN_H or abs(w/h-16/9) >= .08: continue
        eligible[c["url"]] = c
    tried = set(prior.get("tried",[]))
    if prior.get("complete") and now - prior.get("checked",0) >= RESCAN_SECONDS:
        tried = set()
    choices = sorted(eligible.values(),key=lambda c: (c["language"]!="en", -c["votes"], -c["width"]*c["height"], c["url"]))
    remaining = [c for c in choices if c["url"].rsplit("/",1)[-1] not in tried]
    for c in remaining[:CANDIDATES_PER_TITLE]:
        try:
            result = assess(c,title)
        except RuntimeError:
            continue
        if result and native(result):
            return {"lastSeen":now,"checked":now,"title":title,"complete":True,"auto":result,**provider_state}
        tried.add(c["url"].rsplit("/",1)[-1])
    return {"lastSeen":now,"checked":now,"title":title,"complete":not alternate_pending and all(c["url"].rsplit("/",1)[-1] in tried for c in remaining),
            "tried":sorted(tried)[-320:],**provider_state}

def prepare(chart, old, available, now):
    entries = {k:v for k,v in old.items() if v.get("lastSeen",0) >= now - 14*86400}
    pending = []
    for row in chart:
        key = row["key"]
        if key in EXCLUDED_TITLES:
            entries.pop(key,None)
            continue
        earlier = entries.get(key,{})
        if earlier.get("title") != row["title"]:
            earlier = {}
        earlier = {**earlier,"title":row["title"],"lastSeen":now}
        entries[key] = earlier
        approved = available.get(key) or {}
        if native(earlier.get("auto")) or native(approved.get("native")) or native(approved.get("best")):
            continue
        if earlier.get("providerRevision") == PROVIDER_REVISION and earlier.get("complete") and now - earlier.get("checked",0) < RESCAN_SECONDS:
            continue
        pending.append(row)
    # Never let large galleries at rank one starve new Trending arrivals.
    pending.sort(key=lambda r: (entries[r["key"]].get("checked",0),r["rank"]))
    return entries, pending[:SCAN_LIMIT]

def main():
    global HEAD,FAN,TVDB_HEADERS
    FAN=os.environ.get("FANART_API_KEY","").strip()
    tvdb=os.environ.get("TVDB_API_KEY","").strip()
    TVDB_HEADERS=None
    if tvdb:
        try:
            body={"apikey":tvdb}
            pin=os.environ.get("TVDB_PIN","").strip()
            if pin:body["pin"]=pin
            login=requests.post("https://api4.thetvdb.com/v4/login",json=body,timeout=12)
            login.raise_for_status()
            TVDB_HEADERS={"Authorization":"Bearer "+login.json()["data"]["token"],"Accept":"application/json"}
        except Exception:
            print("TVDB login unavailable; other sources continue",flush=True)
    HEAD = {"Authorization":"Bearer "+os.environ["TMDB_TOKEN"].strip(),"Accept":"application/json"}
    github = {"Authorization":"Bearer "+os.environ["PUBLISH_TOKEN"].strip(),"Accept":"application/vnd.github+json"}
    now = int(time.time())
    chart = daily_chart()
    if not chart:
        raise RuntimeError("Empty chart")
    sha, old = manifest_at(github)
    shared = get(CATALOG) or {}
    available = shared.get("posters",{}) if shared.get("qualityVersion")==QUALITY_VERSION and shared.get("titlePolicy")==TITLE_POLICY else {}
    entries, pending = prepare(chart,old.get("entries",{}),available,now)
    error_count = 0
    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {pool.submit(audit_today,row,entries[row["key"]],now):row for row in pending}
        for result in cf.as_completed(jobs):
            row = jobs[result]
            try:
                entries[row["key"]] = result.result()
                print("Checked",row["key"],row["title"],"approved" if entries[row["key"]].get("auto") else "no approved artwork yet",flush=True)
            except Exception as exc:
                error_count += 1
                print("Artwork check will retry:",row["key"],type(exc).__name__,flush=True)
    active = {row["key"] for row in chart} - EXCLUDED_TITLES
    artwork = {}
    for key in active:
        prior = entries.get(key,{})
        stock = available.get(key) or {}
        for record in (prior.get("auto"),stock.get("best"),stock.get("native")):
            if native(record):
                confirmed=[a.get("best") for a in prior.get("alternates",{}).values() if alternate(a.get("best"))]
                cover=max([record]+confirmed,key=lambda a:a.get("score",0))
                artwork[key] = {"native":record,"best":cover}
                break
    manifest = {"schemaVersion":1,"qualityVersion":QUALITY_VERSION,"titlePolicy":TITLE_POLICY,
                "generatedAt":datetime.now(timezone.utc).isoformat(),"chart":chart,"entries":entries,
                "posters":artwork}
    publish_manifest(github,sha,manifest)
    if pending and error_count == len(pending):
        raise RuntimeError("Daily chart published but all artwork checks need retry")

if __name__ == "__main__":
    main()
