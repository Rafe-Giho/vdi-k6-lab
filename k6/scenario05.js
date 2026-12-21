const selectedTest={item:5,exec:test05Scale.name};

export async function test05Scale(){
 // The coordinator dispatches the extra user only after every base desktop is live.
 // The extra user stays open through an OCI observation with the entire base.
 if(run.waitAssignment)requireState(run.extra&&run.users.length===1&&!run.directPool,'scope');
 await runSession({
   mode:'work',reopen:run.extra?reopenAssigned:null,
   monitor:!!run.waitAssignment,diagnose:!!run.waitAssignment,captureFailure:!!run.extra,
   async work({save,session}){
     await save('desktop');
     if(run.waitAssignment){
       const until=Date.now()+90000;
       while(Date.now()<until){
         requireState(await session.stage('scale-confirm'),'session');
         if(await scaleState()==='connected'){
           emit({stage:'scale-connected'});
           return;
         }
         await pause(1500);
       }
       throw Error('scale-unconfirmed');
     }
   },
   holdUntil:()=>run.extra?Date.now()+12000:run.end
 });
}

// Only the new participant may reopen the assigned desktop. Do not re-submit
// credentials, revisit the auto-launch URL or click an allocation row.
async function reopenAssigned(p,win,ctx,start,deadline,windowAt){
 if(run.waitAssignment)return waitForAssigned(p,win,ctx,start,deadline,windowAt);
 const pages=ctx.pages();
 if(p.isClosed()||!['portal','desktop'].includes(locationKind(p.url()))||
    !pages.length||pages.length>2||pages.some(q=>!['portal','desktop'].includes(locationKind(q.url()))))return false;
 if(pages.length===2){
   if(locationKind(p.url())!=='portal'||p.url()===win.url())return false;
   if(!win.isClosed())await win.close();
 }
 // Let the service finish provisioning and release the failed web connection.
 // Keep the first submission timestamp and the original timeout.
 await pause(15000);
 if(ctx.pages().length!==1||p.isClosed()||!['portal','desktop'].includes(locationKind(p.url()))||Date.now()+20000>=deadline)return false;
 if(run.directPool){
   const retry=await p.evaluate(()=>window.__bmtReopenDirect?.()===true);
   if(retry)emit({stage:'available-open',reason:'nla',ms:Date.now()-start});
   return retry;
 }
 await p.goto(entryFor(true),{waitUntil:'domcontentloaded',timeout:20000});
 const until=Math.min(deadline,Date.now()+30000);
 while(Date.now()<until){
   if(p.isClosed()||ctx.pages().length!==1||locationKind(p.url())!=='portal')return false;
   const row=await sample(p,run.pool);
   if(row?.status==='new')return false;
   if(row?.status==='available'&&!row.dialog){
     if(ctx.pages().length!==1||locationKind(p.url())!=='portal')return false;
     emit({stage:'available-open',reason:'nla',ms:Date.now()-start});
     await p.mouse.click(row.x,row.y,{delay:70});
     return true;
   }
   await pause(500);
 }
 return false;
}
