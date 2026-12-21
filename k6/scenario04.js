const selectedTest={item:4,exec:test04Concurrent.name};

// A single blocking request per permit. Only slot and attempt numbers travel
// over the ephemeral worker's loopback. On loss of a reply, fail closed.
function startChannel(op,slot,attempt,timeout){
 const path=op+'/'+String(slot).padStart(2,'0')+'/'+attempt;
 const port=6768+slot%10;
 const r=http.get('http://127.0.0.1:'+port+'/'+path,{
   timeout,redirects:0,tags:{phase:'post-permit',name:'post-'+op}
 });
 return r.status===200?r.body:'';
}
function releasePostPermit(attempt){
 const slot=users.indexOf(participant());
 requireState(startChannel('d',slot,attempt,'2s')==='done','post-release');
}
function queueStart(slot,attempt,started,deadline){
 const remaining=deadline-Date.now();
 if(remaining<=0)return false;
 const value=startChannel('q',slot,attempt,remaining+'ms');
 if(!/^[1-9][0-9]?$/.test(value)||Number(value)>run.postLimit)return false;
 if(Date.now()>=deadline){releasePostPermit(attempt);return false;}
 emit({stage:'post-permit',attempt,waitMs:Date.now()-started,active:Number(value)});
 return true;
}
// A second start still requires the host's fresh desktop inventory decision.
async function waitPostPermit(attempt,deadline){
 const slot=users.indexOf(participant());
 requireState((run.postLimit===50||run.postLimit===35&&run.postGapMs===50)&&run.sync&&users.length===100&&slot>=0,'scope');
 const started=Date.now();
 if(attempt===1)emit({stage:'post-queue'});
 if(run.postGapMs>0&&attempt===1)return queueStart(slot,attempt,started,deadline);
 let nextReview=0;
 while(Date.now()<deadline){
   if(attempt===2&&Date.now()>=nextReview){
     emit({stage:'post-review'});
     nextReview=Date.now()+750;
   }
   const r=http.get('http://127.0.0.1:6767/',{timeout:'1s',redirects:0,tags:{phase:'post-permit'}});
   if(r.status===200&&/^[012x]{100}$/.test(r.body)){
     if(r.body[slot]==='x')return false;
     if(r.body[slot]===String(attempt)){
       if(run.postGapMs>0)return queueStart(slot,attempt,started,deadline);
       emit({stage:'post-permit',attempt,waitMs:Date.now()-started});
       return true;
     }
   }
   await pause(100+slot%37);
 }
 return false;
}

// A gateway timeout does not cancel provisioning. Only the coordinator can
// confirm that this user's original allocation has become available.
async function waitAllocated(p,ctx,start,deadline){
 const slot=users.indexOf(participant()),at=Date.now();
 requireState(run.item===4&&run.managed&&run.sync&&run.directPool&&!run.postLimit&&
   slot>=0&&participant().initial&&users.length<=100,'scope');
 emit({stage:'allocation-wait',at,status:502,gets:0,posts:1});
 await pause(5000);
 let observed=0;
 while(Date.now()<deadline){
   emit({stage:'allocation-poll'});
   await pause(1000+slot*10);
   if(Date.now()>=deadline||p.isClosed()||ctx.pages().length!==1||!p.url().startsWith(base+'client/'))break;
   const msg=heldCommand();
   if(msg?.op==='close')break;
   if(msg?.op!=='allocation'||typeof msg.slots!=='string'||msg.slots.length!==users.length||
      !Number.isInteger(msg.requested)||!Number.isInteger(msg.at)||msg.requested<at||
      msg.at<msg.requested||msg.at<=observed||msg.at>Date.now()||Date.now()-msg.at>15000)continue;
   observed=msg.at;
   const state=msg.slots[slot];
   if(state==='x')break;
   if(state==='p'){
     // A fresh observation of the same pending VDI keeps the wait alive.
     deadline=Math.max(deadline,Math.min(run.expires-120000,observed+60000));
     emit({stage:'allocation-pending',sampleAt:observed});
   }
   if(state!=='a')continue;
   if(!await p.evaluate(()=>window.__bmtRetry502?.()===true).catch(()=>false))break;
   emit({stage:'allocation-ready',sampleAt:observed});
   emit({stage:'recovery',action:'attempt',method:'start-assigned',reason:'post-502',elapsed:Date.now()-start});
   return Math.max(deadline,Math.min(run.expires-10000,Date.now()+110000));
 }
 emit({stage:'allocation-stopped'});
 return 0;
}

// Never resubmit while the IAM page is already recovering. Only an explicit
// rate-limit error on the original, unchanged sign-in form is actionable.
function throttledForm(doc){
 const text=document.body?.innerText||'';
 const pw=document.querySelector('input[type=password]');
 return performance.timeOrigin===doc&&document.readyState==='complete'&&!document.hidden&&
   !!pw&&pw.getClientRects().length>0&&!pw.disabled&&!pw.readOnly&&
   !document.querySelector('iframe,input[autocomplete=one-time-code],[aria-busy=true],form button[type=submit]:disabled')&&
   /too many requests|rate limit|request limit|요청이 너무 많|요청 한도|요청 제한|HTTP\s*429/i.test(text)&&
   !/invalid (?:user|password|credential)|wrong password|incorrect|locked|too many (?:failed )?attempts|verification code|captcha|잠금|잠겼|틀렸|인증 코드|올바르지 않/i.test(text);
}
async function signInRecovery(p,ctx,s,field,pw,u){
 requireState(run.item===4&&run.sync&&(run.postLimit===50||run.postLimit===35&&run.postGapMs===50)&&users.length===100&&
   !u.initial&&!!run.directPool&&locationKind(p.url())==='iam','scope');
 const original=p.url(),doc=await p.evaluate(()=>performance.timeOrigin);
 let armed=false,requests=0,limitedAt=0,closed=false;
 const login=req=>req.method()==='POST'&&locationKind(req.url())==='iam'&&
   /^https:\/\/[^/]+\/sso\/v1\/(?:sdk\/authenticate|user\/secure\/login)\/?(?:[?#]|$)/i.test(req.url());
 await p.on('request',req=>{
   if(!armed||closed)return;
   if(req.resourceType().toLowerCase()==='document'){closed=true;return;}
   if(login(req)&&++requests>1)closed=true;
 });
 return {
   arm(){armed=true;},
   response(r,status){
     if(!armed||closed||locationKind(r.url())!=='iam')return;
     if(status===401||status===403){closed=true;return;}
     if(!login(r.request()))return;
     if(status!==429||requests!==1||limitedAt){closed=true;return;}
     limitedAt=Date.now();
   },
   async poll(start,until,record){
     if(closed||!limitedAt)return;
     const now=Date.now();
     const due=Math.max(until,limitedAt+2000+users.indexOf(u)*10);
     if(now<due||now>=start+79000)return;
     const same=()=>!closed&&p.url()===original&&ctx.pages().length===1;
     if(!same()||!await p.evaluate(throttledForm,doc).catch(()=>false))return;
     if(!same()||await field.inputValue().catch(()=>null)!==u.name||
        await pw.inputValue().catch(()=>null)!==u.password||!same())return;
     closed=true;
     s.submit('sso-429');
     record({method:'resume-signin',reason:'sso-429',status:429,limitedAt,due,elapsed:Date.now()-start});
     await pw.press('Enter',{noWaitAfter:true,timeout:3000});
   }
 };
}

export async function test04Concurrent(){
 await runSession({
   mode:'login',monitor:true,diagnose:true,captureFailure:true,
   gate:run.sync?submissionGate():null,
   signInRecovery:(run.postLimit===50||run.postLimit===35&&run.postGapMs===50)?signInRecovery:null,
   async work({save}){
     // connect() already timestamped the Windows taskbar. Keep the session for reuse.
     await save('desktop');
   }
 });
}

// Per-process, per-container metrics. No account names or secrets in the barrier.
const arrivals=new Counter('bmt_arrivals');
const readyTimes=new Trend('bmt_ready_clock');
const verified=new Counter('bmt_verified');
const verifyTimes=new Trend('bmt_verify_clock');
function arrive(t,second=false){
 (second?verifyTimes:readyTimes).add(t);
 (second?verified:arrivals).add(1);
}
function sampleMetric(name){
 const r=http.get('http://127.0.0.1:6565/v1/metrics/'+name,
    {timeout:'1s',redirects:0,tags:{phase:'preparation'}});
 return r.status===200?r.json('data.attributes.sample'):null;
}
async function allReady(second=false){
 while(Date.now()<run.go){
   const n=sampleMetric(second?'bmt_verified':'bmt_arrivals')?.count;
   if(n===users.length){
     const times=sampleMetric(second?'bmt_verify_clock':'bmt_ready_clock');
     if(times&&times.min<0)throw Error('peer failed');
     if(times&&times.min>0&&times.max<=run.go)return times.max;
   }
   await pause(second?100:500);
 }
 throw Error('barrier timeout');
}

// A participant must not submit while another participant has a stale form.
function submissionGate(){
 let arrived=false,verifying=false;
 return {
   async wait(recheck){
     arrived=true;arrive(Date.now());
     const lastReady=await allReady();
     verifying=true;
     await recheck();
     arrive(Date.now(),true);verifying=false;
     const lastVerified=await allReady(true);
     // All VUs record the same lead-in before a single common submit time.
     run.go=lastVerified+(run.movie?4500:650);
     run.end=run.go+(run.holdMs||145000);
     emit({stage:'aligned',go:run.go,lastReady,lastVerified});
   },
   failed(){
     if(!arrived)arrive(-1);
     if(verifying)arrive(-1,true);
   }
 };
}
