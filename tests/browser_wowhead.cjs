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
    await page.route("https://wow.zamimg.com/images/wow/icons/large/*.jpg",route=>route.fulfill({contentType:'image/png',body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/r1sAAAAASUVORK5CYII=','base64')}));
  const requests=[];page.on('request',r=>{if(r.url().includes('/tooltip/wowhead/'))requests.push(r.url())});
  await page.goto(base+'/items?category=Potions');
  assert.equal(requests.length,0,'no Wowhead lookup without user interaction');
  const item=id=>page.locator(`.item-tiles [data-wowhead-url="/tooltip/wowhead/${id}"]`);
  const live=page.locator('body > iframe.wowhead-frame.is-ready');const frame=page.frameLocator('iframe.wowhead-frame');
  const local=page.locator('#item-tooltip');
  // Track every displayed state, including the waiting phase: never show both cards,
  // and do not flash the local card while a successful external tooltip loads.
  await page.evaluate(()=>{
    window.tooltipStates=[];
    new MutationObserver(()=>{
      const external=document.querySelector('iframe.wowhead-frame.is-ready');
      const fallback=document.querySelector('#item-tooltip:not([hidden])');
      window.tooltipStates.push({external:!!external,fallback:!!fallback});
    }).observe(document.body,{subtree:true,attributes:true,childList:true});
  });
  async function checkStandalone(){
    assert.equal(await local.isVisible(),false,'local card is completely hidden');
    assert.equal(await local.locator('iframe').count(),0,'no tooltip inside the local card');
    const style=await live.evaluate(el=>{const s=getComputedStyle(el),b=el.getBoundingClientRect();return {
      parent:el.parentElement.tagName,background:s.backgroundColor,border:s.borderTopWidth,padding:s.paddingTop,
      opacity:s.opacity,position:s.position,inside:b.left>=9&&b.top>=9&&b.right<=innerWidth-9&&b.bottom<=innerHeight-9,width:b.width,height:b.height};});
    assert.deepEqual({...style,width:undefined,height:undefined},{parent:'BODY',background:'rgba(0, 0, 0, 0)',border:'0px',padding:'0px',opacity:'1',position:'fixed',inside:true,width:undefined,height:undefined});
    const contents=await frame.locator('#wowhead-content').boundingBox();
    assert(contents&&Math.abs(contents.width-style.width)<=2&&Math.abs(contents.height-style.height)<=2,'frame matches native content');
  }
  await item(13444).hover();await live.waitFor({state:'visible',timeout:12000});
  assert.equal(await live.getAttribute('data-wowhead-locale'),'3');
  await checkStandalone();
  assert.equal(await page.evaluate(()=>window.tooltipStates.some(s=>s.fallback)),false,'no interim local card for a successful tooltip');
  assert.match(await frame.locator('#wowhead-content').innerText(),/Locale 3 \/ 16 \/ isolated true/);
  assert.equal(await page.locator('iframe.wowhead-frame').getAttribute('sandbox'),'allow-scripts');
  assert.equal(await page.evaluate(()=>window.WH===undefined),true,'external code must not execute in parent');
  await page.keyboard.press('Escape');await live.waitFor({state:'hidden'});
  assert.equal(await page.locator('iframe.wowhead-frame').count(),0);
  await item(13443).hover();await live.waitFor({state:'visible'});assert.equal(await live.getAttribute('data-wowhead-locale'),'0');
  assert.match(await frame.locator('#wowhead-content').innerText(),/Locale 0 \/ 16/);
  await checkStandalone();
  await item(13442).hover();await local.waitFor({state:'visible'});
  assert.match(await page.locator('#item-tooltip').innerText(),/Item #13442/);
  await page.locator('iframe.wowhead-frame').waitFor({state:"detached"});
  assert.equal(await page.evaluate(()=>window.tooltipStates.some(s=>s.fallback&&s.external)),false,'multiple tooltips are never displayed simultaneously');
  await item(13444).click();assert.equal(new URL(page.url()).searchParams.get('item'),'13444');assert.equal(await page.locator('tbody .item-link').count(),1);
  await page.goto(base+'/');await page.locator('[data-chart-item="13444"]').hover();await live.waitFor({state:'visible'});
  await checkStandalone();
  await page.keyboard.press('Escape');await live.waitFor({state:'hidden'});
  // Archived recipe material links must not appear in the active market.
  assert.equal(await page.locator('[data-chart-detail]:visible [data-material-id]').count(),0);
  const selectedItem=page.locator('[data-chart-detail]:visible .chart-selected-item a');
  await selectedItem.scrollIntoViewIfNeeded();
  await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  await selectedItem.hover();
  await live.waitFor({state:'visible',timeout:12000});
  assert.match(await frame.locator('#wowhead-content').innerText(),/Wowhead fixture 13444/);
  await checkStandalone();
  await page.keyboard.press('Escape');await live.waitFor({state:'hidden'});
  await page.setViewportSize({width:390,height:844});await page.goto(base+'/items?q=13444');
  await page.mouse.move(1,1);await item(13444).scrollIntoViewIfNeeded();
  // The app intentionally dismisses tooltips on scrolling. Let queued scroll events settle first.
  await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  await item(13444).hover();await live.waitFor({state:'visible',timeout:12000});await checkStandalone();
  await page.keyboard.press('Escape');await live.waitFor({state:'hidden'});
  console.log('Wowhead primary, Forever/DE, EN fallback, local fallback, sandbox and native selection checked.');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exit(1)});
