// Run the actual scenario02.js resize loop against a local canvas, without OCI.
import {browser} from 'k6/browser';
import {check} from 'k6';
export const options={
  scenarios:{local:{executor:'shared-iterations',maxDuration:'100s',options:{browser:{type:'chromium'}}}},
  thresholds:{checks:['rate==1']}
};
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
export default async function(){
  const context=await browser.newContext({viewport:null});
  try {
    const page=await context.newPage();
    await page.setContent('<title>Windows Desktop</title><canvas></canvas>');
    await page.evaluate(()=>{
      const canvas=document.querySelector('canvas');
      const fit=()=>{canvas.width=innerWidth;canvas.height=innerHeight};
      addEventListener('resize',fit);fit();
    });
    console.log('OBS '+JSON.stringify({stage:'window'}));
    await pause(2200);
    await resize(page,{stage:async()=>!page.isClosed()},event=>{
      if(event.step!=='frame')console.log('OBS '+JSON.stringify(event));
    });
  } finally {
    await context.close();
  }
}
