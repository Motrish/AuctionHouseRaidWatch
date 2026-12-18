const {chromium}=require('playwright');
const assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1440,height:1000}});
  const origin=process.env.RAIDWATCH_BROWSER_URL||'http://127.0.0.1:8091';
  page.on('console',message=>{if(message.type()==='error')console.log('Browser:',message.text().slice(0,300))});
  page.on('requestfailed',r=>console.log('Request failed:',r.url(),r.failure()?.errorText));
  for(const id of [13444,250341]){
   await page.goto(origin+'/items?q='+id);
   await page.locator('.item-tiles [data-wowhead-url="/tooltip/wowhead/'+id+'"]').hover();
   const live=page.locator('#item-tooltip.wowhead-live');await live.waitFor({state:'visible',timeout:12000});
   assert.equal(await live.getAttribute('data-wowhead-locale'),'3');
   const text=await page.frameLocator('iframe.wowhead-frame').locator('#wowhead-content').innerText();
   assert.match(text,id===13444?/Erheblicher Manatrank/i:/Magierblut/i);
   assert.match(text,/Benutzen|Benötigt|Stellt|Gegenstandsstufe/i);
   console.log('Verified official German Forever tooltip for',id);
   await page.keyboard.press('Escape');
  }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exit(1)});
