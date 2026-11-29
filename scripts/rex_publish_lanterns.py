import os,json,re,copy,subprocess,requests
from pathlib import Path
from datetime import datetime,timezone
from urllib.parse import urlparse
REF="c9b63e2d047505288cd268775d8bb79943248bed"
TARGETS=["tv:95350"]
TEMPLATE_REF="577cd4b931191e2f9ca1e082c83a8362d84368dc"
API="https://api.github.com/repos/Junior2237/rex-poster-test"
RAW="https://raw.githubusercontent.com/Junior2237/rex-poster-test/"
token=os.environ["PUBLISH_TOKEN"].strip()
assert token
print("::add-mask::"+token)
session=requests.Session()
session.headers.update({"Authorization":"Bearer "+token,"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28"})
def gh(method,path,**kw):
    r=session.request(method,API+path,timeout=60,**kw)
    if not r.ok:raise RuntimeError(f"GitHub {method} {path}: HTTP {r.status_code}")
    return r.json()
def read(path,rev):
    r=requests.get(RAW+rev+"/"+path,timeout=45);r.raise_for_status();return r.text
hosts={"tmdb":{"image.tmdb.org"},"fanart":{"assets.fanart.tv"},"tvmaze":{"static.tvmaze.com"},"tvdb":{"artworks.thetvdb.com","thetvdb.com","www.thetvdb.com"}}
def valid_url(url,provider):
    if not isinstance(url,str):return False
    u=urlparse(url)
    return u.scheme=="https" and u.hostname in hosts.get(provider,set()) and not u.username and not u.password and u.port in (None,443) and not u.query and not u.fragment and bool(re.fullmatch(r"/[A-Za-z0-9_./%~-]+\.(?:jpe?g|png|webp)",u.path,re.I))
def poster(c):
    return "/"+c["url"].rsplit("/",1)[-1] if c["provider"]=="tmdb" else c["url"]
reports={}
for f in Path("reports").rglob("target-*.json"):
    a=json.loads(f.read_text())
    if a["reference"]!=REF or len(a["titles"])!=1:raise RuntimeError("Invalid report")
    row=a["titles"][0]
    if row["key"] not in TARGETS or row["key"] in reports or "choices" not in row:raise RuntimeError("Invalid target")
    reports[row["key"]]=row
if set(reports)!=set(TARGETS):raise RuntimeError("Incomplete target coverage")
head=gh("GET","/git/ref/heads/main")["object"]["sha"]
frozen=json.loads(read("face_safe_posters.json",REF))
live=json.loads(read("face_safe_posters.json",head))
out=copy.deepcopy(live)
registry=json.loads(read("artwork_overrides.json",head))
banned=set(registry.get("rejectedPosterPaths",[]))
changes=[];retained=[]
for key in TARGETS:
    oldrow=frozen["overrides"][key]
    current=live["overrides"].get(key)
    if not current or any(current["layouts"].get(l,{}).get("posterPath")!=o["posterPath"] for l,o in oldrow["layouts"].items()):raise RuntimeError("Target changed since audit: "+key)
    row=reports[key]
    if set(row["choices"])!=set(oldrow["layouts"]):raise RuntimeError("Layout mismatch")
    if any(c is None for c in row["choices"].values()):
        retained.append({"key":key,"reason":"no eligible alternative in every layout"});continue
    for layout,c in row["choices"].items():
        old=current["layouts"][layout]
        if c is None:
            retained.append({"key":key,"layout":layout,"reason":"no eligible distinct alternative"});continue
        if not valid_url(c["url"],c["provider"]):raise RuntimeError("Invalid provider URL")
        path=poster(c)
        if path==old["posterPath"] or path in banned or c["url"] in banned or "/"+path.rsplit("/",1)[-1] in banned:raise RuntimeError("Rejected or unchanged artwork")
        risk=c["risks"].get(layout);detail=c["detail"]
        if not isinstance(risk,(int,float)) or not 0<=risk<=1 or c["width"]<600 or c["height"]<900 or not .60<=c["width"]/c["height"]<=.75 or detail["score"]<.8 or detail["edgeStrength"]<.012 or c["textModel"]!="ppocrv3-en":raise RuntimeError("Unverified geometry or detector")
        exception=c["textCheck"]!="clear" or risk>.04
        if exception and (key!="tv:291507" or c["textCheck"] not in ("text","clear")):raise RuntimeError("Unauthorized exception")
        choice={"baseline":old.get("baseline"),"posterPath":path,"before":old.get("after"),"after":risk,"textCheck":c["textCheck"],"textModel":"ppocrv3-en","faceCheck":"clear" if risk<=.04 else "overlap_detected","selection":"alternate","width":c["width"],"height":c["height"],"displayDetail":detail,"provider":c["provider"],"userArtworkReplacement":{"runId":int(os.environ["GITHUB_RUN_ID"]),"previousPath":old["posterPath"],"similarity":c["similarity"]}}
        if exception:choice["userException"]="reject_previous_poster"
        if c["provider"]=="tmdb":
            out["overrides"][key]["layouts"][layout]=choice
        else:
            custom={"url":path,"provider":c["provider"],"width":c["width"],"height":c["height"],"textCheck":"clear","textModel":"ppocrv3-en","faceRisk":max(c["risks"][l] for l in current["layouts"]),"sourceRun":int(os.environ["GITHUB_RUN_ID"]),"mode":"custom-renderer-only","nativeFallback":"existing-layout"}
            if not 0<=custom["faceRisk"]<=.04:raise RuntimeError("Unsafe custom poster")
            prior=out["overrides"][key].get("customDisplayPoster")
            if prior and prior!=custom:raise RuntimeError("Custom poster differs across layouts")
            out["overrides"][key]["customDisplayPoster"]=custom
        changes.append({"key":key,"title":oldrow["title"],"layout":layout,"from":old["posterPath"],"to":path,"provider":c["provider"],"width":c["width"],"height":c["height"],"similarity":c["similarity"],"textCheck":c["textCheck"],"faceRisk":risk,"exception":exception})
affected=set(c["key"] for c in changes)
if not changes:
    Path("result.json").write_text(json.dumps({"published":False,"retained":retained},indent=2));print("No eligible replacements");raise SystemExit(0)
for key,row in live["overrides"].items():
    if key not in affected and row!=out["overrides"][key]:raise RuntimeError("Unrelated title changed")
# Reject old paths only when no layout still uses them, including other titles.
used={v["posterPath"] for r in out["overrides"].values() for v in r["layouts"].values()}
registry["rejectedPosterPaths"]=sorted(banned|{c["from"] for c in changes if c["from"] not in used})
out["generatedAt"]=datetime.now(timezone.utc).isoformat()
out["lanternsReplacement"]={"runId":int(os.environ["GITHUB_RUN_ID"]),"reference":REF,"changes":changes,"retained":retained}
payload={"face_safe_posters.json":json.dumps(out,indent=2,ensure_ascii=False)+"\n","artwork_overrides.json":json.dumps(registry,indent=2,ensure_ascii=False)+"\n"}
# Only approved poster URLs can be sent through the source. No external
# network references are embedded in HTML.
external=r'/^https:\/\/(?:assets\.fanart\.tv|static\.tvmaze\.com|artworks\.thetvdb\.com|(?:www\.)?thetvdb\.com)\/[A-Za-z0-9_./%~-]+\.(?:jpe?g|png|webp)$/i'
local=r'/^\/[A-Za-z0-9_-]+\.(jpg|jpeg|png|webp)$/i'
sources=["rex_daily_trakt_verified.js","rex_trakt_native_posters_test.js"]
for i,path in enumerate(sources):
    old=read(path,head)
    if old!=read(path,REF):raise RuntimeError("Source changed since Lanterns audit")
    # Four-provider source support is already deployed. Keep the code intact
    # apart from a targeted manifest cache refresh.
    new=old.replace("face_safe_posters.json?recovery=v3625","face_safe_posters.json?recovery=v3626").replace("face-manifest-recovery-v3625","face-manifest-recovery-v3626").replace("artwork_overrides.json?recovery=v3623","artwork_overrides.json?recovery=v3626").replace("registry-v3615","registry-v3626")
    new=new.replace('version: "3.7.10"','version: "3.7.11"') if i==0 else new.replace('version: "3.6.29"','version: "3.6.30"')
    new=new.replace('var custom=key==="tv:250923"&&rule.customDisplayPoster;', 'var custom=(key==="tv:250923"||key==="tv:95350")&&rule.customDisplayPoster;')
    new=new.replace('custom.provider==="tvdb"&&', '["tvdb","fanart","tvmaze"].indexOf(custom.provider)>=0&&')
    new=new.replace('&&custom.url.indexOf("https://artworks.thetvdb.com/")===0','&&/^https:/i.test(custom.url)')
    new=new.replace('String(tmdbId)==="250923"&&artwork.rexCustomPoster','["250923","95350"].indexOf(String(tmdbId))>=0&&artwork.rexCustomPoster')
    subprocess.run(["node","-e","new Function(require('node:fs').readFileSync(0,'utf8'));"],input=new,text=True,check=True)
    # Test actual source function on every changed layout, not merely syntax.
    a=new.index("function approvedPosterRef(");b=new.index("function errorText(",a)
    c=new.index("function applyFaceSafePoster(");d=new.index("async function buildItem(",c)
    tests=[{"key":v["key"],"layout":v["layout"],"path":v["to"]} for v in changes]
    fixtures={k:out["overrides"][k] for k in affected}
    test="var TMDB_BASE='https://image.tmdb.org/t/p/original';"+new[a:b]+new[c:d]+";const m="+json.dumps({"overrides":fixtures,"algorithm":out["algorithm"]})+";for(const t of "+json.dumps(tests)+"){const [kind,id]=t.key.split(':');const v=applyFaceSafePoster({cleanPoster:'old'},m,kind,id,t.layout==='trending');if((t.path.startsWith('https://')?v.rexCustomPoster!==t.path||!v.cleanPoster.startsWith('/'):v.cleanPoster!==t.path)||!hasEligibleTextlessPoster(v)||!tmdbUrl(v.cleanPoster).startsWith('https://'))throw Error('source test '+t.key)};if(approvedPosterRef('https://assets.fanart.tv.evil.example/a.jpg'))throw Error('host validation');"
    subprocess.run(["node","-e",test],check=True)
    payload[path]=new
renderers=["rex_top20_regular_logo_renderer.html","rex_top20_logo_renderer.html","rex_oversized_apple_style_unnumbered.html"]
# Patch current renderers, not an older template: preserve the Nobody Wants This custom path.
def hash_id(s):
    h=0
    for c in s:h=(31*h+ord(c))&0xffffffff
    chars="0123456789abcdefghijklmnopqrstuvwxyz";result=""
    while h:h,r=divmod(h,36);result=chars[r]+result
    return result or "0"
def once(text,old,new):
    if text.count(old)!=1:raise RuntimeError("Unexpected renderer marker "+old[:70])
    return text.replace(old,new,1)
target=out["overrides"]["tv:95350"]
custom=target.get("customDisplayPoster")
hashes=sorted({hash_id("/"+c["posterPath"].rsplit("/",1)[-1]) for c in target["layouts"].values()})
for path in renderers:
    old=read(path,head)
    if old!=read(path,REF):raise RuntimeError("Renderer changed since Lanterns audit")
    kind="regular" if "regular" in path else "oversized"
    if "unnumbered" in path:
        marker="if(id&&('|t4dap|')"
        new=once(old,marker,"if(kind==='tv'&&id==='95350')return 'rex-permanent-"+kind+"-v14:'+kind+':'+id;"+marker)
        if custom:
            start=new.index("if(k==='rex-permanent-oversized-v13:tv:250923')")
            end=new.index("var vals=",start)
            branch=new[start:end].replace("v13:tv:250923","v14:tv:95350").replace("/670f05177469e.jpg","/"+custom["url"].rsplit("/",1)[-1])
            new=new[:end]+branch+new[end:]
    else:
        marker='return r&&"|t4dap|"'
        new=once(old,marker,'return "tv"===t&&"95350"===r?"rex-permanent-'+kind+'-v14:"+t+":"+r:r&&"|t4dap|"')
        if custom:
            start=new.index('if(t==="rex-permanent-'+kind+'-v13:tv:250923")')
            end=new.index("var a=[",start)
            branch=new[start:end].replace("v13:tv:250923","v14:tv:95350").replace("/670f05177469e.jpg","/"+custom["url"].rsplit("/",1)[-1])
            new=new[:end]+branch+new[end:]
    new=once(new,'"tv:250923":','"tv:95350":'+json.dumps(hashes,separators=(",",":"))+',"tv:250923":') if not custom else new
    if not custom:new=new.replace("-v(?:9|10|11|12):","-v(?:9|10|11|12|14):")
    if len(new.encode())>32768 or re.search(r"https?://|<script\b[^>]*\bsrc\s*=|<link\b[^>]*\bhref\s*=|<iframe\b|@import\b",new,re.I):raise RuntimeError("Invalid Rex template "+path)
    for script in re.findall(r"<script[^>]*>(.*?)</script>",new,re.S):
        subprocess.run(["node","-e","new Function(require('node:fs').readFileSync(0,'utf8'));"],input=script,text=True,check=True)
    payload[path]=new
parent=gh("GET","/git/commits/"+head)
entries=[]
for path,content in payload.items():
    blob=gh("POST","/git/blobs",json={"content":content,"encoding":"utf-8"})
    entries.append({"path":path,"mode":"100644","type":"blob","sha":blob["sha"]})
tree=gh("POST","/git/trees",json={"base_tree":parent["tree"]["sha"],"tree":entries})
commit=gh("POST","/git/commits",json={"message":"Replace Lanterns from all four providers with native fallback and preserve other poster locks","tree":tree["sha"],"parents":[head]})
gh("PATCH","/git/refs/heads/main",json={"sha":commit["sha"],"force":False})
for path,content in payload.items():
    if read(path,commit["sha"])!=content:raise RuntimeError("Published file readback failed "+path)
result={"published":True,"commit":commit["sha"],"changed":len(changes),"titlesChanged":len(affected),"changes":changes,"retained":retained,"rendererSizes":{p:len(payload[p].encode()) for p in renderers}}
Path("result.json").write_text(json.dumps(result,indent=2))
print("TARGETED_RESULT "+json.dumps(result),flush=True)
