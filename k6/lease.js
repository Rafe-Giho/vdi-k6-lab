// Private, per-container mailbox. Never accept a URL, JS, password or new identity.
// k6 owns the same browser and VDI page for the entire lifetime of this iteration.
function heldCommand(){
 const r=http.get('http://127.0.0.1:6767/',{timeout:'2s',redirects:0,tags:{phase:'held'}});
 if(r.status!==200||!r.body.startsWith('{'))return null;
 return JSON.parse(r.body);
}
async function holdScale(s,token){
 // Only the coordinator can seal the base measurement after the extra worker ends.
 while(Date.now()<run.end){
   if(!await s.stage('hold'))throw Error('disconnected');
   const msg=heldCommand();
   if(msg?.op==='close'||msg?.token===token&&msg.op==='finish')return;
   await pause(3000);
 }
 throw Error('timeout');
}
async function holdCheckpoint(s,win,user){
 requireState(await s.stage('end'),'end');
 await shot(win,'end');
 emit({stage:'end'});
}
function sealHeld(user,s,live){
 emit({stage:'held-seal',contextId:s?.id||'',live,leaseUser:user});
}
async function heldLoop(s,win,user){
 let last=run.token,beat=0;
 const pulse=()=>emit({stage:'held-pulse',contextId:s.id});
 await pause((__VU%100)*15);
 while(Date.now()<run.expires){
   if(Date.now()-beat>=8000){
     if(!await s.stage('managed-idle'))break;
     beat=Date.now();pulse();
   }
   const job=heldCommand();
   if(job?.op==='close')break;
   if(job?.op==='release'&&job.targets?.[user]===s.id)break;
   if(job?.op!=='run'||job.token===last||!job.cohort.includes(user)||Date.now()>job.acceptBy){
     await pause(2200);continue;
   }
   requireState([5,6].includes(job.item)&&/^[a-f0-9]{24}$/.test(job.token)&&
       job.end>job.acceptBy&&job.end<run.expires&&job.cohort.length<=109,'scope');
   last=job.token;
   let movie=null,ok=false;
   try{
     // The identity of participant() remains bound to the original VU.
     Object.assign(run,{item:job.item,token:last,play:job.play,end:job.end,sample:job.sample,
       selectUntil:job.selectUntil,media:job.media,cohort:job.cohort,movie:'/tmp/bmt'});
     requireState(await s.stage('resume'),'session');
     // An open client window alone does not prove the Windows desktop is ready.
     for(let n=0;n<3;n++){
       const bar=await taskbarSample(win);
       if(bar&&bar.light>.52&&bar.blue>140)break;
       if(n===2)throw Error('taskbar-missing');
       await pause(500);
     }
     emit({stage:'resume',contextId:s.id});
     await shot(win,'desktop');
     movie=startMovie(s.context,user,Date.now(),true);
     movie?.bind(win);
     if(job.item===5)await holdScale(s,last);
     else await media(win,s,user,()=>{});
     await holdCheckpoint(s,win,user);
     ok=true;
   }catch(e){
     emit({stage:'failed',step:'work',reason:failureReason('work',e)});
     await failureShot(s.context,'work').catch(()=>{});
   }finally{
     if(movie)await movie.stop();
   }
   check(ok,{'held phase reached end':x=>x});
   const live=ok||await s.stage('managed-idle').catch(()=>false);
   sealHeld(user,s,live);
   if(!live)break;
   beat=0;
 }
 emit({stage:'held-left',contextId:s.id});
}
