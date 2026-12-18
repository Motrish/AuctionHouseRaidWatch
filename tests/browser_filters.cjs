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
    const filterSizes=()=>page.locator('.compact-filters').evaluate(el=>{
      const category=el.querySelector('.filter-tile:not(.item-choice)'),
            item=el.querySelector('.item-choice:not([hidden])'),
            itemList=el.querySelector('.item-tiles');
      const measure=tile=>{const style=getComputedStyle(tile),icon=getComputedStyle(tile.querySelector('.wow-icon'));return {
        minHeight:style.minHeight,fontSize:style.fontSize,padding:style.padding,gap:style.gap,
        iconWidth:icon.width,iconHeight:icon.height,iconBasis:icon.flexBasis};};
      return {category:measure(category),item:measure(item),listMaxHeight:getComputedStyle(itemList).maxHeight};
    });
    await page.goto(base+'/items');
    const marketSizes=await filterSizes();
    assert.equal(marketSizes.category.iconWidth,'26px');
    assert.equal(marketSizes.item.iconWidth,'32px');
    assert.equal(marketSizes.listMaxHeight,'132px');
    assert.equal(await page.locator('.market-filters .item-tiles').evaluate(el=>el.scrollHeight>el.clientHeight),true,'large item list remains scrollable');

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
    assert.deepEqual(await filterSizes(),marketSizes,'market and dashboard use identical compact sizing');
    const initial=page.locator('[data-chart-item="13444"]');
    assert.equal(await page.locator('[data-chart-market]').innerText(),await initial.getAttribute('data-market'));
    assert.equal(await page.locator('[data-chart-market]').innerText(),'5g 00s 00c');
    assert.equal(await page.locator('[data-chart-craft]').innerText(),await initial.getAttribute('data-craft'));
    assert.equal(await page.locator('[data-chart-craft]').innerText(),'0g 75s 00c');
    assert.match(await page.locator('[data-chart-verdict]').innerText(),/4g 25s 00c günstiger/);
    await page.locator('[data-chart-category="Flasks"]').click();
    const flaskButtons=page.locator('[data-chart-item]:visible');assert(await flaskButtons.count()>0);
    assert.equal(await page.locator('[data-chart-item]:visible:not([data-category="Flasks"])').count(),0);
    const response=page.waitForResponse(r=>r.url().includes('/api/v1/items/13511/history?days=7')&&r.ok());
    await page.locator('[data-chart-item="13511"]').click();await response;
    assert.equal(await page.locator('[data-chart-item="13511"]').getAttribute('aria-pressed'),'true');
    assert.equal(await page.locator('[data-chart-item="13511"]').getAttribute('data-item-active'),'true');
    assert.equal(await page.locator('[data-chart-item="13510"]').getAttribute('data-item-active'),'false');
    for(const key of ['market','minimum','craft','verdict']){
      assert.equal(await page.locator('[data-chart-'+key+']').innerText(),await page.locator('[data-chart-item="13511"]').getAttribute('data-'+key));
    }
    assert.equal(await page.locator('[data-chart-market]').innerText(),'25g 00s 00c');
    await page.setViewportSize({width:390,height:844});await page.goto(base+'/items?category=Potions');
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
    const mobileMarketSizes=await filterSizes();
    await page.goto(base+'/');
    assert.deepEqual(await filterSizes(),mobileMarketSizes,'mobile market and dashboard filter sizing matches');
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
    assert.deepEqual(errors,[]);
    console.log('Icon filters, tooltip, chart selection and mobile bounds validated.');
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exit(1);});
