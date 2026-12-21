async function verifyChzzkSource(page){
 // Fixed address strip of the approved public clip, 1440x900, Korean Edge 100%.
 const strip='300000000000000000120210003000000000300000000000000000000000000000000000001200030002100000000020120045004401530550355225300310061006144001000100032051011610011011161000011001000000100010001001000101100420001001510100010005165043004300520114401525261381007562846627551644305014166386715945855460066813665234466185016636661768581043315515581554165503302505530653164200430150454005100605150332505253002404143016061150050780006144268355295836004302604361615223144254405374643051410150614361545160340032051510510060525134261512542410503512606272173067423614464816606321604451271526051524105605351726313515240025042435153515451005016151051003030331436521532340240046230337646643154330224650320265130404613740302023400230303540353035242001201530153025125530200253002100';
 const score=await page.evaluate(template=>{
   const c=document.querySelector('canvas'),a=document.createElement('canvas');
   if(c?.width!==1376||c.height!==900||Math.round(c.getBoundingClientRect().x)!==64)return 0;
   a.width=127;a.height=6;
   const g=a.getContext('2d');
   g.drawImage(c,109,54,254,12,0,0,127,6);
   const data=g.getImageData(0,0,127,6).data;
   // Check the video number separately so the common domain cannot mask a mismatch.
   function match(start,end){
     let xy=0,x2=0,y2=0,x=0,y=0,n=0;
     for(let i=0;i<template.length;i++){
       if(i%127<start||i%127>=end)continue;
       const u=parseInt(template[i],16),v=255-data[4*i+1];
       x+=u;y+=v;xy+=u*v;x2+=u*u;y2+=v*v;n++;
     }
     return (xy-x*y/n)/Math.max(1,Math.sqrt((x2-x*x/n)*(y2-y*y/n)));
   }
   return Math.min(match(0,94),match(94,127));
 },strip);
 emit({stage:'chzzk-source',correlation:score});
 requireState(score>.80,'video-source');
}

// Exclude the progress bar, volume indicator, logo, pointer, chat and sidebar.
// A black window or a change in the PDF pane cannot count as video motion.
function bandwidthFrames(){
 const c=document.querySelector('canvas'),a=document.createElement('canvas');
 if(c?.width!==1376||c.height!==900||Math.round(c.getBoundingClientRect().x)!==64)return null;
 a.width=96;a.height=48;
 const g=a.getContext('2d');
 const tile=(x,y,w,h)=>{
   g.drawImage(c,x-64,y,w,h,0,0,96,48);
   const raw=g.getImageData(0,0,96,48).data;
   let v='';
   for(let i=0;i<raw.length;i+=4)v+=String.fromCharCode(32+Math.floor((raw[i]+2*raw[i+1]+raw[i+2])/16));
   return v;
 };
 return {player:tile(173,179,454,173),paper:tile(864,162,420,610)};
}
function bandwidthDelta(a,b){
 if(!a||a.length!==b.length)return 0;
 let changed=0;
 for(let i=0;i<a.length;i++)if(Math.abs(a.charCodeAt(i)-b.charCodeAt(i))>=3)changed++;
 return changed;
}

// Fixed 1440x900 split view. Match both the ad link and the enabled SKIP
// glyphs before clicking. For an unskippable ad, wait for the player itself.
function chzzkAd(){
 const c=document.querySelector('canvas'),a=document.createElement('canvas');
 if(c?.width!==1376||c.height!==900||Math.round(c.getBoundingClientRect().x)!==64)return null;
 a.width=120;a.height=20;
 const g=a.getContext('2d');
 function match(x,y,w,h,mask){
   g.drawImage(c,x-64,y,w,h,0,0,w,h);
   const d=g.getImageData(0,0,w,h).data,n=w*h;
   let ink=0,sum=0,total=0,sq=0;
   for(let i=0;i<n;i++){
     const on=(parseInt(mask[i>>2],16)>>(3-(i&3)))&1;
     const v=.299*d[4*i]+.587*d[4*i+1]+.114*d[4*i+2];
     ink+=on;sum+=v*on;total+=v;sq+=v*v;
   }
   return (sum-ink*total/n)/Math.max(1,Math.sqrt((ink-ink*ink/n)*(sq-total*total/n)));
 }
 const ad=match(499,164,120,18,'0000000000000000000000000000000000000000000000000000000000000010000000100080040000000400003f907fc00090608fe401010fc40000009000407c9090810401010044000008900040009108810401ff00440000091c00402891088104010100440000081000402b910881040101008400007fd00840289108828401010084000000100840289108828401ff010400000000088028909084440010020400000fe008807e906088240010040400001010080000900090140010180400001011fff0009000800407ffc00400000fe000000010008004000000040000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000');
 const skip=match(531,329,80,20,'00000000000000000000000000000000000000000000000000000000006001f0206081f8000c006007f820e081fe000e00600e0820c08107000f80600c0021808103000fc0600c0023008103000ff0600c0026008103000ffc6006002c008103000ffe6003803c008106000ffc6001e03c0081fc000ff06000702e0081f8000fe060001827008100000f8060001823808100000e0060001821808100000c0060081820c08100000000600ff0206081000000000007e0203081000000000000000000000000000000');
 return {ad:ad>.4,skip:skip>.52};
}
// Only recover the known split layout. A missing taskbar icon, a detached
// session or a different right pane must never receive blind clicks.
async function mediaEdge(page){
 if(page.isClosed?.())throw Error('edge-session-ended');
 const ui=await page.evaluate(edgeControls,'media');
 if(ui?.terminal)throw Error(ui.terminal);
 return ui;
}
async function mediaStage(page,s,name){
 if(await s.stage(name))return;
 await mediaEdge(page);
 throw Error('edge-session-unconfirmed');
}
// A repaint can briefly hide the folder. Never send input on a stale match.
async function waitTerms(page,retries=3,reason='edge-terms-link'){
 for(let i=0;i<=retries;i++){
   if(i)await pause(200);
   const ui=await mediaEdge(page);
   if((ui?.active||ui?.icon>0)&&(await page.evaluate(splitControls))?.folder)return ui;
 }
 throw Error(reason);
}
async function focusChzzk(page){
 const failure='edge-window-unrecognized';
 for(let step=0;step<3;step++){
   const ui=await waitTerms(page,3,failure);
   if(ui.active&&ui.maximized)return;
   // The taskbar can update before the caption. Never toggle an active window.
   if(ui.active){await pause(300);continue;}
   if(typeof page.bringToFront==='function')await page.bringToFront();
   // Try the address bar before the taskbar: clicking the file list alone
   // can leave the split window inactive after an ad opens.
   const [x,y]=[[1080,540],[575,60],[ui.icon+64,876]][step];
   await page.mouse.move(x,y);await pause(200);
   const check=await mediaEdge(page);
   if(check?.active)continue;
   // The same Edge swirl can move a pixel on hover. Reject another slot.
   requireState(check?.icon>0&&Math.abs(check.icon-ui.icon)<=2&&
     (await page.evaluate(splitControls))?.folder,failure);
   await page.mouse.click(x,y,{delay:90});
   emit({stage:'split-refocus',attempt:step+1});
   if(step===1){
     await pause(450);
     const focused=await waitTerms(page,3,failure);
     if(focused.active&&focused.maximized)await page.keyboard.press('Escape',{delay:80});
   }
   await pause(650);
 }
 const final=await waitTerms(page,3,failure);
 requireState(final.active&&final.maximized,failure);
}
async function waitChzzkContent(page,focus=null){
 let clear=0,clicks=0;
 for(let i=0;i<24;i++){
   const ui=await page.evaluate(chzzkAd);
   requireState(ui,'viewport');
   if(!ui.ad&&!ui.skip){
     if(++clear===2)return;
   }else{
     clear=0;
     if(ui.ad&&ui.skip&&(!focus||clicks<2)){
       if(focus)await focus(page);
       await page.mouse.move(570,339);await pause(200);
       const active=await page.evaluate(chzzkAd);
       if(active?.ad&&active.skip){
         await page.mouse.click(570,339,{delay:90});
         clicks++;
         emit({stage:'chzzk-skip'});
       }
       await page.mouse.move(724,767);
       await pause(focus?2200:1400);
     }
   }
   await pause(800);
 }
 throw Error('video-ad');
}

// Exclude only the spinner itself, retaining the face of a centered speaker.
async function chzzkMotion(page,phase){
 const frame=async()=>{
   const v=await page.evaluate(bandwidthFrames);
   requireState(v?.player?.length===96*48,'viewport');
   const a=v.player;
   let image='';
   for(let y=0;y<48;y++){
     const i=y*96;
     image+=y>=18&&y<38?a.slice(i,i+40)+a.slice(i+56,i+96):a.slice(i,i+96);
   }
   return image;
 };
 let prev=await frame(),hits=0;
 // Extend a quiet scene by two samples without moving the common capture time.
 for(let i=0;i<4||(i<6&&hits<2);i++){
   await pause(750);
   const next=await frame();
   if(bandwidthDelta(prev,next)>=12)hits++;
   prev=next;
 }
 const ui=await page.evaluate(chzzkAd);
 const content=!!ui&&!ui.ad&&!ui.skip;
 emit({stage:'chzzk-motion',phase,hits,content});
 requireState(content,'video-ad');
 return hits>=2;
}
async function startChzzk(page){
 const ready=async()=>{
   if(run.item===6)return focusChzzk(page);
   const ui=await page.evaluate(edgeControls);
   requireState(ui?.active&&ui.maximized&&(await page.evaluate(splitControls)).folder,'edge-window-unrecognized');
 };
 await ready();
 await waitChzzkContent(page,run.item===6?focusChzzk:null);
 if(run.item===6)await ready();
 await page.mouse.move(724,767);
 if(await chzzkMotion(page,'ready'))return;
 await ready();
 await page.mouse.move(386,265);await pause(210);
 await page.mouse.click(386,265,{delay:90});
 await page.mouse.move(724,767);
 await pause(3300);
 requireState(await chzzkMotion(page,'ready'),'video-not-playing');
}

function mediaCohort(){return run.cohort||run.users.map(u=>u.name);}
function playbackTimes(user){
 const users=mediaCohort(),slot=users.indexOf(user);
 requireState(slot>=0,'scope');
 // Fresh and resumed workers share the full selection and the same clock.
 const ahead=(Math.floor((users.length-1)/10)-Math.floor(slot/10))*10000;
 return {openAt:users.length>1?run.play-80000-ahead:0,startAt:run.play-18500-ahead};
}
async function waitForSelection(user){
 const slot=mediaCohort().indexOf(user);
 requireState(slot>=0&&mediaCohort().length===100&&!run.sample.length,'scope');
 await pause(slot*12);
 while(Date.now()<run.selectUntil+20000){
   emit({stage:'sample-poll'});
   const res=http.get('http://127.0.0.1:6767/',{timeout:'1s',redirects:0,tags:{phase:'selection'}});
   if(res.status===200&&res.body!=='wait'&&!res.body.startsWith('{')){
     const [launch,...slots]=res.body.split(',').map(Number);
     requireState(Number.isSafeInteger(launch)&&launch>=run.play+18000&&launch<=run.selectUntil+23000&&
       slots.length===3&&new Set(slots).size===3&&slots.every(v=>Number.isInteger(v)&&v>=0&&v<100),'scope');
     requireState(Date.now()<launch,'late');
     const selected=slots.includes(slot);
     emit({stage:'sample-received',selected,launch});
     return {selected,launch};
   }
   await pause(2000);
 }
 emit({stage:'sample-timeout'});
 throw Error('sample-timeout');
}

async function media(page,s,user,recordSelected){
 const c=run.media;
 requireState(c.split===true&&c.videoId==='https://chzzk.naver.com/video/16662781','scope');
 if(c.preflight){
   requireState(run.item===6&&run.users.length===1&&!run.extra&&!run.users[0].initial,'scope');
 }
 let selected=run.sample.includes(user),origin=run.play;
 const click=async point=>page.mouse.click(point[0],point[1],{delay:80});
 const healthy=async name=>{
   await mediaStage(page,s,name);
   const size=await page.evaluate(()=>{
     const canvas=document.querySelector('canvas');
     const box=canvas?.getBoundingClientRect();
     return !!box&&Math.abs(box.right-innerWidth)<2&&Math.abs(box.bottom-innerHeight)<2&&
       canvas.width===Math.round(box.width)&&canvas.height===Math.round(box.height);
   });
   requireState(size,'viewport');
 };
 const at=async(sec,name)=>{
   const target=origin+sec*1000;
   // Sample close to each capture, including both PDF pages.
   await delay(target-4400);
   requireState(await chzzkMotion(page,name),'video-stalled');
   await delay(target);
   await healthy(name);
   requireState(Math.abs(Date.now()-target)<3000,'late');
   await shot(page,name);
 };
 const turn=async n=>{
   const paper=await page.evaluate(splitPaper);
   requireState(paper,'cover');
   const corr=await page.evaluate(({paper,fingerprint})=>{
     const c=document.querySelector('canvas'),b=c.getBoundingClientRect();
     const [x,y,w,h]=paper;
     const a=document.createElement('canvas');a.width=32;a.height=44;
     const g=a.getContext('2d');g.imageSmoothingQuality='high';
     g.drawImage(c,x-b.left,y-b.top,w,h,0,0,32,44);
     const pixels=g.getImageData(0,0,32,44).data;
     const v=fingerprint.map((_,i)=>.299*pixels[4*i]+.587*pixels[4*i+1]+.114*pixels[4*i+2]);
     const mean=z=>z.reduce((a,b)=>a+b,0)/z.length;
     const p=mean(v),q=mean(fingerprint);
     let sum=0,l=0,r=0;
     for(let i=0;i<v.length;i++){
       const a=v[i]-p,b=fingerprint[i]-q;sum+=a*b;l+=a*a;r+=b*b;
     }
     return sum/Math.max(1,Math.sqrt(l*r));
   },{paper,fingerprint:c.fingerprint});
   emit({stage:'cover-check',correlation:corr});
   requireState(corr>=.8,'cover');
   // Only send digits after the expected cover was observed.
   await click(c.pageField);sleep(.4);
   const k=page.keyboard;
   for(const key of ['End','Backspace','Backspace','Backspace','Backspace',...String(n).split('').map(d=>'Digit'+d),'Enter'])
     await k.press(key,{delay:75});
   emit({stage:'pdf-jump',page:n});
   await pause(1800);await fitPaper(page);
 };
 if(c.preflight)return mediaPreflight(page,s,turn);
 const {openAt,startAt}=playbackTimes(user);
 if(openAt)await delay(openAt-40000);
 await healthy('before-video');
 await prepareSplit(page,s,openAt);
 await shot(page,'before-video');
 await waitChzzkContent(page,focusChzzk);
 await focusChzzk(page);
 if(mediaCohort().length===1){
   await page.mouse.move(335,325);await pause(550);await shot(page,'player-controls');
   await page.mouse.move(724,767);
 }
 await delay(startAt);
 await healthy('ready-for-play');
 await startChzzk(page);
 // Keep the common playback check and customer selection window unchanged.
 await delay(run.play-4800);
 requireState(await chzzkMotion(page,'play'),'video-not-playing');
 await delay(run.play);
 requireState(Date.now()-run.play<2000,'late');
 emit({stage:'play'});
 await page.mouse.move(...c.park);
 await at(8,'video');
 if(run.selectUntil){
   const choice=await waitForSelection(user);
   selected=choice.selected;
   origin=choice.launch-8000;
   run.end=choice.launch+45000;
   if(selected)recordSelected();
   await delay(choice.launch);
   await healthy('before-pdf');
   requireState(Date.now()-choice.launch<3000,'late');
 }
 // The random sample controls extra verification only. All 100 run the same workload.
 const workPdf=c.fullPdf===true||selected;
 if(workPdf){
   await openSplitPDF(page,c.shortcut,false);
   await fitSplitPDF(page);
 }
 await at(24,'cover');
 if(workPdf)await turn(500);
 await at(36,'p500');
 await at(44,'video-end');
}

// The one-desktop calibration and the 100 users share the same initial state.
async function prepareSplit(page,s,openAt=0){
 const current=async(splitStart=false)=>{
   await mediaStage(page,s,run.media.preflight?'media-preflight':'media-setup');
   for(let i=0;i<(splitStart?28:12);i++){
     const ui=await mediaEdge(page);
     if(ui?.active&&ui.maximized)return;
     // Windows can deactivate Edge while it opens the second pane. Retry only
     // with a recognized blank pane, and always verify focus before typing.
     if(splitStart&&[3,8,16].includes(i)&&ui?.icon&&!ui.active&&(await page.evaluate(splitControls)).blank){
       if(i===3){
         await press('Escape');await pause(650);
         await point(854,60);
       }else if(i===8){
         await point(ui.icon+64,876);
       }else{
         await press('Escape');await point(1080,240);
       }
       emit({stage:'split-refocus',attempt:i});
     }
     await pause(250);
   }
   await shot(page,'check-window');
   throw Error('edge-window-unrecognized');
 };
 const k=page.keyboard;
 const press=async key=>{await k.press(key,{delay:65});await pause(75);};
 const releaseControl=async()=>{
   // Make the remote session observe both edges, even if it retained a modifier on reconnect.
   for(const key of ['ControlLeft','ControlRight']){
     await k.down(key);await pause(125);await k.up(key);await pause(180);
   }
 };
 const chord=async(mod,key)=>{
   await k.down(mod);
   try{await pause(125);await press(key);}
   finally{await k.up(mod);await pause(250);}
 };
 const point=async(x,y)=>{
   await page.mouse.move(x,y);await pause(350);
   await page.mouse.click(x,y,{delay:100});await pause(450);
 };
 // Korean Windows 11 on this image asks about Sticky Keys on the fifth Shift.
 // Match the accessibility icon, link, dialog and both buttons before choosing No.
 const sticky=()=>page.evaluate(()=>{
   const c=document.querySelector('canvas');
   if(c?.width!==1376||c.height!==900||Math.round(c.getBoundingClientRect().x)!==64)return false;
   const a=document.createElement('canvas');a.width=1376;a.height=900;
   const g=a.getContext('2d');g.drawImage(c,0,0);
   function count(x,y,w,h,pred){
     const p=g.getImageData(x-64,y,w,h).data;let n=0;
     for(let i=0;i<p.length;i+=4)if(pred(p[i],p[i+1],p[i+2]))n++;
     return n;
   }
   const blue=(r,g,b)=>b-r>52&&b>125,dark=(r,g,b)=>Math.max(r,g,b)<160;
   return count(177,104,21,22,blue)>26&&count(210,225,323,21,blue)>170&&
     count(186,145,158,18,dark)>65&&count(456,267,79,25,dark)>40&&
     count(542,267,91,25,dark)>40&&count(179,255,260,42,(r,g,b)=>Math.min(r,g,b)>234)>10000;
 });
 const dismissSticky=(wait=0)=>dismissStickyPrompt(sticky,point,wait);
 const addressState=()=>page.evaluate(()=>{
   // Reject an unchanged short PDF address or a selected address before pressing Enter.
   const c=document.querySelector('canvas'),a=document.createElement('canvas');
   a.width=908;a.height=18;
   const g=a.getContext('2d');g.drawImage(c,106,51,a.width,18,0,0,a.width,18);
   const d=g.getImageData(0,0,a.width,18).data;
   let ink=0,blue=0,first=0,tail=0,overflow=0;
   for(let i=0;i<d.length;i+=4){
     if(Math.max(d[i],d[i+1],d[i+2])<175){
       const x=(i/4)%a.width;
       if(x>=325)overflow++;
       else if(x>=180)tail++;
       if(x>=280)ink++;
       else first++;
     }
     if(d[i+2]-d[i]>80)blue++;
   }
   return {ink,blue,first,tail,overflow};
 });
 const openVideo=async()=>{
   const url=run.media.videoId;
   await current();
   // On reconnect an already visible Edge can precede keyboard focus in the web client.
   await pause(1800);
   if(typeof page.bringToFront==='function')await page.bringToFront();
   await point(400,60);
   await page.evaluate(()=>{
     const a=document.activeElement;
     if(a&&['BUTTON','A'].includes(a.tagName))a.blur();
   });
   const keys={'/':'Slash','.':'Period'};
   for(let attempt=0;attempt<3;attempt++){
     await dismissSticky();
     await current();
     if(attempt===1)await releaseControl();
     if(attempt===2){
       const ui=await mediaEdge(page);
       if(ui?.icon&&ui.active)await point(ui.icon+64,876);
       await pause(1600);
       await prepareEdge(page,Date.now(),info=>emit({stage:'detail',...info}));
     }
     await point(400,60);
     await press('F4');await pause(550);
     if((await addressState()).blue<200)await chord('ControlLeft','KeyA');
     await press('Backspace');await pause(500);
     const cleared=await addressState();
     emit({stage:'address-state',attempt,phase:'clear',...cleared});
     if(cleared.ink+cleared.first>35||cleared.blue>200)continue;
     // Keep the last digit in place. Edge only autocompletes at the end of
     // the address, including when a Windows prompt briefly steals focus.
     await press('Digit'+url.slice(-1));await press('Delete');await press('Home');
     if(attempt===1)await k.type('https',{delay:145});
     else for(const ch of 'https')await press(ch);
     await pause(650);
     const prefix=await addressState();
     emit({stage:'address-state',attempt,phase:'prefix',...prefix});
     if(prefix.first<40){await shot(page,'video-prefix-'+attempt);continue;}
     for(const ch of url.slice(5,-1)){
       const key=keys[ch]||(/^[0-9]$/.test(ch)?'Digit'+ch:'Key'+ch.toUpperCase());
       if(ch===':'){
         await chord('ShiftLeft',ch);await pause(550);
         if(await dismissSticky(1250)){
           await current();await point(910,60);await press('End');await press('ArrowLeft');
         }
       }
       else await press(key);
     }
     await pause(900);
     // Navigation can autoplay. Gate Enter as well as the paused-player fallback.
     if(openAt)await delay(openAt);
     const typed=await addressState();
     emit({stage:'address-state',attempt,phase:'typed',...typed});
     if(await dismissSticky(typed.tail<=35?1250:0))continue;
     if(typed.first>160&&typed.tail>35&&typed.blue<200&&typed.overflow<10){
       await shot(page,'video-address');
       await current();
       await press('Enter');
       return;
     }
   }
   await shot(page,'video-input-failed');
   throw Error('edge-address-input');
 };
 await dismissSticky();
 await prepareEdge(page,Date.now(),info=>emit({stage:'detail',...info}));
 // Start a fresh tab so reconnecting to an old split pane does not replace one side.
 await point(420,60);
 await chord('ControlLeft','KeyT');await pause(1900);await current();
 await openVideo();
 await pause(7000);await current();await shot(page,'video-source');
 await verifyChzzkSource(page);
 await point(1348,60);await pause(1100);
 await point(1050,527);await pause(3200);await current(true);
 if(run.media.preflight)await shot(page,'split');
 // The right side opens on a blank Edge tab. Only list C:\BMT here.
 let folderReady=false;
 for(let attempt=0;attempt<2&&!folderReady;attempt++){
   await point(425,60);await press('F4');await pause(600);
   if((await addressState()).blue<200)await chord('ControlLeft','KeyA');
   await press('Backspace');await pause(600);
   const empty=await addressState();
   requireState(empty.ink+empty.first<=35&&empty.blue<=200,'edge-folder-focus');
   for(const ch of 'file:///c:/bmt/'){
     if(ch===':')await chord('ShiftLeft',ch);
     else await press(ch==='/'?'Slash':'Key'+ch.toUpperCase());
   }
   await pause(700);
   if(await dismissSticky())continue;
   const local=await addressState();
   folderReady=local.first>60&&local.ink<20&&local.blue<200;
 }
 requireState(folderReady,'edge-folder-input');
 if(run.media.preflight)await shot(page,'folder-input');
 await press('Enter');await pause(3500);await current();
 if(run.media.preflight)await shot(page,'folder-view');
 await waitTerms(page,10);
 await page.mouse.move(724,767);
}

function splitControls(){
 const c=document.querySelector('canvas');
 if(c?.width!==1376||c.height!==900||Math.round(c.getBoundingClientRect().x)!==64)return {};
 const a=document.createElement('canvas');a.width=c.width;a.height=c.height;
 const g=a.getContext('2d');g.drawImage(c,0,0);
 function count(x,y,w,h,test){
   const d=g.getImageData(x-64,y,w,h).data;let n=0;
   for(let i=0;i<d.length;i+=4)if(test(d[i],d[i+1],d[i+2]))n++;
   return n;
 }
 const ink=(r,g,b)=>Math.max(r,g,b)<145;
 const blue=(r,g,b)=>b>110&&b-r>85&&g<165;
 const white=(r,g,b)=>Math.min(r,g,b)>180;
 // Only inspect the right pane. The left can contain any CHZZK page theme.
 const blank=count(800,142,530,58,white)>29700&&count(865,223,180,34,ink)>90&&
   count(978,301,239,30,ink)>115&&count(791,363,171,28,ink)>60;
 const link=(r,g,b)=>b>85&&b-g>23&&g<166; // Both new and previously visited PDF links.
 const folder=count(762,106,230,40,ink)>1300&&count(783,244,101,16,link)>90&&
    count(783,174,124,16,blue)>50&&count(890,243,212,18,ink)>110;
 const total=count(1110,92,46,15,ink),field=count(1057,85,48,31,ink);
 // Edge's restore prompt can overlap both toolbar probes while the folder is still visible.
 const pdf=!folder&&total>45&&total<175&&field>6&&field<185;
 const selectedLink=count(762,106,230,40,ink)>1300&&count(765,234,114,7,ink)>130&&
    count(765,260,114,7,ink)>130&&count(848,239,31,25,(r,g,b)=>b-r>75&&b>135&&g<165)>220;
 return {folder,pdf,blank,selectedLink};
}

async function openSplitPDF(page,shortcut,pilot){
 const controls=()=>page.evaluate(splitControls);
 await waitTerms(page);
 // Focusing the file list itself can deactivate Edge on some VDIs. Focus
 // its address instead, find the local PDF and verify its outline before Enter.
 const key=async name=>{await page.keyboard.press(name,{delay:80});await pause(125);};
 await page.mouse.move(575,60);await pause(180);
 await page.mouse.click(575,60,{delay:120});await pause(450);
 await key('Escape');await pause(200);
 if((await mediaEdge(page))?.active&&(await controls()).folder){
   await page.keyboard.down('ControlLeft');
   try{await key('KeyF');}finally{await page.keyboard.up('ControlLeft');}
   await pause(475);
   for(const value of ['Period','KeyP','KeyD','KeyF'])await key(value);
   await pause(450);await key('Escape');await pause(400);
   const match=await controls();
   if(match.selectedLink&&(await mediaEdge(page))?.active){
     await key('Enter');emit({stage:pilot?'preflight-pdf-open':'pdf-launch',method:'find'});
     for(let j=0;j<15;j++){
       await pause(210);
       if((await controls()).pdf)return;
     }
     await mediaEdge(page);
     if(pilot)await shot(page,'after-pdf');
     throw Error('edge-pdf-viewer');
   }
 }
 const started=Date.now();
 for(let attempt=0;attempt<3;attempt++){
   const ui=await controls();
   if(ui.pdf)return;
   if(!ui.folder)break;
   const edge=await mediaEdge(page);
   if(edge?.icon&&!edge.active){
     await page.keyboard.press('Escape');await pause(300);
     await page.mouse.click(1080,340,{delay:100});await pause(300);
   }
   await page.mouse.move(...shortcut);await pause(280);
   if(!(await controls()).folder)break;
   await page.mouse.click(...shortcut,{delay:105});
   emit({stage:attempt?'folder-retry':pilot?'preflight-pdf-open':'pdf-launch',attempt});
   for(let j=0;j<6;j++){
     await pause(240);
     if((await controls()).pdf)return;
   }
   if(Date.now()-started>3700)break;
 }
 const deadline=started+(pilot?9000:5500);
 while(Date.now()<deadline){
   await pause(250);
   if((await controls()).pdf)return;
 }
 await mediaEdge(page);
 if(pilot)await shot(page,'after-pdf');
 throw Error('edge-pdf-viewer');
}
async function fitSplitPDF(page){
 const ui=await page.evaluate(splitControls);
 requireState(ui.pdf,'edge-pdf-viewer');
 const click=async(x,y)=>{await page.mouse.move(x,y);await pause(200);await page.mouse.click(x,y,{delay:100});await pause(300);};
 await click(1081,101);
 for(const key of ['End','Backspace','Backspace','Backspace','Backspace','Digit1','Enter'])await page.keyboard.press(key,{delay:80});
 await pause(650);
 await fitPaper(page);
}
function splitPaper(){
 const c=document.querySelector('canvas'),a=document.createElement('canvas');
 if(c?.width!==1376||c.height!==900)return null;
 a.width=c.width;a.height=c.height;
 const g=a.getContext('2d');g.drawImage(c,0,0);
 const p=g.getImageData(780-64,121,620,728).data;
 const white=(x,y)=>{
   const i=4*(620*y+x);
   return Math.min(p[i],p[i+1],p[i+2])>244;
 };
 let left=0,right=620;
 while(left<620&&!white(left,24))left++;
 while(right>left&&!white(right-1,24))right--;
 if(right-left<475||right-left>529||Math.abs(left+right-617)>10)return null;
 const margin=y=>{
   let n=0;for(let x=left+7;x<left+16;x++)if(white(x,y))n++;
   return n>=6;
 };
 let top=0;while(top<=12&&!margin(top))top++;
 let end=top;while(end<728&&margin(end))end++;
 if(top>12||end===728||end-top<668||end-top>721)return null;
 return [780+left,121+top,right-left,end-top];
}
async function fitPaper(page){
 const click=async(x,y)=>{await page.mouse.move(x,y);await pause(200);await page.mouse.click(x,y,{delay:100});await pause(300);};
 // Edge toggles fit width and fit page. Check the white paper bounds
 // rather than assuming the persisted zoom mode across reconnects.
 for(let attempt=0;attempt<2;attempt++){
   if(await page.evaluate(splitPaper))break;
   await click(1032,100);await pause(650);
 }
 await page.mouse.move(724,767);
}
async function mediaPreflight(page,s,turn){
 await prepareSplit(page,s);
 await page.mouse.move(724,767);
 await startChzzk(page);
 await pause(1200);
 requireState(await chzzkMotion(page,'play'),'video-not-playing');
 await shot(page,'video');
 await openSplitPDF(page,[830,251],true);
 await shot(page,'after-pdf');
 await fitSplitPDF(page);
 await pause(1400);await shot(page,'cover');
 requireState((await page.evaluate(splitControls)).pdf,'edge-pdf-viewer');
 await turn(500);
 await pause(2200);await shot(page,'p500');
 await pause(1900);
 requireState(await chzzkMotion(page,'video-end'),'video-stalled');
 await shot(page,'video-end');
}

async function dismissStickyPrompt(sticky,point,wait){
   const until=Date.now()+wait;
   for(;;){
     if(await sticky()){
       await point(586,279);
       for(let i=0;i<10;i++){
         await pause(200);
         if(!await sticky()){
           emit({stage:'sticky-declined'});
           return true;
         }
       }
       throw Error('edge-sticky');
     }
     if(Date.now()>=until)return false;
     await pause(200);
   }
}
