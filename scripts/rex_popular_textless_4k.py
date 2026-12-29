"""Isolated Popular poster quality upgrade. No writes to other Rex catalogs."""
import os, re, requests, time, json, base64, hashlib, threading, tempfile, random, math
import cv2, numpy as np
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse, urljoin
from pathlib import Path
from PIL import ImageFile
TMDB="https://api.themoviedb.org/3"
TRAKT="https://api.trakt.tv"
CDN="https://image.tmdb.org/t/p/original"
PUBLIC="https://raw.githubusercontent.com/Junior2237/rex-poster-test/main/"
HOSTS={"tmdb":{"image.tmdb.org"},"tvmaze":{"static.tvmaze.com"},"fanart":{"assets.fanart.tv"},"tvdb":{"artworks.thetvdb.com","thetvdb.com","www.thetvdb.com"}}
ALL_HOSTS=set().union(*HOSTS.values())
local=threading.local()
REJECTED_POSTERS={"/q8oPUh5C2VobBBTqvtiOz0GNJrX.jpg","/iXFOL9hCoCHFGACjJSIrY8eLlSY.jpg"}
def geometry(w,h):
    return isinstance(w,(int,float)) and isinstance(h,(int,float)) and w>=2560 and h>=3840 and .60<=w/h<=.75 and w*h<=50_000_000
def valid_path(path,ext):
    return isinstance(path,str) and re.fullmatch(r"/[A-Za-z0-9_-]+[.]"+ext,path,re.I)
def safe_url(url,provider=None):
    if not isinstance(url,str):return False
    p=urlparse(url)
    return (p.scheme=="https" and p.hostname in (HOSTS[provider] if provider else ALL_HOSTS) and not p.username and not p.password and p.port in (None,443) and not p.query and not p.fragment and bool(re.fullmatch(r"/[A-Za-z0-9_./%~-]+[.](?:jpe?g|png|webp)",p.path,re.I)) and ".." not in p.path)
def credential(name):
    value=os.environ.get(name,"").strip()
    if not value or any(c.isspace() or ord(c)<32 or ord(c)>=127 for c in value):raise RuntimeError("Invalid credential "+name)
    return value
def init_models():
    global model_file,text_model_file
    cv2.setNumThreads(1)
    MODEL_URL = "https://media.githubusercontent.com/media/opencv/opencv_zoo/f12e12798e8314f7c074a6656816c048dcc95b7a/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"
    model_bytes = requests.get(MODEL_URL, timeout=45)
    model_bytes.raise_for_status()
    if hashlib.sha256(model_bytes.content).hexdigest() != "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4":
        raise RuntimeError("Unexpected face detector model checksum")
    model_file = os.path.join(tempfile.gettempdir(), "rex-yunet.onnx")
    with open(model_file, "wb") as model_output:
        model_output.write(model_bytes.content)
    TEXT_MODEL_URL = "https://media.githubusercontent.com/media/opencv/opencv_zoo/b32d27c8f138ffd625efc52e2d82f8b7d54dabc7/models/text_detection_ppocr/text_detection_en_ppocrv3_2023may.onnx"
    text_model = requests.get(TEXT_MODEL_URL, timeout=60)
    text_model.raise_for_status()
    if hashlib.sha256(text_model.content).hexdigest() != "03f550c6b406fda8bf54bd8327815f6c7e2edd98cea02348c93d879254366587":
        raise RuntimeError("Unexpected scene-text model checksum")
    text_model_file = os.path.join(tempfile.gettempdir(), "rex-ppocrv3.onnx")
    with open(text_model_file, "wb") as model_output:
        model_output.write(text_model.content)
def is_transient(response):
    code = response.status_code
    return code in (408, 429) or 500 <= code <= 599 or (
        code == 403 and ("Retry-After" in response.headers or response.headers.get("X-RateLimit-Remaining") == "0")
    )

def wait_to_retry(attempt, response=None):
    delay = 2 ** (attempt + 1)
    if response is not None:
        try:
            delay = max(delay, int(response.headers.get("Retry-After", "")))
        except (TypeError, ValueError):
            pass
    time.sleep(min(60, delay))

def read_response(url, *, label, timeout=25, **kwargs):
    for attempt in range(4):
        response = None
        try:
            response = requests.get(url, timeout=timeout, **kwargs)
        except requests.exceptions.SSLError:
            raise RuntimeError(f"{label}: TLS certificate validation failed") from None
        except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError) as exc:
            failure = type(exc).__name__
        except requests.RequestException as exc:
            raise RuntimeError(f"{label}: {type(exc).__name__}") from None
        else:
            if not is_transient(response):
                return response
            failure = f"HTTP {response.status_code}"
        if attempt < 3:
            print(f"{label}: {failure}; retrying read ({attempt + 2}/4)", flush=True)
            wait_to_retry(attempt, response)
    raise RuntimeError(f"{label}: unavailable after 4 attempts ({failure})")

def publish_manifest(api, headers, original_sha, manifest_bytes):
    payload = {"message":"Refresh Popular native 4K textless posters","branch":"main","sha":original_sha,
               "content":base64.b64encode(manifest_bytes).decode("ascii")}
    intended_sha = hashlib.sha1(f"blob {len(manifest_bytes)}".encode("ascii") + bytes(1) + manifest_bytes).hexdigest()
    max_attempts = 6
    for attempt in range(max_attempts):
        response = None
        try:
            response = requests.put(api, headers=headers, json=payload, timeout=25)
        except requests.exceptions.SSLError:
            raise RuntimeError("Manifest publish: TLS certificate validation failed") from None
        except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError) as exc:
            failure = type(exc).__name__
            can_retry = True
        except requests.RequestException as exc:
            raise RuntimeError(f"Manifest publish: {type(exc).__name__}") from None
        else:
            code = response.status_code
            if code in (200, 201):
                return
            failure = f"HTTP {code}"
            # Other files can be committed to main while this write is in flight.
            # A 409 is retryable only if readback confirms our target blob is unchanged.
            can_retry = code == 409 or is_transient(response)
            if not can_retry and code not in (409, 422):
                hint = "; check publish token access and branch permissions" if code in (401, 403, 404) else ""
                raise RuntimeError(f"Manifest publish failed ({failure}){hint}")
        # A failed response may hide a committed write. Never rebase a finished scan.
        if can_retry and attempt + 1 < max_attempts:
            print(f"Manifest publish: {failure}; checking GitHub before retry ({attempt + 2}/{max_attempts})", flush=True)
            wait_to_retry(attempt, response)
            if response is not None and response.status_code == 409:
                time.sleep(random.uniform(0, 2))
        live = read_response(api, label="Manifest publish readback", headers={**headers,"Cache-Control":"no-cache"}, params={"ref":"main"})
        if live.status_code != 200:
            raise RuntimeError(f"Manifest publish failed ({failure}); readback HTTP {live.status_code}")
        live_sha = live.json().get("sha")
        if live_sha == intended_sha:
            print("GitHub already committed the intended manifest; verified by blob SHA", flush=True)
            return
        if live_sha != original_sha:
            raise RuntimeError("Manifest changed during this run; refusing to overwrite the newer catalog")
        if not can_retry:
            raise RuntimeError(f"Manifest publish failed ({failure}); original catalog is unchanged")
    raise RuntimeError(f"Manifest publish unavailable after {max_attempts} attempts ({failure}); original catalog is unchanged")

def detect_image(image):
    try:
        if image is None:
            return None
        h,w = image.shape[:2]
        if max(w,h)>1440:
            scale=1440/max(w,h); image=cv2.resize(image,(round(w*scale),round(h*scale)),interpolation=cv2.INTER_AREA)
        h,w = image.shape[:2]
        if not hasattr(local,"detector"):
            local.detector = cv2.FaceDetectorYN.create(model_file,"",(w,h),.62,.3,5000)
        boxes = []
        def scan(frame, ox, oy, fw, fh, max_side, mirror=False):
            scale=min(1,max_side/max(frame.shape[:2]))
            if scale < 1:
                frame=cv2.resize(frame,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA)
            ih,iw=frame.shape[:2]
            if mirror:
                frame=cv2.flip(frame,1)
            local.detector.setInputSize((iw,ih))
            _,faces=local.detector.detect(frame)
            if faces is None:
                return
            for face in faces:
                x,y,bw,bh=map(float,face[:4])
                if mirror:
                    x=iw-x-bw
                box=((ox+x/iw*fw)/w,(oy+y/ih*fh)/h,(ox+(x+bw)/iw*fw)/w,(oy+(y+bh)/ih*fh)/h)
                area=(box[2]-box[0])*(box[3]-box[1])
                if area<.0015:
                    continue
                if any(intersection(box,b)/max(1e-9,min(area,(b[2]-b[0])*(b[3]-b[1])))>.75 for b in boxes):
                    continue
                boxes.append(box)
        scan(image,0,0,w,h,960)
        scan(image,0,0,w,h,640,True)
        # An overlapping lower crop helps detect unusually large or
        # partially cropped faces in the title zone (e.g. Pluribus).
        y=int(h*.35)
        scan(image[y:,:],0,y,w,h-y,960)
        return (w/h,boxes)
    except (requests.RequestException,cv2.error,ValueError):
        return None

def text_regions(image):
    # Preserve the portrait geometry; pad rather than stretch.
    # OpenCV Zoo PP-OCRv3 preprocessing, with explicit per-channel normalization.
    if not hasattr(local, "text_detector"):
        detector = cv2.dnn_TextDetectionModel_DB(cv2.dnn.readNet(text_model_file))
        detector.setBinaryThreshold(.25)
        detector.setPolygonThreshold(.42)
        detector.setUnclipRatio(1.6)
        detector.setMaxCandidates(300)
        detector.setInputParams(1.0, (736,736), (0,0,0))
        local.text_detector = detector
    h,w = image.shape[:2]
    scale = min(736/w,736/h)
    nw,nh = max(1,round(w*scale)),max(1,round(h*scale))
    canvas = np.full((736,736,3),114,dtype=np.uint8)
    canvas[:nh,:nw] = cv2.resize(image,(nw,nh),interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
    blob = (canvas.astype(np.float32)-np.array([123.675,116.28,103.53],dtype=np.float32))/(255*np.array([.229,.224,.225],dtype=np.float32))
    polygons, confidences = local.text_detector.detect(blob)
    result = []
    for poly, confidence in zip(polygons,confidences):
        points = np.asarray(poly,dtype=np.float32).reshape(-1,2)
        x,y,bw,bh = cv2.boundingRect(points)
        if x >= nw or y >= nh or x+bw <= 0 or y+bh <= 0:
            continue
        # Reject even a small credible word or title fragment.
        if min(bw,bh) >= 5 and bw*bh >= 55:
            result.append((float(confidence),x,y,bw,bh))
    return result

def text_check_image(image):
    # Whole image plus overlapping bands, to catch smaller credits and
    # lettering at either end of the poster. No text recognition needed.
    if text_regions(image):
        return "text"
    h,w = image.shape[:2]
    for lo,hi in ((0,.60),(.40,1)):
        crop = image[int(h*lo):max(int(h*lo)+1,int(h*hi)),:w]
        if text_regions(crop):
            return "text"
    return "clear"

def intersection(a, b):
    return max(0, min(a[2], b[2])-max(a[0], b[0])) * max(0, min(a[3], b[3])-max(a[1], b[1]))

def risk(detection, ratio, zone):
    if detection is None:
        return None
    source_ratio, faces = detection
    # A successful scan with zero faces has zero detected overlap.
    if not faces:
        return 0.0
    cw, ch = min(1, ratio/source_ratio), min(1, source_ratio/ratio)
    left, top = (1-cw)/2, (1-ch)/2
    worst = 0.0
    for x1,y1,x2,y2 in faces:
        box = ((x1-left)/cw, (y1-top)/ch, (x2-left)/cw, (y2-top)/ch)
        area = max(1e-9, (box[2]-box[0])*(box[3]-box[1]))
        # A face clipped by the card crop is also a poor composition.
        clipped = 1-intersection(box, (0,0,1,1))/area
        worst = max(worst, intersection(box, zone)/area, clipped)
    return min(1, worst)

ZONES = {
    "top20": [(2/3, (.04,.68,.96,.96)), (5/6, (.04,.68,.96,.96))],
    "trending": [(4/5, (.04,.73,.96,.97))]
}

def max_risk(detection, layout):
    values = [risk(detection, ratio, zone) for ratio,zone in ZONES[layout]]
    return max(values) if all(v is not None for v in values) else None

# Synthetic geometry checks, without any external image dependency.
assert risk((2/3,[(.2,.2,.4,.4)]),2/3,(.04,.68,.96,.96)) == 0
assert risk((2/3,[(.2,.75,.4,.9)]),2/3,(.04,.68,.96,.96)) > .99
assert risk((2/3,[]),2/3,(.04,.68,.96,.96)) == 0
assert risk(None,2/3,(.04,.68,.96,.96)) is None

def display_detail(gray):
    if gray is None or gray.ndim!=2 or min(gray.shape)<100:
        return None
    h,w=gray.shape
    # Match the center crop of the 4:5 oversized card. Compute
    # at the common delivered scale, never upscale a smaller image.
    ch=min(h,round(w/.8))
    y=(h-ch)//2
    gray=gray[y:y+ch,:]
    scale=min(1,780/w)
    if scale<1:
        gray=cv2.resize(gray,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA)
    # Light prefilter suppresses JPEG noise and isolated grain.
    g=cv2.GaussianBlur(gray,(3,3),.65).astype(np.float32)/255
    b=cv2.GaussianBlur(g,(0,0),1.8)
    def energy(a):
        x=cv2.Sobel(a,cv2.CV_32F,1,0,ksize=3)/8
        y=cv2.Sobel(a,cv2.CV_32F,0,1,ksize=3)/8
        return np.sqrt(x*x+y*y)
    e=energy(g)
    eb=energy(b)
    threshold=max(.018,float(np.percentile(e,80)))
    mask=e>=threshold
    if int(mask.sum())<max(100,int(e.size*.002)):
        return None
    # Ratio measures edge definition independently of raw contrast;
    # avoid a saturated 0..1 sharpness score.
    acuity=float(np.median(e[mask]/np.maximum(eb[mask],.008)))
    strength=float(np.percentile(e[mask],60))
    return {"score":round(acuity,5),"edgeStrength":round(strength,5),"width":int(w),"height":int(h)}

FANART=os.environ.get("FANART_API_KEY","").strip()
TVDB=os.environ.get("TVDB_API_KEY","").strip()
PIN=os.environ.get("TVDB_PIN","").strip()
config={"tmdb":"enabled","tvmaze":"enabled","fanart":"configured" if FANART else "missing FANART_API_KEY","tvdb":"configured" if TVDB else "missing TVDB_API_KEY","tpdb":"authorized asset manifest only"}
tvdb_token=None
tvdb_lock=threading.Lock()
def api(url,headers=None,params=None):
    for i in range(3):
        try:
            r=requests.get(url,headers=headers,params=params,timeout=25)
            if r.status_code==404:return None
            if r.status_code==429 or r.status_code>=500:
                time.sleep(2**i);continue
            if not r.ok:raise RuntimeError("HTTP "+str(r.status_code))
            return r.json()
        except requests.RequestException:
            if i==2:raise RuntimeError("Network request failed")
            time.sleep(2**i)
    raise RuntimeError("Provider temporarily unavailable")
def tvdb_headers():
    with tvdb_lock:
        return _tvdb_headers()
def _tvdb_headers():
    global tvdb_token
    if not tvdb_token:
        data={"apikey":TVDB}
        if PIN:data["pin"]=PIN
        r=requests.post("https://api4.thetvdb.com/v4/login",json=data,timeout=30)
        if not r.ok:raise RuntimeError("TVDB login HTTP "+str(r.status_code))
        tvdb_token=r.json()["data"]["token"]
    return {"Authorization":"Bearer "+tvdb_token,"Accept":"application/json"}
def candidate(provider,url,language=None):
    if isinstance(url,str) and url.startswith("http://"):url="https://"+url[7:]
    if not safe_url(url,provider):return None
    return {"provider":provider,"url":url,"language":language}
def tmdb_gallery(kind,ident):
    data=api(f"{TMDB}/{kind}/{ident}/images",HEADERS) or {}
    return [candidate("tmdb","https://image.tmdb.org/t/p/original"+p["file_path"],p.get("iso_639_1")) for p in data.get("posters",[]) if valid_path(p.get("file_path"),"(jpg|jpeg|png|webp)") and geometry(p.get("width"),p.get("height"))],"ok"
def maze_gallery(kind,ids):
    if kind!="tv":return [],"not applicable"
    imdb=ids.get("imdb_id");tvdb=ids.get("tvdb_id")
    if not imdb and not tvdb:return [],"no exact external identifier"
    show=api("https://api.tvmaze.com/lookup/shows",params={"imdb":imdb} if imdb else {"thetvdb":tvdb})
    if not show:return [],"no exact match"
    ext=show.get("externals") or {}
    if not ((imdb and ext.get("imdb")==imdb) or (tvdb and ext.get("thetvdb")==tvdb)):return [],"identity mismatch"
    data=api("https://api.tvmaze.com/shows/"+str(show["id"])+"/images") or []
    return [candidate("tvmaze",(p.get("resolutions",{}).get("original") or {}).get("url")) for p in data if p.get("type")=="poster" and (not (p.get("resolutions",{}).get("original") or {}).get("width") or geometry((p.get("resolutions",{}).get("original") or {}).get("width"),(p.get("resolutions",{}).get("original") or {}).get("height")))],"ok"
def fanart_gallery(kind,ident,ids):
    if not FANART:return [],"credential missing"
    remote=ident if kind=="movie" else ids.get("tvdb_id")
    if not remote:return [],"no TVDB identifier"
    endpoint="movies" if kind=="movie" else "tv"
    data=api(f"https://webservice.fanart.tv/v3/{endpoint}/{remote}",params={"api_key":FANART}) or {}
    return [candidate("fanart",p.get("url"),p.get("lang")) for p in data.get("movieposter" if kind=="movie" else "tvposter",[])],"ok" if data else "not found"
def tvdb_gallery(kind,ids):
    if not TVDB:return [],"credential missing"
    imdb=ids.get("imdb_id");remote=ids.get("tvdb_id") if kind=="tv" else None
    headers=tvdb_headers()
    if not remote and imdb:
        data=api("https://api4.thetvdb.com/v4/search/remoteid/"+imdb,headers) or {}
        expected="series" if kind=="tv" else "movie"
        matches={m[expected]["id"] for m in data.get("data",[]) if isinstance(m.get(expected),dict) and m[expected].get("id")}
        if len(matches)==1:remote=next(iter(matches))
    if not remote:return [],"no unique exact match"
    endpoint="series" if kind=="tv" else "movies"
    data=api(f"https://api4.thetvdb.com/v4/{endpoint}/{remote}/extended",headers) or {}
    return [candidate("tvdb",p.get("image"),p.get("language")) for p in (data.get("data") or {}).get("artworks",[]) if p.get("type")== (2 if kind=="tv" else 14) and (not p.get("width") or geometry(p.get("width"),p.get("height")))],"ok"

def read_candidate(url,provider):
    # Probe original file headers before consuming large downloads; dimensions
    # are independently checked again from the original decoded pixel data.
    for _ in range(4):
        if not safe_url(url,provider):raise ValueError("Unapproved original URL")
        with requests.get(url,timeout=(8,15),stream=True,allow_redirects=False) as r:
            if r.is_redirect:
                url=urljoin(url,r.headers["Location"]);continue
            r.raise_for_status()
            if not r.headers.get("Content-Type","").lower().startswith("image/"):raise ValueError("Not an image")
            parser=ImageFile.Parser(); data=bytearray(); checked=False
            for chunk in r.iter_content(65536):
                data.extend(chunk)
                if len(data)>24*1024*1024:raise ValueError("Oversized image")
                if not checked:
                    parser.feed(chunk)
                    if parser.image:
                        if not geometry(*parser.image.size):return None
                        checked=True
                    elif len(data)>1024*1024:raise ValueError("Image header unavailable")
            if not checked:return None
            im=cv2.imdecode(np.frombuffer(data,dtype=np.uint8),cv2.IMREAD_COLOR)
            if im is None or not geometry(im.shape[1],im.shape[0]):return None
            return im
    raise ValueError("Excessive redirects")

def valid_record(c):
    return (isinstance(c,dict) and c.get("provider") in HOSTS and safe_url(c.get("url"),c["provider"]) and c.get("url") not in REJECTED_POSTERS and "/"+c["url"].rsplit("/",1)[-1] not in REJECTED_POSTERS and geometry(c.get("width"),c.get("height")) and c.get("textCheck")=="clear" and c.get("textModel")=="ppocrv3-en" and c.get("faceCheck")=="clear" and isinstance(c.get("faceRisk"),(int,float)) and 0<=c["faceRisk"]<=.04 and c.get("originalDecoded") is True)

def select_candidate(c):
    url=c["url"]
    if url in REJECTED_POSTERS or "/"+url.rsplit("/",1)[-1] in REJECTED_POSTERS:return None,"rejected"
    im=read_candidate(url,c["provider"])
    if im is None:return None,"below_4k"
    h,w=im.shape[:2]
    if text_check_image(im)!="clear":return None,"printed_text"
    f=max_risk(detect_image(im),"trending")
    if f is None or f>.04:return None,"face_overlap"
    detail=display_detail(cv2.cvtColor(im,cv2.COLOR_BGR2GRAY))
    if not detail or detail["score"]<.8 or detail["edgeStrength"]<.012:return None,"soft_art"
    return dict(url=url,provider=c["provider"],width=w,height=h,textCheck="clear",textModel="ppocrv3-en",faceCheck="clear",faceRisk=round(f,4),originalDecoded=True,detail=detail),"approved"

def chart(kind,face):
    rows=[];seen=set();source_rank=0;source_head=[];plural="movies" if kind=="movie" else "shows"
    for page in (1,2):
        year=datetime.now(timezone.utc).year
        data=api(TRAKT+"/"+plural+"/popular",TRAKT_HEADERS,{"page":page,"limit":40,"years":f"{year-4}-{year}"})
        if not isinstance(data,list):raise RuntimeError("Invalid Popular chart")
        for row in data:
            source_rank+=1
            subject=row.get("movie" if kind=="movie" else "show",row)
            ids=subject.get("ids") or {}
            ident=ids.get("tmdb")
            if not ident and ids.get("imdb"):
                found=api(TMDB+"/find/"+ids["imdb"],HEADERS,{"external_source":"imdb_id"}) or {}
                matches=found.get("movie_results" if kind=="movie" else "tv_results") or []
                if matches:ident=matches[0].get("id")
            if not isinstance(ident,int) or ident<=0 or ident in seen:continue
            seen.add(ident)
            key=f"{kind}:{ident}"
            title=subject.get("title") or subject.get("name") or key
            if len(source_head)<10:source_head.append({"rank":source_rank,"key":key,"title":title})
            lock=(face.get(key) or {}).get("layouts",{}).get("trending",{})
            if lock.get("textCheck")!="clear" or lock.get("faceCheck")!="clear" or not lock.get("posterPath"):continue
            rows.append({"key":key,"title":title,"sourceRank":source_rank})
    # Same 30 verified candidates targeted by Rex; extra headroom for logo and
    # metadata failures without changing order or membership in the widget.
    if not rows:raise RuntimeError("No verified Popular candidates")
    print("POPULAR_FIVE_YEARS_CHART",kind,json.dumps(source_head,ensure_ascii=False),flush=True)
    return rows[:40]

def scan(row,previous):
    kind,ident=row["key"].split(":")
    old=previous.get(row["key"],{})
    now=datetime.now(timezone.utc)
    if valid_record(old.get("artwork")):
        return {**row,"artwork":old["artwork"],"checkedAt":old.get("checkedAt",now.isoformat()),"status":"retained"}
    # Retry negatives daily, errors on the next run. New chart entries scan now.
    try:
        age=(now-datetime.fromisoformat(old["checkedAt"])).total_seconds()
        if 0<=age<86400 and old.get("status")=="no_native_4k":return {**old,**row}
    except (KeyError,ValueError,TypeError):pass
    ids=api(f"{TMDB}/{kind}/{ident}/external_ids",HEADERS) or {}
    galleries=[("tmdb",lambda:tmdb_gallery(kind,ident)),("tvmaze",lambda:maze_gallery(kind,ids)),("fanart",lambda:fanart_gallery(kind,ident,ids)),("tvdb",lambda:tvdb_gallery(kind,ids))]
    providers={};reasons={};valid=[];seen=set();provider_error=False
    offsets={}
    for name,fn in galleries:
        try:
            records,status=fn();records=[x for x in records if x]
            providers[name]={"status":status,"candidates":len(records)}
            # Bound per-run downloads; resume the remaining distinct URLs on
            # the following scan instead of declaring the gallery exhausted.
            records=sorted(records,key=lambda x:x["url"])
            digest=hashlib.sha256("\n".join(c["url"] for c in records).encode()).hexdigest()
            prev=(old.get("offsets") or {}).get(name,{}) if old.get("status")=="retry" else {}
            start=prev.get("next",0) if prev.get("digest")==digest else 0
            if not isinstance(start,int) or not 0<=start<=len(records):start=0
            end=min(start+12,len(records))
            if end<len(records):
                provider_error=True;offsets[name]={"digest":digest,"next":end}
                providers[name]["remaining"]=len(records)-end
            else:offsets[name]={"digest":digest,"next":len(records)}
            for c in records[start:end]:
                if c["url"] in seen:continue
                seen.add(c["url"])
                try:
                    art,reason=select_candidate(c)
                    reasons[reason]=reasons.get(reason,0)+1
                    if art:valid.append(art)
                except (requests.RequestException,ValueError,TypeError,cv2.error, OSError):
                    reasons["image_error"]=reasons.get("image_error",0)+1
                    provider_error=True
                    offsets[name]={"digest":digest,"next":start}
        except Exception as e:
            providers[name]={"status":"error:"+type(e).__name__}
            provider_error=True
    valid.sort(key=lambda x:(x["width"]*x["height"],x["detail"]["score"],x["url"]),reverse=True)
    return {**row,"checkedAt":now.isoformat(),"status":"approved" if valid else "retry" if provider_error else "no_native_4k","artwork":valid[0] if valid else None,"providers":providers,"reasons":reasons,"offsets":offsets}

def self_test():
    assert geometry(2560,3840) and geometry(3000,4500)
    assert not geometry(2000,3000) and not geometry(3840,2160) and not geometry(2560,3200)
    assert safe_url(CDN+"/a.jpg","tmdb") and not safe_url("https://image.tmdb.org.evil.example/a.jpg","tmdb")
    assert not safe_url("https://user:image@image.tmdb.org/a.jpg","tmdb")
    sample=dict(url=CDN+"/a.jpg",provider="tmdb",width=2560,height=3840,textCheck="clear",textModel="ppocrv3-en",faceCheck="clear",faceRisk=.01,originalDecoded=True)
    assert valid_record(sample) and not valid_record({**sample,"width":2000}) and not valid_record({**sample,"textCheck":"text"}) and not valid_record({**sample,"originalDecoded":False})
    print("Popular 4K rules passed")

def main():
    global HEADERS, TRAKT_HEADERS
    self_test();init_models()
    synthetic=np.full((720,480,3),35,dtype=np.uint8)
    cv2.putText(synthetic,"MEET THE",(30,560),cv2.FONT_HERSHEY_SIMPLEX,1.65,(255,255,255),4,cv2.LINE_AA)
    assert text_check_image(synthetic)=="text" and text_check_image(np.full((720,480,3),35,dtype=np.uint8))=="clear"
    HEADERS={"Authorization":"Bearer "+credential("TMDB_TOKEN"),"Accept":"application/json"}
    TRAKT_HEADERS={"trakt-api-version":"2","trakt-api-key":credential("TRAKT_CLIENT_ID"),"Accept":"application/json"}
    registry=api(PUBLIC+"artwork_overrides.json")
    if registry.get("schemaVersion")!=1:raise RuntimeError("Invalid rejected-art registry")
    REJECTED_POSTERS.update(registry.get("rejectedPosterPaths",[]))
    face=api(PUBLIC+"face_safe_posters.json")
    if face.get("schemaVersion")!=1 or face.get("algorithm") not in ("yunet-ppocr-v3","yunet-ppocr-v4","yunet-ppocr-v5"):raise RuntimeError("Invalid face-safe catalog")
    endpoint="https://api.github.com/repos/Junior2237/rex-poster-test/contents/popular_textless_4k.json"
    headers={"Authorization":"Bearer "+credential("PUBLISH_TOKEN"),"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28"}
    response=read_response(endpoint,label="Current Popular 4K catalog",headers=headers,params={"ref":"main"})
    response.raise_for_status()
    f=response.json()
    previous=json.loads(base64.b64decode(f["content"]))
    if previous.get("schemaVersion")!=1 or previous.get("policyVersion")!=1:raise RuntimeError("Invalid Popular 4K baseline")
    past=previous.get("records",{})
    targets={kind:chart(kind,face["overrides"]) for kind in ("movie","tv")}
    rows=[r for group in targets.values() for r in group]
    def work(row):
        try:return scan(row,past)
        except Exception as e:
            prev=past.get(row["key"],{})
            if valid_record(prev.get("artwork")):return {**row,"artwork":prev["artwork"],"status":"retained"}
            return {**row,"status":"retry","artwork":None,"error":type(e).__name__}
    with ThreadPoolExecutor(max_workers=6) as pool:
        result=list(pool.map(work,rows))
    records={r["key"]:r for r in result}
    # Retain verified past selections, bounded to avoid large Rex payloads.
    for k,r in past.items():
        if k not in records and valid_record(r.get("artwork")) and len(records)<300:records[k]=r
    for r in result:
        print(r["key"],r["title"],r["status"],json.dumps(r.get("reasons",{})),flush=True)
    doc={"schemaVersion":1,"policyVersion":1,"generatedAt":datetime.now(timezone.utc).isoformat(),"chartSource":"trakt-popular-five-release-years","releaseYears":f"{datetime.now(timezone.utc).year-4}-{datetime.now(timezone.utc).year}","providerConfig":config,"charts":{k:[r["key"] for r in v] for k,v in targets.items()},"records":records}
    manifest=(json.dumps(doc,ensure_ascii=False,separators=(",",":"))+"\n").encode("utf-8")
    publish_manifest(endpoint,headers,f["sha"],manifest)
    print("POPULAR_4K_PUBLISHED",json.dumps({k:{"checked":len(v),"approved":sum(valid_record(records[r["key"]].get("artwork")) for r in v)} for k,v in targets.items()}),flush=True)
    Path("popular_textless_4k.json").write_bytes(manifest)

if __name__=="__main__":
    import sys
    if "--self-test" in sys.argv:self_test()
    else:main()
