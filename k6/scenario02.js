const selectedTest={item:2,exec:test02Resize.name};

export async function test02Resize(){
 await runSession({
   mode:'work',nativeWindow:true,
   async work({win,session,observe}){
     await resize(win,session,observe);
   }
 });
}

async function resize(page,session,record){
 if(!await session.stage('02-start'))throw Error('session unavailable');

 record({step:'native-ready'});
 const t=Date.now();let prev='',changes=0,last=0,saved=0;
 for(let n=0;n<900&&Date.now()-t<59000;n++){
    const event=await page.evaluate(()=>{
      const c=document.querySelector('canvas');
      if(!c)return null;
      const aux=document.createElement('canvas');aux.width=384;aux.height=216;
      const ctx=aux.getContext('2d');ctx.drawImage(c,0,0,384,216);
      return {geom:[innerWidth,innerHeight,c.width,c.height,c.clientWidth,c.clientHeight],jpg:aux.toDataURL('image/jpeg',.74).split(',')[1]};
    });
    if(event){
      const g=event.geom.join(',');
      if(g!==prev){prev=g;last=Date.now();changes++;}
      record({step:'frame',epoch:Date.now(),...event});
      if(Date.now()-last>1700&&saved!==changes){saved=changes;record({step:'geometry',size:event.geom});}
    }
    await pause(75);
 }
 check(await session.stage('02-end'),{'resize session retained':v=>v});
 if(changes<11)throw Error('geometry');
}
