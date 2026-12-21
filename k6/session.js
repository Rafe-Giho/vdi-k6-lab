// Composed into the stdin script. One k6 iteration owns one account until the final stage.
async function openSession(owner,mode,viewport,log){
 const login=mode==='login'||mode==='concurrent-login';
 const context=await browser.newContext({viewport});
 const id=__VU+'-'+__ITER+'-'+Date.now();
 let active=null, submissions=0;
 const cookiesPresent=async()=> (await context.cookies()).length>0;
 const audit=(action,detail={})=>log({step:'session',action,owner,contextId:id,mode,submissions,...detail});
 try{
   if(login)await context.clearCookies();
   const present=await cookiesPresent();
   audit(login?'login-reset':'isolated-start',{empty:!present});
   if(present)throw Error('unexpected cookie state');
 }catch(e){await context.close();throw e;}
 return {
   context,id,
   submit(reason){
     const resume=reason==='sso-429'&&mode==='login'&&run.item===4&&(run.postLimit===50||run.postLimit===35&&run.postGapMs===50)&&
       run.sync&&run.directPool&&!active&&submissions===1;
     if(!resume&&(reason!==undefined||submissions!==0))throw Error('repeat authentication blocked');
     submissions++;
     audit(resume?'continue-signin':'normal-signin');
   },
   async bind(page){
     if(active&&active!==page)throw Error('unexpected VDI replacement');
     active=page;
     audit('web-open',{cookiesPresent:await cookiesPresent()});
   },
   async stage(item,detail={}){
     const page=active;
     const closed=!page||(typeof page.isClosed==='function'&&page.isClosed());
     const state=closed?null:await page.evaluate(()=>{
       const c=document.querySelector('canvas');
       return {desktop:document.title.includes('Windows Desktop')&&!!c&&c.width>=800&&c.height>=500,
           ended:/Application Start Failed|Failed to connect to host|The Application Has Ended|Network Level Authentication failed|session has expired|세션이 만료/i.test(document.body.innerText)};
     }).catch(()=>null);
     const idp=context.pages().some(q=>/^https:\/\/idcs-[a-z0-9]+\.identity\.oraclecloud\.com\//i.test(q.url()));
     const present=await cookiesPresent();
     const action=state&&state.desktop&&!state.ended?'same-web-window':idp?'reauth-required':'reconnect-required';
     if(item!=='managed-idle')audit(action,{item,cookiesPresent:present,...detail});
     return action==='same-web-window';
   },
   async close(){audit('context-close');await context.close();}
 };
}
