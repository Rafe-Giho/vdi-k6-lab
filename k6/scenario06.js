const selectedTest={item:6,exec:test06Mixed.name};

export async function test06Mixed(){
 await runSession({
   mode:'work',monitor:true,diagnose:!!run.submitWindowMs,
   captureFailure:true,
   async work({win,session,user,save,recordSelected}){
     await save('desktop');
     await media(win,session,user,recordSelected);
   }
 });
}
