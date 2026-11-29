import os,json,re,copy,subprocess,requests
from pathlib import Path
from datetime import datetime,timezone
from urllib.parse import urlparse
REF="28bf1f52edd5b70e6a6947f9f39c624d269ada79"
TARGETS=["tv:250923"]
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
        if c["provider"]!="tmdb" or not valid_url(c["url"],c["provider"]):raise RuntimeError("Non-native or invalid provider URL")
        path=poster(c)
        if path==old["posterPath"] or path in banned or c["url"] in banned or "/"+path.rsplit("/",1)[-1] in banned:raise RuntimeError("Rejected or unchanged artwork")
        risk=c["risks"].get(layout);detail=c["detail"]
        if not isinstance(risk,(int,float)) or not 0<=risk<=1 or c["width"]<600 or c["height"]<900 or not .60<=c["width"]/c["height"]<=.75 or detail["score"]<.8 or detail["edgeStrength"]<.012 or c["textModel"]!="ppocrv3-en":raise RuntimeError("Unverified geometry or detector")
        exception=c["textCheck"]!="clear" or risk>.04
        if exception and (key!="tv:291507" or c["textCheck"] not in ("text","clear")):raise RuntimeError("Unauthorized exception")
        choice={"baseline":old.get("baseline"),"posterPath":path,"before":old.get("after"),"after":risk,"textCheck":c["textCheck"],"textModel":"ppocrv3-en","faceCheck":"clear" if risk<=.04 else "overlap_detected","selection":"alternate","width":c["width"],"height":c["height"],"displayDetail":detail,"provider":c["provider"],"userArtworkReplacement":{"runId":int(os.environ["GITHUB_RUN_ID"]),"previousPath":old["posterPath"],"similarity":c["similarity"]}}
        if exception:choice["userException"]="reject_previous_poster"
        out["overrides"][key]["layouts"][layout]=choice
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
out["nobodySeasonReplacement"]={"runId":int(os.environ["GITHUB_RUN_ID"]),"reference":REF,"changes":changes,"retained":retained}
payload={"face_safe_posters.json":json.dumps(out,indent=2,ensure_ascii=False)+"\n","artwork_overrides.json":json.dumps(registry,indent=2,ensure_ascii=False)+"\n"}
# Only approved poster URLs can be sent through the source. No external
# network references are embedded in HTML.
external=r'/^https:\/\/(?:assets\.fanart\.tv|static\.tvmaze\.com|artworks\.thetvdb\.com|(?:www\.)?thetvdb\.com)\/[A-Za-z0-9_./%~-]+\.(?:jpe?g|png|webp)$/i'
local=r'/^\/[A-Za-z0-9_-]+\.(jpg|jpeg|png|webp)$/i'
sources=["rex_daily_trakt_verified.js","rex_trakt_native_posters_test.js"]
for i,path in enumerate(sources):
    old=read(path,head)
    if old!=read(path,REF):raise RuntimeError("Source changed since Nobody Wants This season audit")
    # Four-provider source support is already deployed. Keep the code intact
    # apart from a targeted manifest cache refresh.
    new=old.replace("face_safe_posters.json?recovery=v3623","face_safe_posters.json?recovery=v3624").replace("artwork_overrides.json?recovery=v3623","artwork_overrides.json?recovery=v3624").replace("face-manifest-recovery-v3623","face-manifest-recovery-v3624").replace("artwork-registry-recovery-v3623","artwork-registry-recovery-v3624")
    new=new.replace('version: "3.7.8"','version: "3.7.9"') if i==0 else new.replace('version: "3.6.27"','version: "3.6.28"')
    subprocess.run(["node","-e","new Function(require('node:fs').readFileSync(0,'utf8'));"],input=new,text=True,check=True)
    # Test actual source function on every changed layout, not merely syntax.
    a=new.index("function approvedPosterRef(");b=new.index("function errorText(",a)
    c=new.index("function applyFaceSafePoster(");d=new.index("async function buildItem(",c)
    tests=[{"key":v["key"],"layout":v["layout"],"path":v["to"]} for v in changes]
    fixtures={k:out["overrides"][k] for k in affected}
    test="var TMDB_BASE='https://image.tmdb.org/t/p/original';"+new[a:b]+new[c:d]+";const m="+json.dumps({"overrides":fixtures,"algorithm":out["algorithm"]})+";for(const t of "+json.dumps(tests)+"){const [kind,id]=t.key.split(':');const v=applyFaceSafePoster({cleanPoster:'old'},m,kind,id,t.layout==='trending');if(v.cleanPoster!==t.path||!hasEligibleTextlessPoster(v)||!tmdbUrl(v.cleanPoster).startsWith('https://'))throw Error('source test '+t.key)};if(approvedPosterRef('https://assets.fanart.tv.evil.example/a.jpg'))throw Error('host validation');"
    subprocess.run(["node","-e",test],check=True)
    payload[path]=new
renderers=["rex_top20_regular_logo_renderer.html","rex_top20_logo_renderer.html","rex_oversized_apple_style_unnumbered.html"]
# Retain prior keys for all non-targets. Use an expected filename guard for
# only the new cache generation; never hardcode remote URLs in a template.
def base36(n):
    s="";chars="0123456789abcdefghijklmnopqrstuvwxyz"
    while n:n,r=divmod(n,36);s=chars[r]+s
    return s or "0"
previous_keys={c["key"] for name in ("bodyReplacement","remainingEightReplacement","clayfaceReplacement") for c in frozen[name]["changes"]}
for key in previous_keys:
    if live["overrides"].get(key)!=frozen["overrides"].get(key):raise RuntimeError("Previously locked artwork changed: "+key)
previous_v10={c["key"] for c in frozen["fourTitleReplacement"]["changes"]}-{"tv:250923"}
previous_v11={"tv:250923"}
previous_v12={c["key"] for c in frozen["twoTvReplacement"]["changes"]}
cache_keys=affected|previous_keys|previous_v10|previous_v11|previous_v12
packed="|".join(("m" if k.startswith("movie:") else "t")+base36(int(k.split(":")[1])) for k in sorted(cache_keys))
def hash_id(s):
    h=0
    for c in s:h=(31*h+ord(c))&0xffffffff
    return base36(h)
hashes={}
for key in cache_keys:
    hashes[key]=sorted({hash_id("/"+c["posterPath"].rsplit("/",1)[-1]) for c in out["overrides"][key]["layouts"].values()})
for path in renderers:
    if read(path,head)!=read(path,REF):raise RuntimeError("Renderer changed since Nobody Wants This season audit")
    # Reconstruct from unminified templates, preserving every previous v9 key and guard.
    old=read(path,TEMPLATE_REF)
    a=old.index("function _pkey(");b=old.index("function _pread(",a);fn=old[a:b]
    marker="if(kind==='movie'&&id==='687163'"
    if marker not in fn:raise RuntimeError("Unexpected renderer key")
    prefix="if(id&&('|"+packed+"|').indexOf('|'+(kind==='movie'?'m':kind==='tv'?'t':'x')+Number(id).toString(36)+'|')>=0)return 'rex-permanent-"+("regular" if "regular" in path else "oversized")+"-v9:'+kind+':'+id;"
    def lock_prefix(keys,version):
        if not keys:return ""
        value="|".join(("m" if k.startswith("movie:") else "t")+base36(int(k.split(":")[1])) for k in sorted(keys))
        return prefix.replace(packed,value).replace("-v9:","-v"+str(version)+":")
    previous_prefix=lock_prefix(previous_v12,12)+lock_prefix(previous_v11,11)+lock_prefix(previous_v10,10)+lock_prefix(previous_keys,9)
    previous_fn=fn.replace(marker,previous_prefix+marker,1)
    newfn=fn.replace(marker,lock_prefix(affected,13)+previous_prefix+marker,1)
    test="const oldKey=("+previous_fn.replace("function _pkey","function")+"),newKey=("+newfn.replace("function _pkey","function")+");for(const k of "+json.dumps(list(out["overrides"]))+"){const [mediaType,id]=k.split(':');if((oldKey({mediaType,id})!==newKey({mediaType,id}))!=="+json.dumps(sorted(affected))+".includes(k))throw Error('lock migration '+k)}"
    subprocess.run(["node","-e",test],check=True)
    new=old[:a]+newfn+old[b:]
    marker="function _pwrite(k,p){if(!k)return;"
    if marker not in new:raise RuntimeError("Missing cache guard")
    guard="if(/-v(?:9|10|11|12|13):/.test(k)){var h=0;for(var j=0;j<p.identity.length;j++)h=(31*h+p.identity.charCodeAt(j))>>>0;if(("+json.dumps(hashes,separators=(",",":"))+"[k.split(/-v(?:9|10|11|12|13):/)[1]]||[]).indexOf(h.toString(36))<0)return;}"
    new=new.replace(marker,marker+guard,1)
    if len(new.encode())>32768:
        def minify(m):
            res=subprocess.run(["node","node_modules/terser/bin/terser","--compress","--mangle","--comments","false"],input=m.group(2),text=True,capture_output=True,check=True)
            return m.group(1)+res.stdout.strip()+"</script>"
        new=re.sub(r"(<script[^>]*>)(.*?)</script>",minify,new,flags=re.S)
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
commit=gh("POST","/git/commits",json={"message":"Replace Nobody Wants This using verified native-compatible season artwork","tree":tree["sha"],"parents":[head]})
gh("PATCH","/git/refs/heads/main",json={"sha":commit["sha"],"force":False})
for path,content in payload.items():
    if read(path,commit["sha"])!=content:raise RuntimeError("Published file readback failed "+path)
result={"published":True,"commit":commit["sha"],"changed":len(changes),"titlesChanged":len(affected),"changes":changes,"retained":retained,"rendererSizes":{p:len(payload[p].encode()) for p in renderers}}
Path("result.json").write_text(json.dumps(result,indent=2))
print("TARGETED_RESULT "+json.dumps(result),flush=True)
