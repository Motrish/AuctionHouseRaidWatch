const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});
 try {
   const page=await browser.newPage({viewport:{width:1440,height:1000}});
   const base=process.env.RAIDWATCH_BROWSER_URL||'http://127.0.0.1:8091';
   await page.goto(base+'/items?category=Food&item=18254');
   const tiles=page.locator('.market-filters');
   const images=tiles.locator('img');
   assert.equal(await images.count(),13,'9 category icons, bag reset and three actual food items');
   // Actual decoded images, not merely non-empty URLs or intercepted fixtures.
   await images.evaluateAll(imgs=>Promise.all(imgs.map(img=>img.decode())));
   assert.equal(await images.evaluateAll(imgs=>imgs.every(x=>x.naturalWidth>=40&&x.naturalHeight>=40&&!x.hidden)),true);
   const item=page.locator('.item-choice[data-item-active="true"]');
   assert.equal(await item.locator('img').getAttribute('src'),'https://wow.zamimg.com/images/wow/icons/large/inv_misc_food_63.jpg');
   assert.equal(await page.locator('.item-choice[data-item-active="false"] img').count(),2);
   fs.mkdirSync('icon-visuals',{recursive:true});
   const shot=await tiles.screenshot({path:'icon-visuals/food-selected.jpg',type:'jpeg',quality:78});
   // The synthetic CI screenshot can also be inspected through the job log.
   const encoded=shot.toString('base64');
   for(let i=0;i<encoded.length;i+=1000)console.log('ICON_VISUAL '+encoded.slice(i,i+1000));
   await page.getByRole('link',{name:'Alle Gegenstände',exact:true}).click();
   await page.locator('.market-filters img').evaluateAll(imgs=>Promise.all(imgs.map(img=>img.decode())));
   await page.locator('.market-filters').screenshot({path:'icon-visuals/food-all.jpg',type:'jpeg',quality:78});
   await page.goto(base+'/items');
   const compact=page.locator('.market-filters');
   // Decode only the images in scope of the visible scroll region; lazy images below it need not load yet.
   const visibleIcons=compact.locator('img');
   await visibleIcons.evaluateAll(imgs=>Promise.all(imgs.filter(img=>{
     const list=img.closest('.item-tiles'),r=img.getBoundingClientRect();
     return !list||r.top<list.getBoundingClientRect().bottom;
   }).map(img=>img.decode())));
   const allShot=await compact.screenshot({path:'icon-visuals/market-all-compact.jpg',type:'jpeg',quality:78});
   const allEncoded=allShot.toString('base64');
   for(let i=0;i<allEncoded.length;i+=1000)console.log('COMPACT_VISUAL '+allEncoded.slice(i,i+1000));
   await page.goto(base+'/');
   const dashboard=page.locator('.chart-filters');
   await dashboard.locator('img').evaluateAll(imgs=>Promise.all(imgs.filter(img=>{
     if(img.closest('[hidden]'))return false;
     const list=img.closest('.item-tiles');
     return !list||img.getBoundingClientRect().top<list.getBoundingClientRect().bottom;
   }).map(img=>img.decode())));
   await dashboard.screenshot({path:'icon-visuals/dashboard-filters-compact.jpg',type:'jpeg',quality:78});
   await page.locator('[data-chart-detail]:visible img').evaluateAll(imgs=>Promise.all(imgs.map(img=>img.decode())));
   const summary=await page.locator('.chart-summary').screenshot({path:'icon-visuals/dashboard-summary-real-icons.jpg',type:'jpeg',quality:82});
   const summaryEncoded=summary.toString('base64');
   for(let i=0;i<summaryEncoded.length;i+=1000)console.log('SUMMARY_VISUAL '+summaryEncoded.slice(i,i+1000));
   console.log('Verified actual Forever category and food icons decode with selected and unselected states; captured compact market and dashboard filters.');
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exit(1)});
