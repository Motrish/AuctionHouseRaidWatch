const {chromium}=require('playwright');
const assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});
 try {
   const page=await browser.newPage({viewport:{width:1440,height:1000}});
   const base=process.env.RAIDWATCH_BROWSER_URL||'http://127.0.0.1:8091';
   const external=[];
   await page.route('**/*',r=>{
     if(new URL(r.request().url()).origin!==new URL(base).origin){external.push(r.request().url());return r.abort();}
     return r.continue();
   });
   await page.goto(base+'/items?category=Potions');
   const item=page.locator('.item-tiles [data-item-tooltip]').filter({hasText:'Erheblicher Manatrank'});
   await item.hover();
   const tooltip=page.locator('#item-tooltip');
   await tooltip.waitFor({state:'visible'});
   assert.match(await tooltip.innerText(),/Item #13444/);
   assert.equal(await page.locator('iframe').count(),0);
   assert.equal(await item.locator('img').getAttribute('src'),'/assets/items/13444');
   await item.locator('img').evaluate(i=>i.decode());
   await page.keyboard.press('Escape');
   await tooltip.waitFor({state:'hidden'});
   await page.goto(base+'/');
   await page.locator('[data-chart-item="13444"]').hover();
   await tooltip.waitFor({state:'visible'});
   assert.match(await tooltip.innerText(),/Item #13444/);
   await page.goto(base+'/items/13444');
   assert.equal(await page.locator('#acquisition a').first().getAttribute('href'),'https://www.wowhead.com/forever/de/item=13444');
   assert.match(await page.locator('#reagent-for h2').innerText(),/Reagenz für/);
   assert.deepEqual(external,[],'no third-party requests, including on tooltip hover');
   console.log('Same-origin assets, local hover/focus tooltip and no cross-site loading verified');
 } finally {await browser.close();}
})().catch(err=>{console.error(err);process.exit(1)});
