const { chromium } = require('playwright');
const assert = require('node:assert/strict');
(async () => {
  const browser = await chromium.launch({channel:'chrome',headless:true});
  try {
    const page = await browser.newPage({viewport:{width:1440,height:1000}});
    await page.route("https://wow.zamimg.com/js/tooltips.js",route=>route.abort());
    const errors=[];page.on('pageerror',e=>errors.push(e.message));
    const base=process.env.RAIDWATCH_BROWSER_URL || 'http://127.0.0.1:8091';
    await page.goto(base+'/items');
    assert.equal(await page.locator('select').count(),0);
    const allCount=await page.locator('tbody tr .item-link').count();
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
    await page.setViewportSize({width:390,height:844});await page.goto(base+'/items?category=Potions');
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
    assert.deepEqual(errors,[]);
    console.log('Icon filters, tooltip, chart selection and mobile bounds validated.');
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exit(1);});
