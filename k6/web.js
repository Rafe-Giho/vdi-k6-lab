// Composed in memory by run.py. No credentials on the command line or in files.
import {browser} from 'k6/browser';
import {check,sleep} from 'k6';
import execution from 'k6/execution';
import http from 'k6/http';
import { Counter, Trend } from 'k6/metrics';
const base='https://published.desktops.__REGION__.oci.oraclecloud.com/';
const users=run.users;
const entryFor=initial=>base+'?tenant='+encodeURIComponent(run.tenant)+'&domain=__DOMAIN__'+
 (initial?'':'&desktop_pool='+encodeURIComponent(run.pool));
// k6 starts Chromium before invoking the VU function. Stagger scenarios, not sleeps
// inside an already-running browser. Login slots use a shared time origin.
const staggered=!!run.go&&users.length>1;
if(run.item!==selectedTest.item)throw Error('test number mismatch');
const scenarios={};
for(let i=0;i<(staggered?users.length:1);i++){
 const offset=staggered?Math.floor(i/(run.batch||1))*run.stagger:0;
 scenarios[staggered?'web_'+i:'web']={exec:selectedTest.exec,executor:'per-vu-iterations',vus:staggered?1:users.length,
   iterations:1,startTime:offset+'ms',maxDuration:(run.limit*1000-offset)+'ms',options:{browser:{type:'chromium'}}};
}
export const options={
 scenarios,
 systemTags:['method','status','scenario','vu'],thresholds:{checks:['rate==1']}
};
function participant(){
 const index=staggered?Number(execution.scenario.name.slice(4)):__VU-1;
 return users[index];
}
function emit(e){console.log('OBS '+JSON.stringify({at:Date.now(),user:participant().name,...e}));}
function locationKind(url){
 if(url.startsWith('https://'+run.host+'/'))return 'iam';
 if(url.startsWith(base))return 'portal';
 if(/^https:\/\/[a-z0-9.-]+\.desktops\.__REGION__\.oci\.oraclecloud\.com\//i.test(url))return 'desktop';
 return 'other';
}
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function delay(t){
 let remaining;
 while((remaining=t-Date.now())>0)await pause(remaining);
}
function checkDeadline(target){
 if(target&&Math.abs(Date.now()-target)>1000)throw Error('late');
}
// A slow IAM page must not trip the per-operation 35 s timeout. Only the
// scenario-wide budget applies while waiting for the original page to load.
function signInTimeout(){
 if(!run.sync)return 35000;
 const left=run.go-Date.now();
 if(left<=0)throw Error('preparation timeout');
 return left;
}

// In native window mode (viewport:null) k6's page.screenshot can panic.
// Use the same remote canvas as the resize measurement, never the host desktop.
async function nativeCanvas(page,format){
 return page.evaluate(type=>{
   const c=document.querySelector('canvas');
   if(!c||!c.width||!c.height||!document.title.includes('Windows Desktop')||
      Array.from(document.querySelectorAll('input[type=password]')).some(p=>p.getClientRects().length))return null;
   return c.toDataURL(type,.76).split(',')[1];
 },format);
}
// Only the original sign-in form, while Chromium is still hiding the password.
// Do not change its contents, window geometry or styling to make a recording.
async function recordSignIn(page,user,trusted,target){
 const until=target||Date.now()+3700;
 const many=users.length>10;
 // Stagger the captures, never the synchronized login itself.
 const offset=many?(__VU*83)%850:0;
 await delay(until-(many?4400:3700)+offset);
 try{
   if(run.item===2){
     // A null viewport crashes k6 screenshot(). Set only the IAM page to its
     // existing size. The separate desktop popup keeps native resize behavior.
     const size=await page.evaluate(()=>({width:innerWidth,height:innerHeight}));
     await page.setViewportSize(size);
   }
   while(Date.now()<until-(many?950:450)){
     if(!trusted())break;
     const safe=await page.evaluate(name=>{
       const input=document.getElementById('idcs-signin-basic-signin-form-username');
       const passwords=document.querySelectorAll('input[type=password]');
       const pw=passwords[0];
       return input?.value===name&&input.getClientRects().length>0&&passwords.length===1&&
         pw.getClientRects().length>0&&!!pw.value&&
         ['disc','circle','square'].includes(getComputedStyle(pw).webkitTextSecurity);
     },user);
     if(!safe||!trusted())break;
     const at=Date.now();
     if(at>until-400)break;
     await page.screenshot({path:run.movie+'/'+user+'-frame-'+at+'.jpg',type:'jpeg',
       quality:76,timeout:Math.min(1200,until-at-250)});
     await delay(Math.min(at+(many?1050:220),until-300));
   }
 }catch(_){emit({stage:'capture-skipped',reason:'signin-frame'});}
 await delay(until);
}
// After submission, capture only the portal or remote desktop.
function startMovie(ctx,user,start,chosen=false){
 if(!run.movie)return null;
 const group=run.managed&&[4,5,6].includes(run.item);
 let stopped=false,timer,pending,desktop,count=0;
 const tick=async()=>{
   if(stopped)return;
   const at=Date.now();
   const interval=group?1200:run.item===2?150:run.item===4?Math.max(140,users.length*12):
      participant().initial&&at-start>30000?1000:run.item===6?150:85;
   try{
     const pages=ctx.pages();
     const current=desktop||pages[pages.length-1];
     if(current&&!current.isClosed()&&['portal','desktop'].includes(locationKind(current.url()))){
       const safe=await current.evaluate(()=>!Array.from(document.querySelectorAll('input[type=password]')).some(x=>x.getClientRects().length)&&
           document.readyState!=='loading').catch(()=>false);
       if(safe&&['portal','desktop'].includes(locationKind(current.url()))){
         if(run.item===2){
           const jpg=await nativeCanvas(current,'image/jpeg');
           if(jpg)emit({stage:'native-frame',at,jpg});
         }else await current.screenshot({path:run.movie+'/'+user+'-frame-'+at+'.jpg',type:'jpeg',quality:group?64:76,timeout:2000});
         count++;
       }
     }
   }catch(_){/* Transient navigation must not change the measured outcome. */}
   if(!stopped&&count<1600)timer=setTimeout(loop,Math.max(10,interval-(Date.now()-at)));
 };
 const loop=()=>{pending=tick();};
 timer=setTimeout(loop,group&&run.item!==4?100+(__VU*83)%1000:100);
 return {
   bind:page=>{desktop=page;},
   stop:async()=>{stopped=true;clearTimeout(timer);await pending;}
 };
}
function requireState(ok,step){if(!ok)throw Error(step);}
async function connect(p,ctx,user,start,monitor,initial,reopen,postMs=0){
 let requested=false,again=false,reopened=false,since=0,prev='',win=null,diagAt=start;
 const scale=run.waitAssignment?scalePortal():null;
 let directStarted=false,directReady=false,lastPhase='';
 let postAllowed=!run.postLimit,postAttempt=1;
 // The submission barrier has set the shared clock by the time connect() runs.
 const postAt=postMs?run.go+postMs:0;
 if(postMs)requireState(run.item===4&&run.sync&&run.directPool&&!initial&&users.length===100&&
    Number.isInteger(postMs)&&postMs>=3000&&postMs<8000&&postMs%50===0,'scope');
 let deadline=start+(run.extra||(initial&&(run.managed||[1,2].includes(run.item)))?640000:110000);
 // A resident coordinator started before scaleDeadline was added can still
 // supply the original k6 worker clock. Neither clock restarts on a reopen.
 const first=!!scale&&run.item===1;
 if(first)deadline=Infinity;
 else if(scale)deadline=run.scaleDeadline||start+600000-Math.ceil(execution.instance.currentTestRunDuration);
 let windowAt=0,nextCheck=0;
 while(Date.now()<deadline){
   if(scale&&(first||requested)&&Date.now()>=nextCheck){
     nextCheck=Date.now()+4000;
     await scaleState();
     if(Date.now()>=deadline)break;
   }
   const pages=ctx.pages();
   if(!win&&(!run.directPool||directReady)){
     for(const q of pages){
       if(!['desktop','portal'].includes(locationKind(q.url())))continue;
       if(await q.evaluate(()=>document.title.includes('Windows Desktop')&&!!document.querySelector('canvas')).catch(()=>false)){
         // A preceding portal sample must not postpone the first Windows error check.
         win=q;diagAt=0;windowAt=Date.now();emit({stage:'window',ms:windowAt-start});break;
       }
     }
   }
   if(win){
     const closed=win.isClosed();
     requireState(!closed||(first&&win!==p&&!p.isClosed()),'closed');
     const bar=closed?null:await taskbarSample(win);
     if(bar&&bar.light>.52&&bar.blue>140){
        if(scale&&Date.now()>deadline)break;
        emit({stage:'taskbar',ms:Date.now()-start,attempts:monitor?.count()||0,bar});
        return win;
     }
     if(Date.now()>=diagAt){
       diagAt=Date.now()+1000;
       const reason=closed?'ended':await win.evaluate(item=>{
         const t=document.body?.innerText||'';
         // 0x02-4 also appears on a generic host disconnect before the taskbar.
         if(item===4&&/Failed to connect to host/i.test(t)&&!/Network Level Authentication failed/i.test(t))
           return 'edge-host-disconnected';
         const code=t.match(/0x01-\s*(\d+)\b/i);
          if(code&&code[1]!=='55')return 'launch-'+code[1];
          return /0x02-4\b/.test(t)?'nla':code||/Application Start Failed/i.test(t)?'launch':/Application Has Ended/i.test(t)?'ended':'';
       },run.item).catch(()=>'');
       if(reason){
         const pending=reason==='nla'||(first&&['launch','ended'].includes(reason));
         if(pending&&reopen&&requested&&(scale||(!reopened&&Date.now()+45000<deadline))){
           // One recovery episode, with a separate record for each actual click.
           if(!reopened){
             if(!closed)await shot(win,reason+'-first').catch(()=>{});
             emit({stage:'recovery',action:'attempt',method:'reopen-assigned',reason,elapsed:Date.now()-start});
           }
           reopened=true;
           const opened=scale?await reopen(p,win,ctx,start,deadline,windowAt,reason):
             await reopen(p,win,ctx,start,deadline).catch(()=>false);
           if(opened){
             if(run.directPool){directStarted=false;directReady=false;lastPhase='';}
             win=null;diagAt=0;continue;
           }
           if(scale&&Date.now()>=deadline)break;
         }else if(reason!=='edge-host-disconnected')await shot(win,'error').catch(()=>{});
         emit({stage:'terminal',reason});throw Error(reason);
       }
       // Reconnect the existing web client once without another IAM login or start POST.
       if(run.item===4&&!reopened&&Date.now()-windowAt>=20000&&deadline-Date.now()>15000&&
          locationKind(win.url())==='desktop'&&(monitor?.count()||0)<2){
         reopened=true;
         const elapsed=Date.now()-start;
         emit({stage:'recovery',action:'attempt',method:'reload-desktop',reason:'taskbar-timeout',
               elapsed,windowMs:Date.now()-windowAt});
         try{
           const response=await win.reload({waitUntil:'domcontentloaded',timeout:Math.min(15000,deadline-Date.now())});
           emit({stage:'recovery',action:'result',method:'reload-desktop',status:response?.status()||0,elapsed:Date.now()-start});
         }catch(_){
           // Navigation may finish after the reload wait. Keep checking the same tab.
           emit({stage:'recovery',action:'result',method:'reload-desktop',status:0,elapsed:Date.now()-start});
         }
         diagAt=0;
         continue;
       }
     }
   }else{
     if(run.directPool&&!directReady&&p.url().startsWith(base+'client/')){
       const d=await p.evaluate(([at,allowed])=>window.__bmtDirect?.(at,allowed)||null,[postAt,postAllowed]).catch(()=>null);
       if(d?.phase==='post-slot'){
         if(lastPhase!==d.phase)emit({stage:'post-slot',target:postAt,waitMs:Math.max(0,postAt-Date.now())});
         lastPhase=d.phase;
         await delay(postAt);
         continue;
       }
       if(d?.phase==='post-permit'){
         postAllowed=await waitPostPermit(1,deadline);
         if(!postAllowed){emit({stage:'post-cancel'});throw Error('post-permit');}
         continue;
       }
       if(d&&d.phase!==lastPhase){
         lastPhase=d.phase;
         if(['starting','opened','failed'].includes(d.phase)&&!directStarted){
           directStarted=true;
           emit({stage:'direct-start',at:d.sent,ms:d.sent-start,skipped:d.skipped,attempt:postAttempt,
             ...(postAt&&postAttempt===1?{target:postAt,lateMs:d.sent-postAt}:{})});
           if(initial&&!requested){
             requested=true;
             if(run.item===4&&run.allocationMs)deadline=start+run.allocationMs;
             emit({stage:'open'});
           }
         }
         if(run.postGapMs>0&&(d.phase==='failed'||d.phase==='opened'))releasePostPermit(postAttempt);
         if(d.phase==='failed'){
           if(run.item===4&&run.managed&&initial&&requested&&postAttempt===1&&
              d.status===502&&d.reason==='start-error'&&d.gets===0&&d.posts===1&&d.skipped>0&&
              ctx.pages().length===1){
             const until=await waitAllocated(p,ctx,start,deadline);
             if(until){
               deadline=until;postAttempt=2;directStarted=false;lastPhase='';
               continue;
             }
           }
           if(!initial&&postAttempt===1&&d.status===502&&d.reason==='start-error'&&
              d.gets===0&&d.posts===1&&d.skipped>0&&ctx.pages().length===1){
             const errorAt=Date.now();
             emit({stage:'direct-502',at:errorAt,status:502,gets:0,posts:1});
             const until=Math.max(errorAt+5000,monitor?.retryAfter?.()||0);
             if(until<deadline-31000){
               await delay(until);
               const granted=!run.postLimit||await waitPostPermit(2,deadline-31000);
               if(granted&&ctx.pages().length===1&&p.url().startsWith(base+'client/')&&
                  await p.evaluate(()=>window.__bmtRetry502?.()===true).catch(()=>false)){
                 emit({stage:'recovery',action:'attempt',method:'retry-start',reason:'post-502',elapsed:Date.now()-start});
                 postAttempt=2;directStarted=false;lastPhase='';
                 continue;
               }
               if(granted&&run.postGapMs>0)releasePostPermit(2);
             }
             emit({stage:'post-cancel'});
           }
           emit({stage:'direct-failed',reason:d.reason,status:d.status,gets:d.gets,posts:d.posts});
           throw Error('direct-failed');
         }
         if(d.phase==='opened'){
           directReady=true;
           emit({stage:'direct-ready',at:d.received,status:d.status,gets:d.gets,posts:d.posts,skipped:d.skipped,ms:d.received-start,attempt:postAttempt});
         }
       }
     }
     if(monitor&&!directStarted&&!(scale&&requested)){
       if(locationKind(p.url())==='portal'&&Date.now()>=diagAt){
         diagAt=Date.now()+1500;
         const d=await p.evaluate(()=>window.__bmtRead?.()).catch(()=>null);
         if(d)emit({stage:'portal',phase:d.phase,age:d.age,events:d.events.filter(e=>e.asset==='publisheddesktops'||e.type==='exception')});
       }
       await monitor.poll(start);
     }
     if(scale&&!reopened){
       requested=await scale(p,ctx,deadline);
     }else if(!run.directPool&&initial&&!reopened&&pages.length===1&&p.url().startsWith(base)){
       const r=await sample(p,run.pool);
       if(r?.status==='failed')throw Error('vdi-failed');
        if(r&&prev!==r.status){prev=r.status;emit({stage:'pool-state',status:prev});}
       if(r&&!r.dialog&&!requested&&r.status==='new'){
          requested=true;
          if(run.item===4&&run.allocationMs)deadline=start+run.allocationMs;
          emit({stage:'open'});await p.mouse.click(r.x,r.y,{delay:70});
       }else if(r&&!r.dialog&&requested&&!again&&r.status==='available'){
          if(!since)since=Date.now();
          if(Date.now()-since>=6000&&ctx.pages().length===1){
             again=true;emit({stage:'available-open'});await p.mouse.click(r.x,r.y,{delay:70});
          }
       }else since=0;
     }
   }
   await pause(win||run.postGapMs>0 ? 150 : 350);
 }
 if(run.directPool&&!directReady)emit({stage:'direct-failed',reason:lastPhase||'client-timeout'});
 emit({stage:'terminal',reason:'desktop-timeout'});throw Error('desktop-timeout');
}
async function shot(page,name){
 const file=participant().name+'-'+name+'.png';
 if(run.item===2){
   const png=await nativeCanvas(page,'image/png');
   if(png)emit({stage:'capture',file,png});
   else requireState(name!=='end','native canvas missing');
   return;
 }
 await page.screenshot({path:run.out+'/'+file,timeout:6000});
 emit({stage:'capture',file});
}
// Never capture a sign-in screen, token page or an unrelated browser tab.
async function failureShot(ctx,step){
 if(!ctx||!['desktop','work'].includes(step))return;
 const pages=ctx.pages().slice().reverse();
 for(const page of pages){
   if(page.isClosed()||!['portal','desktop'].includes(locationKind(page.url())))continue;
   const safe=await page.evaluate(()=>{
     if(document.readyState==='loading'||Array.from(document.querySelectorAll('input[type=password]')).some(x=>x.getClientRects().length))return false;
     return (document.title.includes('Windows Desktop')&&!!document.querySelector('canvas'))||
       (!document.querySelector('form,iframe')&&!!window.__bmtPool&&document.body.innerText.includes(window.__bmtPool));
   }).catch(()=>false);
   if(safe&&['portal','desktop'].includes(locationKind(page.url()))){
     await shot(page,'failure-'+step);
     return;
   }
 }
 emit({stage:'capture-skipped',reason:'no-safe-screen'});
}
function failureReason(step,e){
 const message=String(e.message||'');
 if(step==='deadline')return 'late';
 if(step==='work'&&['video-source','video-not-playing','video-stalled','video-ad','sample-timeout'].includes(message))return message;
 if(/^(edge-[a-z-]+|launch-\d+|taskbar-missing)$/.test(message)||['nla','launch','ended','desktop-timeout','vdi-failed','operator-stop','origin','identity','scope'].includes(message))return message;
 if(/timeout|timed out/i.test(String(e)))return 'timeout';
 if(/closed|disconnected/i.test(String(e)))return 'closed';
 return ['desktop','work'].includes(step)?step+'-error':'other';
}
// Each k6 bundle supplies one named entry point. This function owns exactly
// one browser context and one original submission clock, including any recovery.
async function runSession(spec){
 const u=participant(),user=u.name;
 const initial=run.extra||u.initial===true;
 const entry=entryFor(initial||!!run.directPool);
 const observe=info=>emit({stage:'detail',...info});
 let s,p,monitor,movie,step='scope',done=false,withheld=false;
 let target=run.go,managedWindow=null;
 try{
   requireState(/^__PREFIX__(?:0[1-9]|[1-9]\d|10\d|110)$/.test(user)&&run.pool==='__POOL__','scope');
   requireState(!!run.sync===!!spec.gate,'scope');
   observe({step:'scenario',item:selectedTest.item,entry:selectedTest.exec});
   if(run.go)emit({stage:'preparing',go:run.go});
   step='context';
   s=await openSession(user,spec.mode,spec.nativeWindow?null:run.viewport,observe);
   const ctx=s.context;
   if(spec.prepare)await spec.prepare(ctx);
   p=await ctx.newPage();step='signin';
   await p.goto(entry,{waitUntil:'domcontentloaded',timeout:signInTimeout()});
   const pw=p.locator('input[type=password]').first();
   await pw.waitFor({state:'visible',timeout:signInTimeout()});
   const trusted=()=>locationKind(p.url())==='iam';
   requireState(trusted(),'origin');
   const field=p.locator('#idcs-signin-basic-signin-form-username');
   await field.fill(user);
   requireState(trusted()&&await field.inputValue()===user,'identity');
   await pw.fill(u.password);
   if(spec.monitor){
     await ctx.addInitScript('('+portalDiagnostics.toString()+')('+JSON.stringify(base.slice(0,-1))+','+JSON.stringify(run.pool)+');');
     const signin=spec.signInRecovery?await spec.signInRecovery(p,ctx,s,field,pw,u):null;
     monitor=await monitorPortal(p,ctx,user,entry,spec.diagnose,u.offsetMs,u.callbackMs,signin);
   }
   if(run.directPool){
     requireState(run.pool==='__POOL__'&&run.tenant==='__TENANT__'&&
        run.directPool==='__POOL_ID__','scope');
     await ctx.addInitScript('('+installDirectDesktop.toString()+')('+JSON.stringify(base.slice(0,-1))+','+JSON.stringify(run.directPool)+');');
   }
   emit({stage:'ready',go:run.sync?null:run.go});
   if(spec.gate){
     step='barrier';
     await spec.gate.wait(async()=>{
       step='identity';
       requireState(trusted()&&await field.inputValue()===user&&await pw.inputValue()===u.password,'stale form');
       step='barrier';
     });
   }
   target=run.go+(u.offsetMs||0);
   if(run.movie&&[1,2,4,5].includes(run.item)&&(run.item!==5||run.extra)){
     await recordSignIn(p,user,trusted,target);
   }
   await delay(target);
   step='deadline';checkDeadline(target);
   step='identity';requireState(trusted()&&await field.inputValue()===user,'origin');
   if(run.submitWindowMs)requireState(trusted()&&await pw.inputValue()===u.password,'stale form');
   step='deadline';checkDeadline(target);
   s.submit();
   monitor?.submitted();
   const baseline=execution.instance.currentTestRunDuration,start=Date.now();
   emit({stage:'submit',start,go:target});
   await pw.press('Enter',{noWaitAfter:true});
   movie=startMovie(ctx,user,start);
   step='desktop';
   const win=await connect(p,ctx,user,start,monitor,initial,spec.reopen,u.postMs);
   movie?.bind(win);
   await s.bind(win);
   managedWindow=win;
   requireState(await s.stage('desktop'),'desktop');
   step='work';
   const save=name=>shot(win,name);
   const recordSelected=()=>{
     if(movie)return;
     movie=startMovie(ctx,user,start,true);
     movie?.bind(win);
   };
   await spec.work({win,session:s,user,start,baseline,save,observe,recordSelected});
   if(movie&&!run.managed){await movie.stop();movie=null;}
   if(run.managed&&run.item===5)await holdScale(s,run.token);
   const release=run.managed&&run.item===5?0:spec.holdUntil?spec.holdUntil():run.end;
   if(release){
     while(Date.now()<release){
       if(!await s.stage('hold'))throw Error('disconnected');
       await pause(Math.min(5000,Math.max(0,release-Date.now())));
     }
   }
   requireState(await s.stage('end'),'end');
   await shot(win,'end');
   emit({stage:'end',attempts:monitor?.count()||0});done=true;
 }catch(e){
   spec.gate?.failed();
   const reason=failureReason(step,e);
   withheld=run.sync&&step==='barrier'&&/peer failed|barrier timeout/.test(String(e));
   emit({stage:withheld?'withheld':'failed',step,kind:e.name||'error',reason,skewMs:target?Date.now()-target:null,attempts:monitor?.count()||0});
   if(spec.captureFailure&&!withheld&&!['nla','launch','ended','operator-stop'].includes(reason)){
     await failureShot(s?.context,step).catch(()=>emit({stage:'capture-skipped',reason:'capture-error'}));
   }
 }
 finally{
   if(movie)await movie.stop();
   if(!withheld)check(done,{'workflow reached end':x=>x});
   monitor?.flush();
   try{
     if(run.managed){
       const live=!!managedWindow&&(done||await s.stage('managed-idle').catch(()=>false));
       sealHeld(user,s,live);
       if(live)await heldLoop(s,managedWindow,user);
     }
   }finally{
     // The response listener belongs to the portal page. Close it only
     // after the last held phase, before its browser context.
     if(monitor&&p&&!p.isClosed())await p.close().catch(()=>{});
     if(s)await s.close();
   }
 }
}
