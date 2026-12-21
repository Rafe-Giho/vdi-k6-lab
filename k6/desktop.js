// Korean Windows 11. Coordinates refer to the remote canvas.
function edgeControls(checkConnection=false){
 // The web client can lose the host after briefly painting a valid taskbar.
 // Reject its error overlay even if the previous canvas still contains Edge.
 const mediaCheck=checkConnection==='media';
 if(mediaCheck||checkConnection&&document.title.includes('Windows Desktop')){
   const message=document.body?.innerText||'';
   if(/0x02-4\b|Failed to connect to host|Network Level Authentication failed/i.test(message))
     return {terminal:'edge-host-disconnected'};
   if(/The Application Has Ended|session has expired|세션이 만료/i.test(message)||
      mediaCheck&&/0x02-2\b|Application Start Failed/i.test(message))
     return {terminal:'edge-session-ended'};
 }
 const c=document.querySelector('canvas');
 if(!c||c.width!==1376||c.height!==900||innerWidth!==1440||innerHeight!==900||
    !document.title.includes('Windows Desktop')||
    Array.from(document.querySelectorAll('input[type=password]')).some(x=>x.getClientRects().length))return null;
 const a=document.createElement('canvas');a.width=1376;a.height=900;
 const g=a.getContext('2d');g.drawImage(c,0,0);
 const rgb=g.getImageData(0,0,1376,900).data;
 const at=(x,y)=>(y*1376+x)*4;
 const dark=i=>Math.max(rgb[i],rgb[i+1],rgb[i+2])<145;
 const light=i=>Math.min(rgb[i],rgb[i+1],rgb[i+2])>190;
 const blue=i=>rgb[i+2]-rgb[i]>75&&rgb[i+2]>130;
 const green=i=>rgb[i+1]-rgb[i]>65&&rgb[i+1]-rgb[i+2]>12;
 function pixels(x,y,w,h,test){
   let n=0;
   for(let j=y;j<y+h;j++)for(let i=at(x,j);i<at(x+w,j);i+=4)if(test(i))n++;
   return n;
 }
 // The four progress markers and privacy link distinguish first run from
 // arbitrary pages. Never choose the sign-in, import or sharing options.
 if(pixels(52,770,170,20,blue)>225&&pixels(50,55,400,65,dark)>250){
   // The Korean introduction sometimes has no active dot. Verify both
   // the title and privacy link silhouettes before accepting that layout.
   if(checkConnection===true&&[622,492,294,320,316,305,358,292].every((v,i)=>
      Math.abs(pixels(50+i*50,55,50,65,dark)-v)<=40)&&[60,95,168,164,47].every((v,i)=>
      Math.abs(pixels(52+i*40,770,40,20,blue)-v)<=25))return {firstRun:'intro'};
   const marker=[0,1,2,3].map(n=>pixels(588+12*n,776,5,6,dark));
   const i=marker.findIndex(n=>n>17);
   if(i>=0&&marker.filter(n=>n>10).length===1){
     // Items 1 and 4 end at window display. Leave preferences untouched.
     if(checkConnection===true&&pixels(50,55,400,65,dark)>1000&&pixels(52,770,170,20,blue)>350)
       return {firstRun:i};
     const radio=i===1||i===3;
     const google=pixels(54,668,215,40,blue)>4500;
     const declined=radio&&pixels(144,666,25,32,blue)>85&&pixels(56,711,110,42,blue)>1600;
     if((i===2)===google&&(!radio||declined||pixels(144,666,25,32,dark)>45))
       return {welcome:['intro','import','google','sharing'][i],radio,declined};
   }
 }
 // Locate the pinned Edge swirl by its blue, green and white areas.
 // The icon moves when other apps start. A blue underline means foreground.
 let center=null,best=0;
 for(let x=530;x<1110;x++){
   if(!blue(at(x-8,875))||!green(at(x+7,874)))continue;
   const l=pixels(x-11,870,7,12,blue),r=pixels(x+5,871,6,6,green);
   const b=pixels(x-4,883,8,4,blue),hole=pixels(x-1,877,5,4,light);
   if(l>52&&r>14&&b>16&&hole>7&&l+r+b+hole>best){center=x;best=l+r+b+hole;}
 }
 if(!center&&checkConnection){
   // Match the cyan crest, green tip, blue left arc and navy base at 32/48 px.
   // The transparent center varies with the wallpaper.
   function swirl(x,y,k){
     function near(dx,dy,r,g,b){
       const i=at(x+Math.round(dx*k),y+Math.round(dy*k));
       return Math.abs(rgb[i]-r)<48&&Math.abs(rgb[i+1]-g)<48&&Math.abs(rgb[i+2]-b)<48;
     }
     return near(-12,-1,8,130,220)&&near(10,-1,75,210,110)&&near(0,-11,40,195,214)&&
       near(-6,-11,50,195,230)&&near(6,-10,55,202,193)&&near(11,-6,80,221,120)&&
       near(7,1,60,200,120)&&near(-9,1,6,130,220)&&near(-11,5,12,124,210)&&
       near(-6,7,2,85,160)&&near(-2,11,10,82,160)&&near(2,12,9,80,155)&&near(6,10,9,78,150);
   }
   // An open Start panel covers the desktop. Only search its pinned apps.
   for(const left of [320,368]){
     if(![350,450,550,650,750].every(y=>light(at(left+8,y))&&light(at(left+631,y))))continue;
     if([350,450,550,650,750].filter(y=>!light(at(left-8,y))||!light(at(left+648,y))).length<3)continue;
     for(let y=206;y<526;y+=2)for(let x=left+64;x<left+590;x+=2){
       if(blue(at(x-12,y-1))&&swirl(x,y,1)&&pixels(x-43,y+20,86,18,dark)>80)
         return {icon:false,shortcut:'start',x,y};
     }
     return {icon:false};
   }
   // Require the shortcut overlay and its two-line caption, not just a logo.
   for(let x=38;x<300;x+=75)for(let y=32;y<820;y+=2){
     if(blue(at(x-18,y-1))&&swirl(x,y,1.5)&&pixels(x-24,y+11,13,13,light)>60&&
        pixels(x-29,y+27,58,30,light)>40&&pixels(x-29,y+27,58,30,dark)>40)
       return {icon:false,shortcut:'desktop',x,y};
   }
   // Open Start only on a verified four-pane Windows button.
   for(let x=280;x<700;x++){
     if(!blue(at(x-6,870))||!blue(at(x+6,882)))continue;
     const gap=i=>rgb[i]>135&&rgb[i+1]>190&&rgb[i+2]>190;
     if(pixels(x-10,876,21,1,gap)>=17&&pixels(x,866,1,21,gap)>=17&&
        pixels(x-11,865,23,23,blue)>390&&pixels(x-15,861,31,2,light)>45)
       return {icon:false,shortcut:'open-start',x,y:876};
   }
 }
 if(!center)return {icon:false};
 const active=pixels(center-10,891,20,6,blue)>16;
 if(!active)return {icon:center};
 // Match the three Windows caption buttons at 46 px intervals. Click the
 // verified square maximize glyph only on a restored, foreground Edge window.
 function caption(x,y){
   return pixels(x-51,y-2,11,5,dark)>=8&&pixels(x-51,y-6,11,12,dark)<=21&&
     pixels(x+40,y-6,13,13,dark)>=13&&pixels(x+40,y-6,13,13,dark)<48&&
     pixels(x-6,y-6,13,13,dark)>=24&&pixels(x-6,y-6,13,13,dark)<65&&
     pixels(x-2,y-2,4,4,light)>=14;
 }
 if(caption(1307,20))return {icon:center,active,maximized:true};
 for(let y=15;y<435;y++)for(let x=540;x<1308;x++){
   if(!dark(at(x-46,y))||!dark(at(x-50,y))||!dark(at(x-42,y))||
      !light(at(x-46,y-3))||!light(at(x-46,y+3)))continue;
   if(caption(x,y)&&pixels(x-6,y-6,13,3,dark)>=8&&pixels(x-6,y+3,13,4,dark)>=8)
     return {icon:center,active,maximize:[x,y]};
 }
 return {icon:center,active};
}

async function prepareEdge(page,start,record){
 const acceptSetup=run.item===1||run.item===4;
 const since=Date.now(),done=new Set();
 let lastAction=since,previous='',reason='edge-not-ready';
 let retryLaunchAt=Infinity;
 const click=(x,y)=>page.mouse.click(x+64,y,{delay:75});
 while(Date.now()-since<40000){
   const ui=await page.evaluate(edgeControls,run.item===6?'media':acceptSetup).catch(()=>({unreadable:true}));
   if(ui?.terminal)throw Error(ui.terminal);
   if(ui?.active||ui?.welcome||ui?.firstRun!=null)retryLaunchAt=Infinity;
   if(acceptSetup&&(ui?.firstRun==='intro'||Number.isInteger(ui?.firstRun))){
     const key='first-run-'+ui.firstRun;
     if(previous===key)return {firstRun:ui.firstRun};
     previous=key;await pause(180);continue;
   }
   if(ui?.active&&ui.maximized)return {icon:ui.icon,maximized:true};
   if(Date.now()-lastAction<500){await pause(90);continue;}
   let action='';
   if(!ui)reason='edge-canvas';
   else if(ui.unreadable)reason='edge-controls-read';
   else if(ui.welcome&&acceptSetup)reason='edge-window-unrecognized';
   else if(ui.welcome)action='setup-'+ui.welcome;
   else if(ui.shortcut&&!done.has('launch')&&!done.has('desktop')&&!done.has('start'))action=ui.shortcut;
   else if(!ui.icon)reason='edge-icon-missing';
   else if(!ui.active&&!done.has('desktop')&&!done.has('start'))action='launch';
   else if(ui.maximize)action='maximize';
   else reason='edge-window-unrecognized';
   // Repeat a missed launch at most once, only on a stable inactive icon.
   const key=JSON.stringify([action,ui]);
   const retry=action==='launch'&&Date.now()>=retryLaunchAt&&Date.now()-since<40000;
   if(!action||previous!==key||(done.has(action)&&!retry)){
     if(action&&done.has(action))reason='edge-'+action+'-stalled';
     previous=key;await pause(220);continue;
   }
   record({step:'edge-prepare',action,ms:Date.now()-start});
   done.add(action);previous='';
   try{
     if(ui.welcome){
       if(ui.radio){
         if(!ui.declined){
           await click(156,ui.welcome==='import'?679:684);
           let confirmed=false;
           for(let n=0;n<15;n++){
             await pause(200);
             const next=await page.evaluate(edgeControls,run.item===6?'media':false);
             if(next?.terminal)throw Error(next.terminal);
             if(next?.welcome===ui.welcome&&next.declined){confirmed=true;break;}
           }
           if(!confirmed)throw Error('edge-setup-'+ui.welcome+'-unconfirmed');
         }
         await click(110,733);
       }else await click(145,740);
     }else if(action==='desktop'){
       await page.mouse.dblclick(ui.x+64,ui.y,{delay:60});
     }else if(action==='start'||action==='open-start'){
       await click(ui.x,ui.y);
     }else if(action==='launch'){
       await click(ui.icon,876);
       retryLaunchAt=(run.item===4||run.item===6)&&!retry?Date.now()+3000:Infinity;
     }
     else if(action==='maximize')await click(...ui.maximize);
   }catch(e){
     if(/^edge-(setup-[a-z]+-unconfirmed|session-ended|host-disconnected)$/.test(e.message))throw e;
     throw Error('edge-'+action+'-input');
   }
   lastAction=Date.now();await pause(ui.welcome?1250:500);
 }
 throw Error(reason);
}

// Items 1 and 4 also accept a verified Edge first-run window.
async function edge(page,start,baseline,save,record){
 const after=await prepareEdge(page,start,record);
 const elapsed=Date.now()-start;
 record({step:'response',endpoint:'edge-open',after,elapsed,mono:execution.instance.currentTestRunDuration-baseline});
 await save('edge-open');
 return elapsed;
}
