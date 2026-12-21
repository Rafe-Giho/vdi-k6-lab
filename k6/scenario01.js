const selectedTest={item:1,exec:test01Login.name};

export async function test01Login(){
 const first=run.waitAssignment===true;
 if(first)requireState(run.users.length===1&&run.users[0].initial&&!run.extra&&!run.directPool,'scope');
 await runSession({
   mode:'login',captureFailure:true,
   monitor:first,diagnose:first,reopen:first?waitForAssigned:null,
   async work({win,start,baseline,save,observe}){
     await edge(win,start,baseline,save,observe);
   }
 });
}
