'use strict';
const vm=require('node:vm');
const {createHash}=require('node:crypto');
const FILE='apple_tv_weekly_roster.json';
const REPO='Junior2237/rex-poster-test';
const API='https://api.github.com/repos/'+REPO;
const TMDB='https://api.themoviedb.org/3';
const DAY=86400000, WEEK=7*DAY, MAX_SWAPS=12, CHART_PAGES=20;
const idOf=row=>row.mediaType+':'+row.tmdbId;
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
function monday(now){
  const d=new Date(now);
  d.setUTCHours(0,0,0,0);d.setUTCDate(d.getUTCDate()-(d.getUTCDay()+6)%7);
  return d.toISOString().slice(0,10);
}
function refreshRoster({prior,current,pool,trend,popular,weekOf}){
  if(prior&&prior.weekOf>=weekOf)return null;
  const keys=new Set(pool), currentSet=new Set(current);
  if(current.length!==500||currentSet.size!==500||current.some(k=>!keys.has(k)))throw Error('Expected 500 verified titles');
  const cutoff=Date.parse(weekOf),recent=prior?.recent??{};
  const log={};
  for(const [k,v] of Object.entries(recent)){
    if(v&&cutoff-Date.parse(v.week)<3*WEEK)log[k]=v;
  }
  const inCooldown=(k,kind)=>log[k]?.kind===kind;
  const score=k=>Math.min(trend.get(k)??Infinity,(popular.get(k)??Infinity)*1.35);
  const positions=new Map(current.map((k,i)=>[k,i]));
  const out=current.filter(k=>!inCooldown(k,'added'))
    .sort((a,b)=>(score(b)-score(a))||positions.get(b)-positions.get(a));
  const incoming=pool.filter(k=>!currentSet.has(k)&&!inCooldown(k,'removed')&&Number.isFinite(score(k)))
    .sort((a,b)=>score(a)-score(b)||a.localeCompare(b));
  const swaps=[];
  for(const candidate of incoming){
    if(swaps.length>=MAX_SWAPS||!out.length||!(score(candidate)+20<score(out[0])))break;
    const leaving=out.shift();swaps.push([candidate,leaving]);
    log[candidate]={kind:'added',week:weekOf};log[leaving]={kind:'removed',week:weekOf};
  }
  const exits=new Set(swaps.map(x=>x[1]));
  const priority=swaps.map(x=>x[0]).sort((a,b)=>
    Number(!trend.has(a))-Number(!trend.has(b))||score(a)-score(b)||a.localeCompare(b));
  return {schemaVersion:1,weekOf,roster:priority.concat(current.filter(k=>!exits.has(k))),
    priority,recent:log};
}
async function request(url,init={},allowed=[]){
  for(let n=0;n<4;n++){
    let r;
    try{r=await fetch(url,{...init,signal:AbortSignal.timeout(30000)});}
    catch(e){if(n===3)throw e;await sleep(1000*2**n);continue;}
    if(r.ok||allowed.includes(r.status))return r;
    if(n===3||!(r.status===408||r.status===429||r.status>=500))throw Error('Upstream HTTP '+r.status+' for '+new URL(url).pathname);
    await r.body?.cancel();await sleep(1000*2**n);
  }
}
async function json(url,init){return (await request(url,init)).json();}
function blobHash(bytes){
  return createHash('sha1').update('blob '+bytes.length+'\0').update(bytes).digest('hex');
}
async function verifyRosterBlob(sha,expected,headers){
  if(!/^[0-9a-f]{40}$/.test(sha??'')||blobHash(expected)!==sha)throw Error('Roster upload did not return the expected blob SHA');
  for(let attempt=0;attempt<4;attempt++){
    const res=await request(API+'/git/blobs/'+sha,{headers},[404]);
    if(res.status===404&&attempt<3){await res.body?.cancel();await sleep(500*2**attempt);continue;}
    if(!res.ok)throw Error('Published roster blob was not available for verification');
    const obj=await res.json();
    if(obj.sha!==sha||obj.encoding!=='base64'||typeof obj.content!=='string'||
      !Buffer.from(obj.content,'base64').equals(expected))throw Error('Published roster bytes do not match the upload');
    return;
  }
}
async function chart(kind,endpoint,headers){
  const out=[];const seen=new Set();
  for(let page=1;page<=CHART_PAGES;page++){
    const data=await json(TMDB+'/'+endpoint+'?language=en-US&page='+page,{headers});
    if(!Array.isArray(data.results)||!Number.isInteger(data.total_pages))throw Error('Invalid TMDB chart response');
    if(!data.results.length)throw Error('Unexpected empty chart page: '+endpoint);
    for(const row of data.results){
      if(!Number.isSafeInteger(row.id)||row.id<1)continue;
      const key=kind+':'+row.id;if(!seen.has(key)){out.push(key);seen.add(key);}
    }
    if(page>=data.total_pages)break;
  }
  if(out.length<40)throw Error('Incomplete TMDB chart: '+endpoint);
  return out;
}
function interleave(a,b){const m=new Map();for(let i=0;i<Math.max(a.length,b.length);i++){if(a[i])m.set(a[i],i+1);if(b[i])m.set(b[i],i+1);}return m;}
async function main(){
  const tmdb=process.env.TMDB_TOKEN?.trim(),publish=process.env.PUBLISH_TOKEN?.trim();
  if(!tmdb||!publish)throw Error('Workflow credentials not configured');
  const gh={Authorization:'Bearer '+publish,Accept:'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28'};
  const th={Authorization:'Bearer '+tmdb,Accept:'application/json'};
  const weekOf=monday(Date.now());
  async function currentManifest(refresh=''){
    const res=await request(API+'/contents/'+FILE+'?ref=main'+refresh,{headers:{...gh,'Cache-Control':'no-cache'}},[404]);
    if(res.status===404)return {sha:null,data:null};
    const obj=await res.json();if(!obj.sha||obj.encoding!=='base64'||!obj.content)throw Error('Cannot validate previous roster');
    const bytes=Buffer.from(obj.content,'base64');
    return {sha:obj.sha,bytes,data:JSON.parse(bytes.toString('utf8'))};
  }
  const old=await currentManifest();
  if(old.data?.weekOf===weekOf){
    await verifyRosterBlob(old.sha,old.bytes,gh);
    console.log('Weekly rotation already published and verified for '+weekOf);
    return;
  }
  const info=await json(API+'/git/trees/main',{headers:gh});
  if(!/^[0-9a-f]{40}$/.test(info.sha)||!Array.isArray(info.tree))throw Error('Missing source tree');
  async function official(path){
    const res=await request('https://raw.githubusercontent.com/'+REPO+'/'+info.sha+'/'+path);
    const bytes=Buffer.from(await res.arrayBuffer());
    const hash=blobHash(bytes);
    if(info.tree.find(x=>x.path===path)?.sha!==hash)throw Error('Source hash mismatch: '+path);
    return bytes.toString('utf8');
  }
  const [widget,catalog,...charts]=await Promise.all([
    official('rex_apple_tv_trending_titled.js'),official('apple_tv_ultra_landscapes.json'),
    chart('movie','trending/movie/week',th),chart('tv','trending/tv/week',th),
    chart('movie','movie/popular',th),chart('tv','tv/popular',th),
  ]);
  const context=vm.createContext({Widget:{tmdb:{get:async path=>{
    if(!/^(movie|tv)\/[1-9]\d*$/.test(path))throw Error('Invalid TMDB metadata route');
    return json(TMDB+'/'+path+'?language=en-US',{headers:th});
  }}}});
  vm.runInContext(widget,context,{timeout:5000});
  if(typeof context.appleWeeklyManifest!=='function')throw Error('Weekly widget not yet deployed');
  if(old.data&&(!context.appleWeeklyManifest(old.data)||typeof old.data.recent!=='object'||old.data.recent===null))throw Error('Invalid existing roster; not overwriting');
  const safe=context.appleMenuSafeCatalog(JSON.parse(catalog));
  const pool=Array.from(await context.appleTopShelfEligible(safe),idOf);
  const current=Array.from(await context.appleActiveTopShelfRows([],safe,old.data),idOf);
  const trend=interleave(charts[0],charts[1]),popular=interleave(charts[2],charts[3]);
  const out=refreshRoster({prior:old.data,current,pool,trend,popular,weekOf});
  if(!out)return;
  if(!context.appleWeeklyManifest(out))throw Error('Refusing to publish invalid roster');
  const checked=Array.from(await context.appleActiveTopShelfRows([],safe,out),idOf);
  if(checked.join(',')!==out.roster.join(','))throw Error('Published roster does not match the widget');
  const bytes=Buffer.from(JSON.stringify(out,null,2)+'\n','utf8');
  const expectedSha=blobHash(bytes);
  let publishedSha;
  // The current file SHA prevents overwriting a competing publication.
  try{
    const put=await request(API+'/contents/'+FILE,{method:'PUT',headers:{...gh,'Content-Type':'application/json'},body:JSON.stringify({
      message:'Refresh weekly Rex Top Shelf rotation '+weekOf,content:bytes.toString('base64'),branch:'main',...(old.sha?{sha:old.sha}:{})
    })},[409,422]);
    if(!put.ok)throw Error('Roster publication conflict: HTTP '+put.status);
    const receipt=await put.json();
    publishedSha=receipt.content?.sha;
  }catch(error){
    // A lost response or conflict is only recoverable if main has the exact intended file.
    for(let attempt=0;attempt<4;attempt++){
      const check=await currentManifest('&verify='+Date.now()+'-'+attempt);
      if(check.sha===expectedSha&&check.bytes?.equals(bytes)){publishedSha=check.sha;break;}
      if(check.sha!==old.sha||attempt===3)throw error;
      await sleep(500*2**attempt);
    }
  }
  // Read the immutable object named by the write, not a possibly stale branch response.
  await verifyRosterBlob(publishedSha,bytes,gh);
  console.log('WEEKLY_ROSTER_PUBLISHED',weekOf,'prioritized',JSON.stringify(out.priority),'titles',out.roster.length);
}
module.exports={monday,refreshRoster,interleave};
if(require.main===module)main().catch(e=>{console.error(e.message);process.exitCode=1;});
