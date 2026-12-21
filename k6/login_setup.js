// Used only to initialize a replacement desktop, outside the measured run.
const selectedTest={item:1,exec:initializeReplacement.name};
export async function initializeReplacement(){
 await runSession({mode:'login',captureFailure:true,
   async work({win,start,baseline,save,observe}){
const page=win;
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
 
const click=async(x,y)=>{await page.mouse.move(x,y);await pause(185);await page.mouse.click(x,y,{delay:95});await pause(520);};
const note=(action)=>emit({stage:'prep',action});
const five=async()=>{
 for(let i=0;i<5;i++){
   await page.keyboard.down('ShiftLeft');await pause(95);await page.keyboard.up('ShiftLeft');await pause(135);
 }
 await pause(2050);
};
const inspect=async()=>page.evaluate(()=>{
 const c=document.querySelector('canvas');
 if(!c||c.width!==1376||c.height!==900||Math.round(c.getBoundingClientRect().x)!==64||!document.title.includes('Windows Desktop'))return {};
 const a=document.createElement('canvas');a.width=c.width;a.height=c.height;
 const g=a.getContext('2d');g.drawImage(c,0,0);
 function pix(x,y,w,h,blue=false){
    let n=0;const b=g.getImageData(x-64,y,w,h).data;
    for(let i=0;i<b.length;i+=4)if(blue?(b[i+2]-b[i]>65&&b[i+2]>105):Math.max(b[i],b[i+1],b[i+2])<155)n++;
    return n;
 }
 const match=(v,r,t)=>Math.abs(v-r)<t;
 const box=match(pix(1102,39,21,21),20,9);
 if(box&&match(pix(562,90,90,36),442,65)&&match(pix(497,240,46,20),118,30)&&
    match(pix(1081,248,12,20),20,11)&&match(pix(437,195,144,25),505,70)){
    return {state:'keyboard',off:pix(1029,249,16,16)>72&&pix(1025,243,44,27,true)<60};
 }
 if(box&&match(pix(691,91,90,35),508,65)&&match(pix(454,214,150,20),360,60)&&
   match(pix(454,234,180,17),359,70)&&match(pix(454,295,226,22),630,90)&&match(pix(125,46,24,22),18,10)){
    const blue=pix(1051,217,48,28,true),left=pix(1057,224,16,15);
    return {state:'detail',shortcut:blue>485?'on':blue<40&&left>70?'off':'unknown'};
 }
 return {};
});
const wait=async(fn,n=32)=>{
 for(let i=0;i<n;i++){
  if(await fn()){await pause(300);if(await fn())return true;}
  await pause(400);
 }
 return false;
};
const front=async()=>{
 const ui=await page.evaluate(edgeControls,true);
 return !!(ui?.active&&ui.maximized&&!ui.terminal);
};
await pause(1450);
let first=await inspect();
if(!first.state&&!(await sticky())){
 await edge(win,start,baseline,save,observe);
 await pause(2300);
 requireState(await front(),'edge-focus');
 await click(929,19);
 await five();
 if(!(await sticky())&&await front()){await pause(1500);await five();}
 if(await sticky()){await save('prompt');note('prompt');}
}
if(await sticky()){
 await click(270,234);
 requireState(await wait(async()=>(await inspect()).state==='keyboard'),'edge-keyboard-layout');
}
if((await inspect()).state==='keyboard'){
 const kb=await inspect();
 requireState(kb.off,'edge-keyboard-state');
 note('sticky-keys-off');
 await click(1087,257);
 requireState(await wait(async()=>(await inspect()).state==='detail'),'edge-detail-layout');
}
if((await inspect()).state==='detail'){
 let d=await inspect();
 requireState(d.shortcut!=='unknown','edge-toggle-detection');
 await save('before');
 if(d.shortcut==='on'){
   requireState((await inspect()).shortcut==='on','edge-shortcut-unstable');
   await click(1075,231);
   await page.mouse.move(850,165);await pause(1000);
   note('shortcut-changed');
 }
 requireState(await wait(async()=>{const q=await inspect();return q.shortcut==='off';},10),'edge-shortcut-unconfirmed');
 await save('disabled');
 note('shortcut-off');
 await click(136,57);
 requireState(await wait(async()=>{const q=await inspect();return q.state==='keyboard'&&q.off;},14),'edge-master-check');
 note('master-off-confirmed');
 await save('master-off');
 await click(1113,49);await pause(900);
}
requireState(!(await sticky()),'edge-prompt-still-open');
if(!(await front()))await prepareEdge(page,start,observe);
requireState(await front(),'edge-foreground');
await click(928,20);await pause(1200);
await five();
requireState(!(await sticky())&&await front(),'edge-five-shifts');
await pause(1100);
requireState(!(await sticky())&&await front(),'edge-final');
note('edge-maximized-five-shifts-clear');
   }
 });
}
