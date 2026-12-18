const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1440,height:1000}});
  const origin=process.env.RAIDWATCH_BROWSER_URL||'http://127.0.0.1:8091';
  page.on('console',message=>{if(message.type()==='error')console.log('Browser:',message.text().slice(0,300))});
  page.on('requestfailed',r=>console.log('Request failed:',r.url(),r.failure()?.errorText));
  for(const [id,name] of [[8846,/Gromsblut/i],[13444,/Erheblicher Manatrank/i],[250341,/Magierblut/i]]){
   await page.goto(origin+'/items?q='+id);
   const item=page.locator('.item-tiles [data-wowhead-url="/tooltip/wowhead/'+id+'"]');
   await item.hover();
   const live=page.locator('body > iframe.wowhead-frame.is-ready');await live.waitFor({state:'visible',timeout:12000});
   assert.equal(await live.getAttribute('data-wowhead-locale'),'3');
   assert.equal(await page.locator('#item-tooltip').isVisible(),false);
   const inner=page.frameLocator('iframe.wowhead-frame');
   const native=inner.locator('.wowhead-tooltip[data-env="classicplus"][data-visible="yes"]');
   assert.match(await native.innerText(),name);
   assert.match(await native.innerText(),/Benutzen|Benötigt|Stellt|Gegenstandsstufe/i);
   assert.equal(await inner.locator('#wowhead-content').getByText('Marktpreis:',{exact:false}).count(),0);
   // Measure both the visible native box and the iframe on the actual official renderer.
   const b=await live.boundingBox(),t=await native.boundingBox();
   assert(b&&t&&t.width>50&&t.height>30);
   assert(t.x>=b.x-1&&t.y>=b.y-1&&t.x+t.width<=b.x+b.width+1&&t.y+t.height<=b.y+b.height+1,'native tooltip must fit inside the transparent frame');
   assert(b.width-t.width<=52&&b.height-t.height<=10,'only native tooltip and its icon, no extra card');
   const tile=await item.boundingBox();
   const x=Math.floor(Math.max(0,Math.min(tile.x,b.x)-15)),y=Math.floor(Math.max(0,Math.min(tile.y,b.y)-15));
   const right=Math.min(1440,Math.ceil(Math.max(tile.x+tile.width,b.x+b.width)+15));
   const bottom=Math.min(1000,Math.ceil(Math.max(tile.y+tile.height,b.y+b.height)+15));
   fs.mkdirSync('tooltip-visuals',{recursive:true});
   const shot=await page.screenshot({path:'tooltip-visuals/'+id+'.jpg',type:'jpeg',quality:80,clip:{x,y,width:right-x,height:bottom-y}});
   // Small synthetic CI screenshot chunks also permit reviewing the real pixels via job logs.
   if(id===8846){const encoded=shot.toString('base64');for(let i=0;i<encoded.length;i+=1000)console.log('TOOLTIP_VISUAL '+encoded.slice(i,i+1000));}
   console.log('Verified official German standalone Forever tooltip for',id,JSON.stringify({frame:b,native:t}));
   await page.keyboard.press('Escape');
  }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exit(1)});
