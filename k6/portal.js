function portalDiagnostics(origin,poolName){
 if(window!==window.top||location.origin!==origin||window.__bmtRead)return;
 window.__bmtPool=poolName;
 const events=[];
 let lost=0,seq=0;
 const t=()=>Math.round(performance.now());
 const add=(type,fields={})=>{
   if(events.length<96)events.push({t:t(),type,...fields});
   else lost++;
 };
 // Keep categories and an opaque static filename fingerprint, never a URL or page text.
 function label(raw){
   try{
     const u=new URL(raw,location.href);
     const leaf=u.pathname.split('/').pop();
     if(/\.(?:m?js|css)$/i.test(leaf)){
       let h=2166136261;
       for(const c of leaf)h=Math.imul(h^c.charCodeAt(0),16777619);
       return 'asset-'+(h>>>0).toString(16);
     }
     const family=u.pathname.split('/').find(x=>/^(?:publishedDesktops|desktopPools|desktops|endpoints|session|config|translations|userInfo|settings|preferences|locale|profile|users|messages|metadata|token|regions|tenancies|identity|auth|launch|pools|applications|features|version|locales)$/i.test(x));
     return family?family.toLowerCase():u.origin===origin?'local':'external';
   }catch(_){return 'unknown';}
 }
 function classify(err,detail){
   const code=String(err?.name||'');
   const msg=String(detail||err?.message||err||'');
   const name=/^(TypeError|SyntaxError|AbortError|TimeoutError|ReferenceError|SecurityError|RangeError|NetworkError|InvalidStateError|ChunkLoadError|Error|QuotaExceededError|NotAllowedError)$/.test(code)?code:'other';
   const category=[['module',/chunk|module|import\(/i],['undefined',/undefined|null/i],['syntax',/json|unexpected token/i],
     ['network',/failed to fetch|network|load failed/i],['abort',/abort|cancel/i],['permission',/denied|not allowed|unauthori[sz]ed|forbidden/i],
     ['timeout',/timeout|timed out/i],['storage',/storage|quota/i],['session',/session|cookie|expired/i],['policy',/content security|cors/i]].find(v=>v[1].test(msg));
   return {name,reason:category?category[0]:'other'};
 }
 // Include caught application errors without retaining console arguments.
 const reportError=console.error;
 console.error=function(...args){
   const err=args.find(a=>a instanceof Error)||args.find(a=>typeof a==='string');
   add('console-error',classify(err));
   return Reflect.apply(reportError,this,args);
 };
 addEventListener('error',e=>{
   if(e.target!==window){
     const node=e.target;
     add('resource-error',{tag:['SCRIPT','LINK','IMG'].includes(node?.tagName)?node.tagName:'other',asset:label(node?.src||node?.href)});
   }else add('exception',{...classify(e.error,e.message),asset:label(e.filename),line:e.lineno,col:e.colno});
 },true);
 addEventListener('unhandledrejection',e=>add('rejection',classify(e.reason)));
 addEventListener('securitypolicyviolation',e=>add('policy',{asset:label(e.blockedURI)}));
 document.addEventListener('load',e=>{
   if(e.target?.tagName==='SCRIPT'&&e.target.src)add('script-ok',{asset:label(e.target.src)});
 },true);
 // B leaves cookie notices untouched.
 addEventListener('DOMContentLoaded',()=>add('dom'));
 addEventListener('load',()=>add('loaded'));
 let longest=0,total=0,blocks=0,lag=0;
 try{
   new PerformanceObserver(list=>{
     for(const r of list.getEntries()){
       blocks++;total+=r.duration;longest=Math.max(longest,r.duration);
     }
   }).observe({type:'longtask',buffered:true});
 }catch(_){add('longtask-unavailable');}
 let last=t();
 const timer=setInterval(()=>{
   const now=t();lag=Math.max(lag,now-last-200);last=now;
   if(now>130000)clearInterval(timer);
 },200);
 // Return the same Response or propagate the same thrown error to the page.
 const note=asset=>{
   if(['publisheddesktops','desktoppools','desktops','endpoints','launch','pools'].includes(asset))window.__bmtProgress=true;
 };
 const nativeFetch=window.fetch;
 window.fetch=async function(...args){
   const id=++seq;
   const input=args[0];
   const asset=label(input?.url||input);
   const method=String(args[1]?.method||input?.method||'GET').toUpperCase();
   note(asset);add('fetch',{id,asset,method:['GET','POST','PUT','DELETE','PATCH'].includes(method)?method:'other'});
   try{
     const result=await Reflect.apply(nativeFetch,this,args);
     add('response',{id,status:result.status,asset});
     return result;
   }catch(e){
     add('fetch-error',{id,asset,...classify(e),aborted:!!(args[1]?.signal||input?.signal)?.aborted});
     throw e;
   }
 };
 const open=XMLHttpRequest.prototype.open;
 XMLHttpRequest.prototype.open=function(...args){
   note(label(args[1]));
   return Reflect.apply(open,this,args);
 };
 const send=XMLHttpRequest.prototype.send;
 XMLHttpRequest.prototype.send=function(...args){
   const id=++seq;
   this.addEventListener('load',()=>{
     if(this.status>=400)add('xhr-http',{id,status:this.status,asset:label(this.responseURL)});
   },{once:true});
   for(const type of ['error','abort','timeout']){
     this.addEventListener(type,()=>add('xhr-'+type,{id,status:this.status}),{once:true});
   }
   return Reflect.apply(send,this,args);
 };
 Object.defineProperty(window,'__bmtRead',{value:()=>{
   const text=document.body?.innerText||'';
   const unsafe=!!document.querySelector('input[type=password],input[autocomplete=one-time-code],iframe,canvas')||
       /ocid1\.|@|bearer\s|password|verification code|비밀번호|인증번호|로그인하세요|sign in/i.test(text);
   const phase=[['denied',/unauthorized|not authorized|access denied|권한이 없/i],['expired',/expired|세션이 만료/i],
     ['empty',/no desktops|no available|no published|사용 가능한 .*없/i],['error',/error|unable|failed|오류|실패/i],
     ['opening',/opening|starting|준비 중/i],['loading',/loading|불러오는 중/i]].find(v=>v[1].test(text));
   const scripts=performance.getEntriesByType('resource').filter(r=>r.initiatorType==='script'||/\.m?js(\?|$)/i.test(r.name))
     .slice(0,24).map(r=>[label(r.name),r.responseStatus||0,Math.round(r.startTime),Math.round(r.duration),r.decodedBodySize]);
   return {originMs:Math.round(performance.timeOrigin),age:t(),state:document.readyState,visible:!document.hidden,
     phase:phase?phase[0]:text.trim()?'other':'blank',unsafe,blocks,total,longest,lag,lost,scripts,events:events.splice(0)};
 }});
}

// B only. A page listener must be released with page.close() before context.close().
function retryTime(value,now){
 const v=String(value||'').trim();
 if(!v)return 0;
 return /^\d+$/.test(v)?now+Number(v)*1000:Date.parse(v)||0;
}
function recoveryAction(s,attempts,now,blockedUntil){
 if(!s||attempts>=2||now<blockedUntil||s.auth||s.progress||!s.complete||!s.visible)return '';
 if(s.status===500&&s.document500)return 'reenter';
 return s.status===200&&s.portal&&s.blank&&s.age>=10000?'refresh':'';
}
// Only public service names, known route fragments and Oracle request IDs.
// Never persist a raw URL, query, redirect, cookie, response body or header set.
function serviceTrace(url,headers){
 const pair=/^https:\/\/([a-z0-9.-]+)\.oraclecloud\.com\/([^?#]*)/i.exec(url);
 if(!pair)return {};
 const service=pair[1].split('.').map(v=>/^(?:[a-z-]{1,28}|__REGION__|[a-z]+[0-9])$/.test(v)?v:'_').join('.');
 const route=pair[2].split('/').map(v=>/^(?:v[1-9]|oauth2?|oauth2callback|callback|redirect|login|token|sso|logout|authorize|saml2?|saml2assertion|acs|authentication|authenticate|federation|identity|idp|console|auth|signin|service|publishedDesktops|oidc|response|assertion|cloudgate|index.html|)$/.test(v)?v:'_').join('/');
 const id=headers[Object.keys(headers).find(k=>k.toLowerCase()==='opc-request-id')];
 return {service,route,requestId:/^[a-zA-Z0-9-]{10,80}(?:\/[a-zA-Z0-9-]{8,80}){0,3}$/.test(id||'')?id:null};
}
function portalGate(){
 const text=document.body?.innerText?.trim()||'';
 const nav=performance.getEntriesByType('navigation')[0];
 const authSignal=document.querySelector('input[type=password],input[autocomplete=one-time-code]')?'field':
   document.querySelector('iframe')?'frame':
   /sign in|log in|password|verification|session expired|인증 코드|로그인|비밀번호/i.test(text)?'message':'';
 let fault;
 if(nav?.responseStatus===500){
   const safe=/^(?:internalerror|internalservererror|serviceerror|notauthenticated|notauthorized|limitexceeded|toomanyrequests|throttled|serviceunavailable|invalid_grant|invalid_request|internal|server|service|error|code|failed|authentication|invalid|expired|session|state|sign|in|login|token|provider|access|authorization|authorized|request|denied|failure|backend|upstream|server_error|rate|limit|too|many|requests|throttling|retry|temporarily|unavailable|timeout|timed|out|unexpected|occurred|429|400|401|403|500|502|503|504|oracle|identity|domain|oauth2?|idcs|sso|saml2?|gateway|redirect|callback|not|allowed|forbidden|policy|cookie|exception|exceeded|bad|response|unable|process|perform|complete|system|capacity|busy|please|try|again|later|support|인증|오류|서버|요청)$/i;
   const words=(text.slice(0,3000).match(/[가-힣a-zA-Z0-9_]+/g)||[]).filter(w=>safe.test(w));
   fault={words:words.slice(0,44),length:text.length};
 }
 return {
   status:nav?.responseStatus,age:performance.now(),doc:performance.timeOrigin,fault,
   visible:!document.hidden,complete:document.readyState==='complete',
   auth:!!authSignal,authSignal,
   progress:!!(window.__bmtProgress||document.querySelector('canvas')||document.title.includes('Windows Desktop')||
     /opening desktop|starting desktop|준비 중/i.test(text)||!!(window.__bmtPool&&text.includes(window.__bmtPool))),
   blank:!text&&!!window.__bmtRead
 };
}
// Only the 30 s pilot separates callback recovery from first submissions.
// Keep the original submit clock, Retry-After and the two-attempt ceiling.
function callbackFloor(plan,offset,attempts,until){
 if(plan.item!==4||!plan.sync||plan.submitWindowMs!==30000||!plan.go||attempts)return until;
 return Math.max(until,plan.go+plan.submitWindowMs+Math.round(offset*0.65));
}
// Only delay the first navigation back to Oracle login. Chromium owns the
// redirect and its one-time parameters. Never copy, log or replay them.
const loginCallback=/^https:\/\/login\.[a-z0-9-]+\.oraclecloud\.com\/v2\/oauth2\/callback(?:[?#]|$)/i;
async function scheduleCallback(p,slot,submitted){
 let used=false;
 await p.route(loginCallback,async route=>{
   const req=route.request();
   if(!used&&submitted()&&req.method()==='GET'&&req.resourceType()==='Document'){
     used=true;
     const arrival=Date.now();
     await delay(run.go+slot);
     const released=Date.now();
     emit({stage:'callback',slot,arrival,waitMs:released-arrival,releaseMs:released-run.go});
   }
   await route.continue();
 });
}
async function monitorPortal(p,ctx,user,entry,diagnose=false,offset=0,callbackMs=0,signin=null){
 let attempts=0,blockedUntil=0,failedDoc='',lastDoc=null,stop=false,seenPortal=false;
 const errors=new Map();
 let submitted=false,reportedDoc=null,resumed=false;
 const send=(action,info={})=>emit({user,stage:'recovery',action,attempts,...info});
 if(callbackMs)await scheduleCallback(p,callbackMs,()=>submitted);
 await p.on('response',async r=>{
   const status=r.status();
   if(signin&&submitted)signin.response(r,status);
   if(callbackMs&&submitted&&loginCallback.test(r.url()))emit({stage:'callback-response',status});
   if(![429,500,503].includes(status)&&!(diagnose&&[409,502,504].includes(status)))return;
   const url=r.url();
   if(!/^https:\/\/[a-z0-9.-]+\.oraclecloud\.com\//i.test(url))return;
   const req=r.request(),type=req.resourceType();
   if(!['document','xhr','fetch'].includes(type.toLowerCase()))return;
   if(diagnose){
     // Categories only. Do not persist URLs, header values, payloads or tokens.
     const path=url.split(/[?#]/,1)[0];
     const service=/\/publishedDesktops(?:\/|$)/i.test(path)?'publishedDesktops':
       /\/sso\/v1\//i.test(path)?'sso':locationKind(url);
     const phase=submitted?'after':'before';
     const key=[phase,service,type,status].join('-');
     const at=Date.now();
     const value=errors.get(key)||{phase,service,type,status,first:at,count:0};
     value.count++;value.last=at;errors.set(key,value);
   }
   const headers=r.headers();
   if(diagnose&&status>=500)emit({stage:'service-error',status,type,method:req.method(),...serviceTrace(url,headers)});
   const until=retryTime(headers[Object.keys(headers).find(k=>k.toLowerCase()==='retry-after')],Date.now());
   if(until>blockedUntil){blockedUntil=until;send('retry-after',{status,until});}
   if(status===500&&type==='Document'&&!['iam','desktop'].includes(locationKind(url))){
     if(diagnose)blockedUntil=Math.max(blockedUntil,Date.now()+2000*(attempts+1));
     failedDoc='observed';
     send('document-500',{kind:locationKind(url)});
   }
 });
 return {count:()=>attempts+Number(resumed),retryAfter:()=>blockedUntil,submitted:()=>{submitted=true;signin?.arm();},
   flush:()=>{for(const v of errors.values())emit({stage:'http-issue',...v});},async poll(start){
   if(stop||attempts>=2)return;
   if(ctx.pages().length!==1){stop=true;return;}
   const url=p.url(),kind=locationKind(url);
   if(kind==='iam'){
     if(seenPortal||attempts){stop=true;send('reauth-required');}
     else if(signin&&submitted&&!resumed){
       await signin.poll(start,blockedUntil,info=>{
         resumed=true;
         send('attempt',{...info,attempts:1});
       });
     }
     return;
   }
   const portal=kind==='portal';
   if(portal)seenPortal=true;
   // After redirects Chromium can omit the navigation flag. Check the current
   // top-level navigation independently, never an iframe or a subresource.
   const trusted=(portal||kind==='other')&&/^https:\/\/[a-z0-9.-]+\.oraclecloud\.com\//i.test(url);
   const internal=!!failedDoc&&url.startsWith('chrome-error://chromewebdata/');
   if(!trusted&&!internal)return;
   const s=await p.evaluate(portalGate).catch(()=>null);
   if(!s||s.doc===lastDoc||url!==p.url())return;
   if(diagnose&&s.fault&&reportedDoc!==s.doc){
     reportedDoc=s.doc;emit({stage:'document-error',...s.fault});
   }
   if(s.auth||s.progress){
     stop=true;
     send(s.auth?'skip-auth':'skip-progress',s.auth&&diagnose?{signal:s.authSignal}:{});
     return;
   }
   const document500=s.status===500&&(trusted||internal);
   if(document500&&!failedDoc){send('document-500',{kind,source:'navigation'});failedDoc='observed';}
   const until=document500&&submitted?callbackFloor(run,offset,attempts,blockedUntil):blockedUntil;
   const action=recoveryAction({...s,portal,document500},attempts,Date.now(),until);
   if(!action||ctx.pages().length!==1||url!==p.url())return;
   lastDoc=s.doc;failedDoc='';attempts++;
   send('attempt',{method:action,reason:action==='refresh'?'blank-10s':'document-500',elapsed:Date.now()-start,age:Math.round(s.age)});
   const opts={waitUntil:'domcontentloaded',timeout:20000};
   try{
     const response=await (action==='refresh'?p.reload(opts):p.goto(entry,opts));
     send('result',{status:response?.status()||0,kind:locationKind(p.url()),elapsed:Date.now()-start});
   }catch(_){send('navigation-error');}
 }};
}

async function taskbarSample(win){
return await win.evaluate(()=>{
          const c=document.querySelector('canvas'); if(!c||c.width<800||c.height<550)return null;
          const a=window.__bmtStrip||(window.__bmtStrip=document.createElement('canvas'));
          if(a.width!==c.width)a.width=c.width;
          if(a.height!==50)a.height=50;
          const ctx=a.getContext('2d',{willReadFrequently:true});
          ctx.clearRect(0,0,c.width,50);
          ctx.drawImage(c,0,c.height-50,c.width,50,0,0,c.width,50);
          const d=ctx.getImageData(0,0,c.width,50).data;
          let light=0,blue=0;
          for(let i=0;i<d.length;i+=4){
            if(Math.min(d[i],d[i+1],d[i+2])>210)light++;
            if(d[i]<65&&d[i+1]>90&&d[i+2]>180&&d[i+2]>d[i+1]+35)blue++;
          }
          return {w:c.width,h:c.height,light:light*4/d.length,blue};
       }).catch(()=>null);
}
async function sample(p,pool){
 if(!p.url().startsWith(base))return null;
 return await p.evaluate(name=>{
   const show=e=>e.getBoundingClientRect().width>0&&e.getBoundingClientRect().height>0;
   const one=[...document.querySelectorAll('tr,[role=row]')].filter(row=>show(row)&&
      [...row.querySelectorAll('td,[role=cell],[role=gridcell]')].some(c=>c.innerText.trim()===name));
   if(one.length!==1||!/open in the Web Client/i.test(document.body.innerText))return null;
   const row=one[0], vals=[...row.querySelectorAll('td,[role=cell],[role=gridcell]')].map(x=>x.innerText.trim());
   if(vals.some(v=>/^(?:Available\s*-\s*)?Failed$/i.test(v)))return {status:'failed'};
   const status=vals.find(v=>/^Available(?:\s*-\s*(?:new desktop|opening))?$/i.test(v));
   let links=[...row.querySelectorAll('a,button,[role=link]')].filter(a=>show(a)&&a.innerText.trim()===name);
   if(!links.length)links=[...row.querySelectorAll('td *,[role=cell] *,[role=gridcell] *')].filter(a=>show(a)&&a.childElementCount===0&&a.innerText?.trim()===name);
   if(!status||links.length!==1)return null;
   const r=links[0].getBoundingClientRect();
   return {status:/new desktop/i.test(status)?'new':/opening/i.test(status)?'opening':'available',x:r.left+r.width/2,y:r.top+r.height/2,
     dialog:/Opening desktop/i.test(document.body.innerText)};
 },pool).catch(()=>null);
}

// Shared by the initial login (item 1) and the additional participant (item 5).
// This loopback mailbox carries only a timestamp and the coordinator's
// decision. Ignore any stale answer from a previous poll.
async function scaleState(after=0){
 const at=Date.now();
 emit({stage:'scale-poll',at,after});
 for(let i=0;i<4;i++){
   await pause(120);
   const r=http.get('http://127.0.0.1:6767/',{timeout:'1s',redirects:0,tags:{phase:'scale'}});
   if(r.status!==200||!r.body.startsWith(at+' '))continue;
   const state=r.body.slice(String(at).length+1);
   requireState(state!=='cancelled','operator-stop');
   requireState(state!=='invalid','identity');
   requireState(state!=='failed','vdi-failed');
   return state;
 }
 return 'wait';
}

// The native portal may open a client by itself while the VM is starting.
// Request creation once. A late gateway error never authorizes another creation.
function scalePortal(){
 let requested=false,opened=false,readySince=0,refreshAt=0,next=0,previous='';
 return async(p,ctx,deadline)=>{
   if(opened||Date.now()<next||p.isClosed()||!p.url().startsWith(base)||ctx.pages().length!==1)return requested;
   next=Date.now()+1200;
   const row=await sample(p,run.pool);
   if(row&&row.status!==previous){
     previous=row.status;
     emit({stage:'pool-state',status:previous});
   }
   if(row?.status==='failed')throw Error('vdi-failed');
   if(!requested&&(!row||row.dialog||row.status!=='new'))return false;
   const state=await scaleState();
   if(Date.now()>=deadline||p.isClosed()||ctx.pages().length!==1||!p.url().startsWith(base))return requested;
   if(!requested){
     if(state==='wait')return false;
     requireState(state==='vacant','identity');
     const fresh=await sample(p,run.pool);
     if(fresh?.status!=='new'||fresh.dialog||ctx.pages().length!==1)return false;
     requested=true;
     emit({stage:'open'});
     await p.mouse.click(fresh.x,fresh.y,{delay:70});
     return true;
   }
   if(state!=='available'){readySince=0;return true;}
   if(!readySince)readySince=Date.now();
   // Let the built-in Opening dialog and any automatic popup finish first.
   if(Date.now()-readySince<5000)return true;
   const fresh=await sample(p,run.pool);
   if(p.isClosed()||ctx.pages().length!==1||!p.url().startsWith(base))return true;
   if(fresh?.status==='available'&&!fresh.dialog){
     opened=true;
     emit({stage:'available-open',reason:'assigned'});
     await p.mouse.click(fresh.x,fresh.y,{delay:70});
   }else if(Date.now()-readySince>=15000&&Date.now()>=refreshAt&&Date.now()+20000<deadline){
     // Re-read only the normal list. Never navigate to an auto-launch URL.
     refreshAt=Date.now()+30000;
     emit({stage:'scale-list'});
     await p.goto(entryFor(true),{waitUntil:'domcontentloaded',timeout:20000}).catch(()=>{});
   }
   return true;
 };
}

async function waitForAssigned(p,win,ctx,start,deadline,windowAt,reason='nla'){
 const kind=page=>locationKind(page.url());
 const live=()=>ctx.pages().filter(q=>!q.isClosed());
 const wait=async ms=>pause(Math.max(0,Math.min(ms,deadline-Date.now())));
 let last='';
 const note=state=>{
   if(last===state)return;
   last=state;
   emit({stage:'scale-wait',state,windowAt,ms:Date.now()-start});
 };
 requireState(!p.isClosed()&&live().length<=2&&['desktop','portal'].includes(kind(win)),'scope');
 note('release');
 if(!win.isClosed()&&win.url()!==p.url()){
   requireState(live().length===2&&kind(p)==='portal','scope');
   await win.close();
 }
 // Older resident workers can report NONE as available while OCI is still
 // publishing the first disconnect. Allow the inventory to catch up.
 if(run.item===5&&!run.scaleDeadline)await wait(30000);
 let refresh=0;
 while(Date.now()<deadline){
   requireState(!p.isClosed(),'closed');
   const state=await scaleState(windowAt);
   if(Date.now()>=deadline)break;
   if(state!=='available'){
     note('release');await wait(1500);continue;
   }
   const pages=live();
   if(pages.length!==1){
     // The original portal can open a client automatically during navigation.
     if(pages.length===2&&pages.some(q=>kind(q)==='desktop'))return true;
     note('windows');await wait(1000);continue;
   }
   if(!['portal','desktop'].includes(kind(p))){
     // A redirect through IAM can outlast DOMContentLoaded. Never fill a form here.
     note('redirect');await wait(1000);continue;
   }
   const row=refresh?await sample(p,run.pool):null;
   if(row?.status==='failed')throw Error('vdi-failed');
   if(row?.status==='available'&&!row.dialog){
     if(Date.now()>=deadline||live().length!==1||kind(p)!=='portal')continue;
     await p.mouse.click(row.x,row.y,{delay:70});
     emit({stage:'available-open',reason,windowAt,ms:Date.now()-start});
     return true;
   }
   note(row?.status==='new'?'stale-list':'portal');
   if(Date.now()>=refresh&&Date.now()<deadline&&live().length===1){
     refresh=Date.now()+20000;
     emit({stage:'scale-list',reason});
     await p.goto(entryFor(true),{waitUntil:'domcontentloaded',
       timeout:Math.max(1,Math.min(15000,deadline-Date.now()))}).catch(()=>{});
   }
   await wait(750);
 }
 return false;
}
