import os, re, requests, time, json, hashlib, threading, tempfile, math, html
import cv2, numpy as np
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

TMDB = "https://api.themoviedb.org/3"
TRAKT = "https://api.trakt.tv"
CDN = "https://image.tmdb.org/t/p/original"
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
local = threading.local()
REJECTED_POSTERS = {"/q8oPUh5C2VobBBTqvtiOz0GNJrX.jpg"}
text_counts = {"clear":0,"text":0,"unknown":0}
count_lock = threading.Lock()
assessments = {}
def credential(name):
    value = os.environ.get(name, "").strip()
    if not value or any(c.isspace() or ord(c) < 32 or ord(c) >= 127 for c in value):
        raise RuntimeError(f"Invalid {name}: expected one nonempty ASCII token without internal whitespace")
    return value

HEADERS = {"Authorization": "Bearer " + credential("TMDB_TOKEN"), "Accept": "application/json"}
def get(url, headers=None, params=None):
    for attempt in range(4):
        r = requests.get(url, headers=headers, params=params, timeout=25)
        if r.status_code == 404:
            return None
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(min(15, 2 ** attempt))
            continue
        r.raise_for_status()
        return r.json()
    raise RuntimeError("API temporarily unavailable")

registry = get("https://raw.githubusercontent.com/Junior2237/rex-poster-test/28bf1f52edd5b70e6a6947f9f39c624d269ada79/artwork_overrides.json")
if not registry or registry.get("schemaVersion") != 1:
    raise RuntimeError("Artwork registry unavailable")
rules = registry["overrides"]
REJECTED_POSTERS.update(p for p in registry.get("rejectedPosterPaths", []) if isinstance(p,str))
REJECTED_POSTERS.add("/iXFOL9hCoCHFGACjJSIrY8eLlSY.jpg")
from urllib.parse import urlparse, urljoin
from pathlib import Path
HOSTS={"tmdb":{"image.tmdb.org"},"tvmaze":{"static.tvmaze.com"},"fanart":{"assets.fanart.tv"},"tvdb":{"artworks.thetvdb.com","thetvdb.com","www.thetvdb.com"}}
ALL_HOSTS=set().union(*HOSTS.values())
def safe_url(url,provider=None):
    if not isinstance(url,str):return False
    p=urlparse(url)
    return p.scheme=="https" and p.hostname in (HOSTS[provider] if provider else ALL_HOSTS) and not p.username and not p.password and p.port in (None,443) and not p.query and not p.fragment
def image_response(path,size):
    url="https://image.tmdb.org/t/p/"+size+path if valid_path(path,"(jpg|jpeg|png|webp)") else path
    for _ in range(4):
        if not safe_url(url):raise ValueError("Unapproved image host")
        r=requests.get(url,timeout=30,stream=True,allow_redirects=False)
        if r.is_redirect:
            url=urljoin(url,r.headers["Location"]);r.close();continue
        r.raise_for_status()
        if not r.headers.get("Content-Type","").lower().startswith("image/"):
            r.close();raise ValueError("Not an image")
        data=bytearray()
        for chunk in r.iter_content(65536):
            data.extend(chunk)
            if len(data)>24*1024*1024:
                r.close();raise ValueError("Oversized download")
        r.close()
        class ImageResponse:
            content=bytes(data)
            def raise_for_status(self):pass
        return ImageResponse()
    raise ValueError("Too many redirects")
def valid_path(path, ext):
    return isinstance(path, str) and re.fullmatch(r"/[A-Za-z0-9_-]+[.]" + ext, path, re.I)

@lru_cache(maxsize=2048)
def detect(path):
    try:
        response = image_response(path, "w780")
        response.raise_for_status()
        image = cv2.imdecode(np.frombuffer(response.content,dtype=np.uint8),cv2.IMREAD_COLOR)
        if image is None:
            return None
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

@lru_cache(maxsize=4096)
def text_check(path):
    if path in REJECTED_POSTERS:
        return "text"
    try:
        response = image_response(path, "w780")
        response.raise_for_status()
        image = cv2.imdecode(np.frombuffer(response.content,dtype=np.uint8),cv2.IMREAD_COLOR)
        status = text_check_image(image) if image is not None else "unknown"
    except (requests.RequestException,cv2.error,ValueError,TypeError,AttributeError):
        status = "unknown"
    with count_lock:
        text_counts[status]+=1
    return status

# Actual model inference checks; abort publication if initialization or
# basic text detection is broken. No fake clean results on model failure.
synthetic = np.full((720,480,3),35,dtype=np.uint8)
cv2.putText(synthetic,"MEET THE",(30,560),cv2.FONT_HERSHEY_SIMPLEX,1.65,(255,255,255),4,cv2.LINE_AA)
cv2.putText(synthetic,"PARENTS",(30,630),cv2.FONT_HERSHEY_SIMPLEX,1.65,(255,255,255),4,cv2.LINE_AA)
if text_check_image(synthetic) != "text":
    raise RuntimeError("Scene-text detector failed positive self-test")
if text_check_image(np.full((720,480,3),35,dtype=np.uint8)) != "clear":
    raise RuntimeError("Scene-text detector failed negative self-test")
# Real rejected example: report the raw model result separately from
# the permanent denylist; never accept the known-bad image regardless.
try:
    sample = requests.get("https://image.tmdb.org/t/p/w780/q8oPUh5C2VobBBTqvtiOz0GNJrX.jpg",timeout=20)
    sample.raise_for_status()
    image = cv2.imdecode(np.frombuffer(sample.content,dtype=np.uint8),cv2.IMREAD_COLOR)
    print("Known rejected Meet the Parents image, detector:",text_check_image(image) if image is not None else "unknown")
except (requests.RequestException,cv2.error,ValueError,TypeError,AttributeError):
    print("Known rejected Meet the Parents image unavailable; denylist still active")
print("Scene-text detector positive and negative self-tests passed")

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

@lru_cache(maxsize=512)
def rendered_detail(path):
    try:
        r=image_response(path, "w780")
        r.raise_for_status()
        gray=cv2.imdecode(np.frombuffer(r.content,dtype=np.uint8),cv2.IMREAD_GRAYSCALE)
        return display_detail(gray)
    except (requests.RequestException,cv2.error,ValueError,TypeError):
        return None


def normalized(img):
    if img is None:return None
    # Match upper/central artwork; title typography is often in the lower area.
    return cv2.resize(img[:max(1,int(img.shape[0]*.76)),:],(240,270),interpolation=cv2.INTER_AREA)

def legacy_similarity(a,b):
    a,b=normalized(a),normalized(b)
    if a is None or b is None:return None
    # Blurred spatial color similarity plus geometrically consistent local
    # feature matches. Neither detector selects or counts faces.
    x=cv2.resize(cv2.GaussianBlur(a,(15,15),4),(12,14)).astype(np.float32)/255
    y=cv2.resize(cv2.GaussianBlur(b,(15,15),4),(12,14)).astype(np.float32)/255
    spatial=max(0,1-float(np.mean(np.abs(x-y)))*2.5)
    orb=cv2.ORB_create(nfeatures=750)
    ka,da=orb.detectAndCompute(cv2.cvtColor(a,cv2.COLOR_BGR2GRAY),None)
    kb,db=orb.detectAndCompute(cv2.cvtColor(b,cv2.COLOR_BGR2GRAY),None)
    feature=0
    if da is not None and db is not None and len(da)>=8 and len(db)>=8:
        matches=cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(da,db,k=2)
        good=[m[0] for m in matches if len(m)==2 and m[0].distance<.75*m[1].distance]
        if len(good)>=8:
            pts1=np.float32([ka[m.queryIdx].pt for m in good])
            pts2=np.float32([kb[m.trainIdx].pt for m in good])
            _,mask=cv2.estimateAffinePartial2D(pts1,pts2,method=cv2.RANSAC,ransacReprojThreshold=4)
            if mask is not None:
                n=int(mask.sum())
                feature=min(1,n/45)*min(1,n/max(1,len(good))*1.5)
    # Spatial similarity alone is weak evidence, capped at 0.45.
    return round(.45*spatial+.55*feature,4)

def keyart_similarity(a,b):
    if a is None or b is None:return None
    legacy=legacy_similarity(a,b)
    # SIFT matches allow the title region to differ and accommodate
    # recrops and modest framing changes. Require spatially distributed
    # geometric matches, not color resemblance alone.
    a=cv2.resize(a,(342,513),interpolation=cv2.INTER_AREA)
    b=cv2.resize(b,(342,513),interpolation=cv2.INTER_AREA)
    sift=cv2.SIFT_create(nfeatures=1000)
    ka,da=sift.detectAndCompute(cv2.cvtColor(a,cv2.COLOR_BGR2GRAY),None)
    kb,db=sift.detectAndCompute(cv2.cvtColor(b,cv2.COLOR_BGR2GRAY),None)
    enhanced=0
    if da is not None and db is not None and len(da)>=12 and len(db)>=12:
        pairs=cv2.BFMatcher(cv2.NORM_L2).knnMatch(da,db,k=2)
        good=[m[0] for m in pairs if len(m)==2 and m[0].distance<.72*m[1].distance]
        if len(good)>=12:
            x=np.float32([ka[m.queryIdx].pt for m in good])
            y=np.float32([kb[m.trainIdx].pt for m in good])
            affine,mask=cv2.estimateAffinePartial2D(x,y,method=cv2.RANSAC,ransacReprojThreshold=4)
            if affine is not None and mask is not None:
                keep=mask.ravel().astype(bool)
                n=int(keep.sum())
                if n>=12:
                    hull=cv2.convexHull(x[keep])
                    coverage=cv2.contourArea(hull)/(342*513)
                    if coverage>=.06:
                        scale=float(np.hypot(affine[0,0],affine[1,0]))
                        if .65<=scale<=1.55:
                            warp=cv2.warpAffine(a,affine,(342,513))
                            valid=cv2.warpAffine(np.ones(a.shape[:2],np.uint8),affine,(342,513))>0
                            diff=np.mean(np.abs(cv2.GaussianBlur(warp,(11,11),3).astype(np.float32)-cv2.GaussianBlur(b,(11,11),3).astype(np.float32)),axis=2)/255
                            # Robust trimmed error ignores the region occupied by removed titles.
                            values=np.sort(diff[valid])
                            appearance=max(0,1-2.2*float(values[:max(1,int(len(values)*.75))].mean())) if len(values)>100 else 0
                            evidence=min(1,n/45)*min(1,n/len(good)*1.5)*min(1,coverage/.18)
                            enhanced=.65*evidence+.35*appearance
    return round(max(legacy,enhanced),4)



TARGETS=["tv:250923"]
REF="28bf1f52edd5b70e6a6947f9f39c624d269ada79"
PUBLIC="https://raw.githubusercontent.com/Junior2237/rex-poster-test/"+REF+"/"
production=get(PUBLIC+"face_safe_posters.json")
catalog=production["overrides"]
FANART=os.environ.get("FANART_API_KEY","").strip()
TVDB=os.environ.get("TVDB_API_KEY","").strip()
PIN=os.environ.get("TVDB_PIN","").strip()
config={"tmdb":"enabled","tvmaze":"enabled","fanart":"configured" if FANART else "missing FANART_API_KEY","tvdb":"configured" if TVDB else "missing TVDB_API_KEY"}
tvdb_token=None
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
    records=list(data.get("posters",[]))
    details=api(f"{TMDB}/{kind}/{ident}",HEADERS,{"language":"en-US"}) or {}
    seasons=[x["season_number"] for x in details.get("seasons",[]) if isinstance(x.get("season_number"),int) and x["season_number"]>0]
    count=0
    for season in seasons:
        try:
            gallery=api(f"{TMDB}/tv/{ident}/season/{season}/images",HEADERS) or {}
            posters=gallery.get("posters",[])
            records.extend(posters)
            count+=len(posters)
        except Exception as exc:
            print("Season artwork unavailable "+str(season)+" "+type(exc).__name__,flush=True)
    print("Season posters discovered: "+str(count),flush=True)
    return [candidate("tmdb","https://image.tmdb.org/t/p/original"+p["file_path"],p.get("iso_639_1")) for p in records if valid_path(p.get("file_path"),"(jpg|jpeg|png|webp)") and (p.get("width") or 0)>=600 and (p.get("height") or 0)>=900],"series and season galleries"
def maze_gallery(kind,ids):
    if kind!="tv":return [],"not applicable"
    imdb=ids.get("imdb_id");tvdb=ids.get("tvdb_id")
    if not imdb and not tvdb:return [],"no exact external identifier"
    show=api("https://api.tvmaze.com/lookup/shows",params={"imdb":imdb} if imdb else {"thetvdb":tvdb})
    if not show:return [],"no exact match"
    ext=show.get("externals") or {}
    if not ((imdb and ext.get("imdb")==imdb) or (tvdb and ext.get("thetvdb")==tvdb)):return [],"identity mismatch"
    data=api("https://api.tvmaze.com/shows/"+str(show["id"])+"/images") or []
    return [candidate("tvmaze",(p.get("resolutions",{}).get("original") or {}).get("url")) for p in data if p.get("type")=="poster"],"ok"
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
    return [candidate("tvdb",p.get("image"),p.get("language")) for p in (data.get("data") or {}).get("artworks",[]) if p.get("type")== (2 if kind=="tv" else 14)],"ok"
def load_image(url):
    r=image_response(url,"original")
    return cv2.imdecode(np.frombuffer(r.content,dtype=np.uint8),cv2.IMREAD_COLOR)
def dhash(im):
    gray=cv2.cvtColor(cv2.resize(im,(9,8),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2GRAY)
    return int("".join("1" if b else "0" for b in (gray[:,1:]>gray[:,:-1]).flatten()),2)
def thumb(im):
    h,w=im.shape[:2];scale=min(1,780/w)
    return cv2.resize(im,None,fx=scale,fy=scale,interpolation=cv2.INTER_AREA) if scale<1 else im
def audit(key):
    kind,ident=key.split(":");title=catalog[key]["title"]
    details=api(f"{TMDB}/{kind}/{ident}",HEADERS,{"language":"en-US"}) or {}
    ids=api(f"{TMDB}/{kind}/{ident}/external_ids",HEADERS) or {}
    if details.get("imdb_id") and not ids.get("imdb_id"):ids["imdb_id"]=details["imdb_id"]
    ref=details.get("poster_path")
    if not valid_path(ref,"(jpg|jpeg|png|webp)"):raise RuntimeError("No reference artwork")
    reference=load_image("https://image.tmdb.org/t/p/original"+ref)
    if reference is None:raise RuntimeError("No reference image")
    reference=thumb(reference)
    galleries={};status={}
    for name,fn in [("tmdb",lambda:tmdb_gallery(kind,ident)),("tvmaze",lambda:maze_gallery(kind,ids)),("fanart",lambda:fanart_gallery(kind,ident,ids)),("tvdb",lambda:tvdb_gallery(kind,ids))]:
        try:
            rows,state=fn();galleries[name]=[r for r in rows if r];status[name]={"status":state,"discovered":len(galleries[name])}
        except Exception as e:
            galleries[name]=[];status[name]={"status":"provider error: "+type(e).__name__,"discovered":0}
    existing={c["posterPath"] for c in catalog[key]["layouts"].values()}
    banned=set(registry.get("rejectedPosterPaths",[]))
    verified=[];exceptions=[];reasons={};seen=set()
    # Compare against the current image, not just the URL, to avoid a
    # nominal change to a different copy of the same poster.
    old_hashes=[]
    old_images=[]
    for old in existing:
        try:
            old_url="https://image.tmdb.org/t/p/original"+old if old.startswith("/") else old
            old_im=load_image(old_url)
            if old_im is not None:
                old_small=thumb(old_im)
                old_hashes.append(dhash(old_small))
                old_images.append(old_small)
        except Exception:pass
    for name,rows in galleries.items():
        for c in rows:
            url=c["url"];identity=url.rsplit("/",1)[-1]
            def reject(reason):reasons[reason]=reasons.get(reason,0)+1
            if url in seen:reject("duplicate_url");continue
            seen.add(url)
            if "/"+identity in banned or url in banned:reject("user_rejected");continue
            if "/"+identity in existing or url in existing:reject("current_lock");continue
            try:
                im=load_image(url)
                if im is None:reject("decode");continue
                height,width=im.shape[:2]
                if width<600 or height<900 or not .60<=width/height<=.75:reject("geometry");continue
                small=thumb(im)
                if any((dhash(small)^v).bit_count()<=3 for v in old_hashes):reject("same_artwork");continue
                if any((keyart_similarity(old,small) or 0)>=.90 for old in old_images):reject("near_identical_artwork");continue
                text_state=text_check_image(small)
                if text_state!="clear" and (key!="tv:291507" or text_state!="text"):reject("text");continue
                detection=detect(url)
                risks={l:max_risk(detection,l) for l in ZONES}
                safe={l:round(v,4) for l,v in risks.items() if v is not None and v<=.04}
                if not safe and key!="tv:291507":reject("face_or_crop");continue
                if key=="tv:291507" and any(v is None for v in risks.values()):reject("face_unknown");continue
                detail=display_detail(cv2.cvtColor(small,cv2.COLOR_BGR2GRAY))
                if not detail or detail["score"]<.8 or detail["edgeStrength"]<.012:reject("detail");continue
                similarity=keyart_similarity(reference,small)
                if similarity is None:reject("similarity_unknown");continue
                quality=min(1,math.sqrt(width*height/(2000*3000)))
                record={**c,"width":width,"height":height,"similarity":similarity,"score":round(100*(.35*similarity+.65*quality),3),"safeLayouts":safe,"textCheck":text_state,"textModel":"ppocrv3-en","faceCheck":"clear" if len(safe)==len(ZONES) else "overlap_detected","risks":risks,"detail":detail,"hash":dhash(small)}
                if text_state=="clear" and safe:
                    verified.append(record)
                if key=="tv:291507" and (text_state!="clear" or len(safe)!=len(ZONES)):
                    exceptions.append(record)
            except Exception:reject("image_error")
    # Do not publish external posters: Rex native fields may reject them.
    verified=[c for c in verified if c["provider"]=="tmdb"]
    verified.sort(key=lambda x:(x["score"],x["width"]*x["height"],x["url"]),reverse=True)
    distinct=[]
    for c in verified:
        if any((c["hash"]^d["hash"]).bit_count()<=3 and abs(c["similarity"]-d["similarity"])<=.03 for d in distinct):continue
        distinct.append(c)
    layouts=list(catalog[key]["layouts"])
    # Use the same artwork across both layouts if it qualifies for both.
    common=[c for c in distinct if all(l in c["safeLayouts"] for l in layouts)]
    choices={}
    for l in layouts:
        candidates=[c for c in distinct if l in c["safeLayouts"]]
        if common:choices[l]=common[0]
        elif candidates:choices[l]=candidates[0]
        elif key=="tv:291507" and exceptions:
            # Explicitly rejected current artwork. Prefer textless first,
            # then language-neutral artwork, then lower overlap and quality.
            ranked=sorted(exceptions,key=lambda c:(c["textCheck"]=="clear",c.get("language") in (None,"","00"),-float(c["risks"][l]),c["score"]),reverse=True)
            choices[l]=ranked[0]
        else:choices[l]=None
    choices={l:({k:v for k,v in c.items() if k!="hash"} if c else None) for l,c in choices.items()}
    reserves={l:[{k:v for k,v in c.items() if k!="hash"} for c in distinct if l in c["safeLayouts"]][:5] for l in layouts}
    return {"key":key,"title":title,"providers":status,"rejections":reasons,"verified":len(verified),"distinct":len(distinct),"reserves":reserves,"choices":choices}
assert safe_url("https://static.tvmaze.com/uploads/images/original_untouched/1/a.jpg","tvmaze")
assert not safe_url("https://static.tvmaze.com.evil.example/a.jpg","tvmaze")
assert not safe_url("https://user:pass@static.tvmaze.com/a.jpg","tvmaze")
assert not safe_url("https://static.tvmaze.com/a.jpg?api_key=secret","tvmaze")
print("Provider URL validation tests passed",flush=True)
keys=[os.environ["TARGET_KEY"]]
if keys[0] not in TARGETS:raise RuntimeError("Invalid target")
rows=[]
for key in keys:
    try:
        row=audit(key);rows.append(row)
        print("RESULT "+json.dumps({"key":key,"title":row["title"],"providers":row["providers"],"verified":row["verified"],"distinct":row["distinct"],"reserves":{l:len(v) for l,v in row["reserves"].items()},"rejections":row["rejections"]}),flush=True)
    except Exception as exc:
        rows.append({"key":key,"status":"failed","error":type(exc).__name__})
        print("TITLE_FAILED "+key+" "+type(exc).__name__,flush=True)
report={"schemaVersion":1,"mode":"staging_only","reference":REF,"generatedAt":datetime.now(timezone.utc).isoformat(),"providerConfig":config,"titles":rows}
Path("target-"+keys[0].replace(":","-")+".json").write_text(json.dumps(report,indent=2,ensure_ascii=False))
with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f:
    f.write("# Multi-provider artwork discovery (no production writes)\n\n")
    f.write("| Title | TMDB | TVmaze | Fanart.tv | TheTVDB | Verified distinct |\n|---|---:|---:|---:|---:|---:|\n")
    for r in rows:
        if "providers" in r:f.write("| "+r["title"].replace("|"," ")+" | "+" | ".join(str(r["providers"][p]["discovered"]) for p in ["tmdb","tvmaze","fanart","tvdb"])+" | "+str(r["distinct"])+" |\n")
    f.write("\nTVmaze attribution: https://www.tvmaze.com/ (CC BY-SA API data). Other providers are subject to their own access and image terms. No image redistribution or production publication performed.\n")
if any(r.get("status")=="failed" for r in rows):raise RuntimeError("Incomplete title audit; see report")
