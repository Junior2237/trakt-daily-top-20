import os,json,re,copy,subprocess,requests
from pathlib import Path
from datetime import datetime,timezone
from urllib.parse import urlparse
REF="577cd4b931191e2f9ca1e082c83a8362d84368dc"
TARGETS=["tv:291507"]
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
    if current is not None:
        if any(current["layouts"].get(l,{}).get("posterPath")!=o["posterPath"] for l,o in oldrow["layouts"].items()):raise RuntimeError("Target already changed since audit: "+key)
    else:
        # The scheduled refresh excluded The Body. Use the archived poster only
        # as a comparison baseline; never republish it as a fallback.
        if key!="tv:291507" or live.get("unresolved",{}).get(key,{}).get("mode")!="excluded":raise RuntimeError("Unexpected absent target: "+key)
        current=oldrow
        out["overrides"][key]={"title":oldrow["title"],"layouts":{}}
    row=reports[key]
    if set(row["choices"])!=set(oldrow["layouts"]):raise RuntimeError("Layout mismatch")
    if any(c is None for c in row["choices"].values()):
        Path("result.json").write_text(json.dumps({"published":False,"reason":"No eligible distinct alternative for every layout"},indent=2));print("No complete eligible replacement");raise SystemExit(0)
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
out.get("unresolved",{}).pop("tv:291507",None)
out["bodyReplacement"]={"runId":int(os.environ["GITHUB_RUN_ID"]),"reference":REF,"changes":changes,"retained":retained}
payload={"face_safe_posters.json":json.dumps(out,indent=2,ensure_ascii=False)+"\n","artwork_overrides.json":json.dumps(registry,indent=2,ensure_ascii=False)+"\n"}
# Only approved poster URLs can be sent through the source. No external
# network references are embedded in HTML.
external=r'/^https:\/\/(?:assets\.fanart\.tv|static\.tvmaze\.com|artworks\.thetvdb\.com|(?:www\.)?thetvdb\.com)\/[A-Za-z0-9_./%~-]+\.(?:jpe?g|png|webp)$/i'
local=r'/^\/[A-Za-z0-9_-]+\.(jpg|jpeg|png|webp)$/i'
sources=["rex_daily_trakt_verified.js","rex_trakt_native_posters_test.js"]
for i,path in enumerate(sources):
    old=read(path,head)
    if old!=read(path,REF):raise RuntimeError("Source changed since audit")
    a=old.index("function tmdbUrl(");b=old.index("\n}",a)+2
    new=old[:a]+"function approvedPosterRef(path){return typeof path==='string'&&("+local+".test(path)||"+external+".test(path));}\nfunction tmdbUrl(path){return "+external+".test(path||'')?path:(path?TMDB_BASE+path:'');}"+old[b:]
    a=new.index("function applyFaceSafePoster(");b=new.index("\n}",a)+2
    fn=new[a:b]
    start=fn.index("  if(!choice||");end=fn.index("  if(!(typeof choice.after",start)
    fn=fn[:start]+"""  if(!choice||!approvedPosterRef(choice.posterPath)||choice.textModel!=="ppocrv3-en"||choice.posterPath==="/iXFOL9hCoCHFGACjJSIrY8eLlSY.jpg")return artwork;
  if(key==="tv:291507"&&choice.userException==="reject_previous_poster"&&(choice.textCheck==="clear"||choice.textCheck==="text")&&(choice.faceCheck==="clear"||choice.faceCheck==="overlap_detected")&&typeof choice.after==="number"&&choice.after>=0&&choice.after<=1)return Object.assign({},artwork,{cleanPoster:choice.posterPath,verifiedPoster:choice.posterPath,faceSafePoster:choice.posterPath,userArtworkException:true});
  if(choice.textCheck!=="clear")return artwork;
"""+fn[end:]
    new=new[:a]+fn+new[b:]
    a=new.index("function hasEligibleTextlessPoster(");b=new.index("\n}",a)+2
    new=new[:a]+"""function hasEligibleTextlessPoster(artwork){
  return !!(artwork&&!artwork.nativePosterOnly&&artwork.verifiedPoster===artwork.cleanPoster&&artwork.verifiedPoster!=="/iXFOL9hCoCHFGACjJSIrY8eLlSY.jpg"&&approvedPosterRef(artwork.cleanPoster));
}"""+new[b:]
    new=new.replace('version: "3.7.2"','version: "3.7.3"') if i==0 else new.replace('version: "3.6.21"','version: "3.6.22"')
    new=new.replace('with locked artwork.','with locked artwork. Artwork: TMDB, Fanart.tv, TheTVDB, TVmaze (tvmaze.com).',1)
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
packed="|".join(("m" if k.startswith("movie:") else "t")+base36(int(k.split(":")[1])) for k in sorted(affected))
def hash_id(s):
    h=0
    for c in s:h=(31*h+ord(c))&0xffffffff
    return base36(h)
hashes={}
for key in affected:
    hashes[key]=sorted({hash_id("/"+c["posterPath"].rsplit("/",1)[-1]) for c in out["overrides"][key]["layouts"].values()})
for path in renderers:
    old=read(path,head)
    if old!=read(path,REF):raise RuntimeError("Renderer changed since audit")
    a=old.index("function _pkey(");b=old.index("function _pread(",a);fn=old[a:b]
    marker="if(kind==='movie'&&id==='687163'"
    if marker not in fn:raise RuntimeError("Unexpected renderer key")
    prefix="if(id&&('|"+packed+"|').indexOf('|'+(kind==='movie'?'m':kind==='tv'?'t':'x')+Number(id).toString(36)+'|')>=0)return 'rex-permanent-"+("regular" if "regular" in path else "oversized")+"-v9:'+kind+':'+id;"
    newfn=fn.replace(marker,prefix+marker,1)
    test="const oldKey=("+fn.replace("function _pkey","function")+"),newKey=("+newfn.replace("function _pkey","function")+");for(const k of "+json.dumps(list(out["overrides"]))+"){const [mediaType,id]=k.split(':');if((oldKey({mediaType,id})!==newKey({mediaType,id}))!=="+json.dumps(sorted(affected))+".includes(k))throw Error('lock migration '+k)}"
    subprocess.run(["node","-e",test],check=True)
    new=old[:a]+newfn+old[b:]
    marker="function _pwrite(k,p){if(!k)return;"
    if marker not in new:raise RuntimeError("Missing cache guard")
    guard="if(k.indexOf('-v9:')>=0){var h=0;for(var j=0;j<p.identity.length;j++)h=(31*h+p.identity.charCodeAt(j))>>>0;if(("+json.dumps(hashes,separators=(",",":"))+"[k.split('-v9:')[1]]||[]).indexOf(h.toString(36))<0)return;}"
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
commit=gh("POST","/git/commits",json={"message":"Unlock and replace The Body only using verified multi-provider artwork","tree":tree["sha"],"parents":[head]})
gh("PATCH","/git/refs/heads/main",json={"sha":commit["sha"],"force":False})
for path,content in payload.items():
    if read(path,commit["sha"])!=content:raise RuntimeError("Published file readback failed "+path)
result={"published":True,"commit":commit["sha"],"changed":len(changes),"titlesChanged":len(affected),"changes":changes,"retained":retained,"rendererSizes":{p:len(payload[p].encode()) for p in renderers}}
Path("result.json").write_text(json.dumps(result,indent=2))
print("TARGETED_RESULT "+json.dumps(result),flush=True)
