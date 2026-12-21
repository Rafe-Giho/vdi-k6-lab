// Only the BMT portal in the browser that completed the ordinary IAM flow.
// Never export a launch URL, SDK response or authentication material to k6.
function installDirectDesktop(origin,pool){
 if(window!==window.top||location.origin!==origin||!/^\/client\/?$/.test(location.pathname))return;
 if(window.__bmtDirect)return;
 const module='gen/clients/publishedDesktopsApiClient/publishedDesktopsApiClient';
 const root=origin+'/20220618';
 const list='/20220618/publishedDesktops',startPath=list+'/'+pool+'/actions/start';
 performance.setResourceTimingBufferSize?.(1500);
 const state={phase:'auth',skipped:0,posts:0,gets:0,status:0};
 const desktopURL=raw=>{
   try{
     const u=new URL(raw,location.href);
     return u.origin===origin?u.pathname:'';
   }catch(_){return '';}
 };
 // The portal's first signed list request is also its authentication-ready signal.
 // Leave this one UI operation pending until the portal tab is closed. No synthetic
 // desktop data, status, or successful measurement is returned to the portal.
 const skip=(verb,path)=>{
   if(verb==='GET'&&(path===list||path===list+'/'||path===list+'/'+pool)){
     state.skipped++;
     if(state.phase==='auth')state.phase='pending';
     return true;
   }
   if(verb==='POST'&&path===startPath)state.posts++;
   return false;
 };
 const nativeFetch=window.fetch;
 window.fetch=function(...args){
   const input=args[0],verb=String(args[1]?.method||input?.method||'GET').toUpperCase();
   if(skip(verb,desktopURL(input?.url||input)))return new Promise(()=>{});
   return Reflect.apply(nativeFetch,this,args);
 };
 const open=XMLHttpRequest.prototype.open,send=XMLHttpRequest.prototype.send;
 const blocked=new WeakSet();
 XMLHttpRequest.prototype.open=function(...args){
   const result=Reflect.apply(open,this,args);
   if(skip(String(args[0]).toUpperCase(),desktopURL(args[1])))blocked.add(this);
   else blocked.delete(this);
   return result;
 };
 XMLHttpRequest.prototype.send=function(...args){
   if(!blocked.has(this))return Reflect.apply(send,this,args);
 };
 const fail=reason=>{state.phase='failed';state.reason=reason;};
 async function launch(){
   try{
     const sdk=await new Promise((ok,bad)=>window.require([module],ok,bad));
     const client=sdk.DesktopServiceApi.createFromEndpoint(root);
     if(state.posts)return fail('already-started');
     const res=await client.startPublishedDesktop({publishedDesktopId:pool,connectionId:Date.now()});
     const raw=res?.data?.url;
     if(typeof raw!=='string'||!raw)return fail('missing-launch');
     const u=new URL(raw);
     if(u.protocol!=='https:'||u.port||u.username||u.password||u.hash||u.pathname!=='/'||
        !/^cell-[a-z0-9-]+\.devices\.desktops\.__REGION__\.oci\.oraclecloud\.com$/.test(u.hostname)||
        !['appId','instanceName','jwt'].every(name=>u.searchParams.get(name)))return fail('invalid-launch');
     // Keep the original encoded query in the emulator fragment in this browser.
     refresh();
     if(state.gets||state.posts!==1||state.status!==200)return fail('response-unconfirmed');
     window.open(u.origin+'/v1/emulator/browser/ui/emulator.html#'+u.search,'_blank','noopener,noreferrer');
     state.phase='opened';state.received=Date.now();
   }catch(e){
     if(Number.isInteger(e?.status))state.status=e.status;
     fail('start-error');
   }
 }
 const refresh=()=>{
   const calls=performance.getEntriesByType('resource').filter(e=>['fetch','xmlhttprequest'].includes(e.initiatorType));
   state.gets=calls.filter(e=>{
     const path=desktopURL(e.name);
     return path===list||path===list+'/'||path===list+'/'+pool;
   }).length;
   const post=calls.filter(e=>desktopURL(e.name)===startPath).pop();
   if(post?.responseStatus)state.status=post.responseStatus;
 };
 // A single item-5 retry is allowed only after a confirmed launch and an NLA failure.
 let reopened=false;
 window.__bmtReopenDirect=()=>{
   if(reopened||state.phase!=='opened'||state.status!==200)return false;
   reopened=true;state.posts=0;state.status=0;state.phase='pending';
   return true;
 };
 let retried502=false;
 window.__bmtRetry502=()=>{
   if(retried502||reopened||state.phase!=='failed'||state.reason!=='start-error'||
      state.status!==502||state.posts!==1||state.gets!==0||state.skipped<1)return false;
   retried502=true;
   state.posts=0;state.status=0;state.phase='pending';
   delete state.reason;
   return true;
 };
 window.__bmtDirect=(notBefore=0,permitted=true)=>{
   if(state.phase==='pending'&&typeof window.require==='function'&&window.require.defined?.(module)){
     if(Date.now()<notBefore)return {...state,phase:'post-slot'};
     if(!permitted)return {...state,phase:'post-permit'};
     state.phase='starting';state.sent=Date.now();
     void launch();
   }
   if(['opened','failed'].includes(state.phase))refresh();
   return {...state};
 };
}
