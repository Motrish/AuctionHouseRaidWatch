const { chromium } = require('playwright');
const assert = require('node:assert/strict');
(async () => {
  const browser = await chromium.launch({channel:'chrome',headless:true});
  try {
    const page = await browser.newPage({viewport:{width:1440,height:1000}});
    await page.route("https://wow.zamimg.com/js/tooltips.js",route=>route.abort());
    await page.route("https://wow.zamimg.com/images/wow/icons/large/*.jpg",route=>route.fulfill({contentType:'image/png',body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/r1sAAAAASUVORK5CYII=','base64')}));
    const errors=[];page.on('pageerror',e=>errors.push(e.message));
    const base=process.env.RAIDWATCH_BROWSER_URL || 'http://127.0.0.1:8091';
    await page.goto(base+'/items');
    assert.equal(await page.locator('select').count(),0);
    const allCount=await page.locator('tbody tr .item-link').count();
    assert.equal(await page.locator('.item-choice img[src^="https://wow.zamimg.com/images/wow/icons/large/"]').count(),allCount);
    assert.equal(await page.locator('.filter-tiles[aria-label="Kategorien"] .filter-tile img').count(),9);
    assert.equal(await page.locator('.icon-fallback').count(),0);
    await page.getByRole('link',{name:'Buff-Food',exact:true}).click();
    const food=page.locator('.item-choice');
    assert.equal(await food.count(),3);
    assert.equal(await page.locator('.item-choice[data-item-active="false"]').count(),0);
    const target=food.filter({hasText:'Runn Tum'});
    await target.click();
    assert.equal(await page.locator('.item-choice[data-item-active="true"]').count(),1);
    assert.equal(await page.locator('.item-choice[data-item-active="false"]').count(),2);
    const states=await food.evaluateAll(els=>els.map(el=>{const s=getComputedStyle(el),i=getComputedStyle(el.querySelector('img'));return {active:el.dataset.itemActive,border:s.borderTopWidth,background:s.backgroundColor,filter:i.filter,opacity:i.opacity}}));
    for(const state of states){
      assert.equal(state.border,'0px');assert.equal(state.background,'rgba(0, 0, 0, 0)');
      assert.equal(state.filter,state.active==='true'?'none':'grayscale(1)');
      assert.equal(state.opacity,state.active==='true'?'1':'0.48');
    }
    await food.filter({hasText:'Gegrillter Kalmar'}).click();
    assert.equal(new URL(page.url()).searchParams.get('item'),'13928');
    await page.getByRole('link',{name:'Alle Gegenstände',exact:true}).click();
    assert.equal(await page.locator('.item-choice[data-item-active="true"]').count(),3);
    await page.getByRole('link',{name:'Tränke',exact:true}).click();
    const count=await page.locator('tbody tr .item-link').count();
    assert(count>1&&count<allCount);
    const mana=page.locator('.item-tiles').getByRole('link',{name:'Erheblicher Manatrank',exact:true});
    await mana.hover();await page.locator('#item-tooltip').waitFor({state:'visible'});
    assert.match(await page.locator('#item-tooltip').innerText(),/Item #13444/);
    await page.keyboard.press('Escape');await page.locator('#item-tooltip').waitFor({state:'hidden'});
    await mana.click();assert.equal(await page.locator('tbody tr .item-link').count(),1);
    assert.equal(new URL(page.url()).searchParams.get('item'),'13444');
    await page.getByRole('link',{name:'Alle Gegenstände',exact:true}).click();assert.equal(await page.locator('tbody tr .item-link').count(),count);
    await page.goto(base+'/');assert.equal(await page.locator('select').count(),0);
    await page.locator('[data-chart-category="Flasks"]').click();
    const flaskButtons=page.locator('[data-chart-item]:visible');assert(await flaskButtons.count()>0);
    assert.equal(await page.locator('[data-chart-item]:visible:not([data-category="Flasks"])').count(),0);
    const response=page.waitForResponse(r=>r.url().includes('/api/v1/items/13511/history?days=7')&&r.ok());
    await page.locator('[data-chart-item="13511"]').click();await response;
    assert.equal(await page.locator('[data-chart-item="13511"]').getAttribute('aria-pressed'),'true');
    assert.equal(await page.locator('[data-chart-item="13511"]').getAttribute('data-item-active'),'true');
    assert.equal(await page.locator('[data-chart-item="13510"]').getAttribute('data-item-active'),'false');
    await page.setViewportSize({width:390,height:844});await page.goto(base+'/items?category=Potions');
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
    assert.deepEqual(errors,[]);
    console.log('Icon filters, tooltip, chart selection and mobile bounds validated.');
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exit(1);});
