const {chromium}=require('playwright');
const assert=require('node:assert/strict');
// Contract fixture for the official widget. No CI dependency on external availability.
// Real Wowhead rendering is checked separately by the live probe.
const provider=`
window.WH={Types:{ITEM:3},dataEnv:{CLASSICPLUS:16},Tooltips:{
  getEntity(type,id,env,locale){return {data:env!==16||type!==3||id===13442||(id===13443&&locale===3)?{error:'not found'}:{name:'Wowhead fixture '+id,tooltip:'<b>fixture</b>'}}},
  replaceWithTooltip(target,type,id,env,locale){
    const data=this.getEntity(type,id,env,locale).data;if(data.error)return true;
    let isolated=false;try{parent.document.body}catch{isolated=true;}
    target.innerHTML='<div class="wowhead-tooltip" data-env="classicplus" data-visible="yes"><b>Wowhead fixture '+id+'</b><p>Locale '+locale+' / '+env+' / isolated '+isolated+'</p></div>';return true;
  }
}};`;
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1440,height:1000}});
  page.on('console',m=>{if(m.type()==='error'||m.type()==='warning')console.log('Browser:',m.text().slice(0,400))});
  page.on('pageerror',e=>console.log('Page error:',e.message));
  page.on('requestfailed',r=>console.log('Request failed:',r.url(),r.failure()?.errorText));
  await page.addInitScript(()=>window.addEventListener('message',e=>{if(e.data?.type==='raidwatch-wowhead')console.log('Frame message:',e.origin,JSON.stringify(e.data));}));
  const base=process.env.RAIDWATCH_BROWSER_URL||'http://127.0.0.1:8091';
  await page.route('https://wow.zamimg.com/js/tooltips.js',r=>r.fulfill({contentType:'text/javascript',body:provider}));
  const requests=[];page.on('request',r=>{if(r.url().includes('/tooltip/wowhead/'))requests.push(r.url())});
  await page.goto(base+'/items?category=Potions');
  assert.equal(requests.length,0,'no Wowhead lookup without user interaction');
  const item=id=>page.locator(`.item-tiles [data-wowhead-url="/tooltip/wowhead/${id}"]`);
  const live=page.locator('#item-tooltip.wowhead-live');const frame=page.frameLocator('iframe.wowhead-frame');
  await item(13444).hover();await live.waitFor({state:'visible',timeout:12000});
  assert.equal(await live.getAttribute('data-wowhead-locale'),'3');
  assert.match(await frame.locator('#wowhead-content').innerText(),/Locale 3 \/ 16 \/ isolated true/);
  assert.equal(await page.locator('iframe.wowhead-frame').getAttribute('sandbox'),'allow-scripts');
  assert.equal(await page.evaluate(()=>window.WH===undefined),true,'external code must not execute in parent');
  await page.keyboard.press('Escape');await live.waitFor({state:'hidden'});
  assert.equal(await page.locator('iframe.wowhead-frame').count(),0);
  await item(13443).hover();await live.waitFor({state:'visible'});assert.equal(await live.getAttribute('data-wowhead-locale'),'0');
  assert.match(await frame.locator('#wowhead-content').innerText(),/Locale 0 \/ 16/);
  await item(13442).hover();await page.locator('#item-tooltip:not(.wowhead-live)').waitFor({state:'visible'});
  assert.match(await page.locator('#item-tooltip').innerText(),/Item #13442/);
  await page.waitForTimeout(300);await page.locator('iframe.wowhead-frame').waitFor({state:"detached"});
  await item(13444).click();assert.equal(new URL(page.url()).searchParams.get('item'),'13444');assert.equal(await page.locator('tbody .item-link').count(),1);
  await page.goto(base+'/');await page.locator('[data-chart-item="13444"]').hover();await live.waitFor({state:'visible'});
  await page.keyboard.press('Escape');await live.waitFor({state:'hidden'});
  console.log('Wowhead primary, Forever/DE, EN fallback, local fallback, sandbox and native selection checked.');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exit(1)});
