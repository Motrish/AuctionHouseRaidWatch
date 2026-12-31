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
    const tooltip=page.locator('#item-tooltip');
    async function checkColor(target,expected){
      const label=target.locator('.quality-name');
      const heading=tooltip.locator('.local-tooltip-content > .tooltip-heading strong');
      assert.ok((await label.getAttribute('class')).split(' ').includes('quality-'+expected));
      assert.ok((await heading.getAttribute('class')).split(' ').includes('quality-'+expected));
      assert.equal(await label.evaluate(e=>getComputedStyle(e).color),await heading.evaluate(e=>getComputedStyle(e).color));
    }
    async function check(selector,id,focus=false){
      const target=page.locator(selector).first();
      await target.waitFor({state:'visible'});
      if(focus) await target.focus(); else await target.hover();
      await tooltip.waitFor({state:'visible'});
      assert.match(await tooltip.innerText(),new RegExp('Item #'+id));
      assert.match(await tooltip.innerText(),new RegExp('Lokale Beschreibung '+id));
      assert.equal(await tooltip.locator('img').getAttribute('src'),'/assets/items/'+id);
      await checkColor(target,id===13463?'uncommon':'rare');
      await page.keyboard.press('Escape');
      await tooltip.waitFor({state:'hidden'});
    }
    async function recipeCheck(selector,id,phrase,expectedIcon){
      const target=page.locator(selector).first();await target.hover();
      await tooltip.waitFor({state:'visible'});
      const text=await tooltip.innerText();
      assert.ok(text.includes('Rezept #'+id),text);
      assert.ok(text.includes(phrase),text);
      assert.equal(await tooltip.locator('.local-tooltip-content > .tooltip-heading img').getAttribute('src'),expectedIcon);
      await checkColor(target,id===98765?'rare':'unknown');
      if(id===98765){
        assert.ok(text.includes('Ergebnisitem: Rare'),text);
        assert.equal(await tooltip.locator('.tooltip-result').count(),1);
        assert.equal(await tooltip.locator('.tooltip-result .tooltip-heading img').getAttribute('src'),'/assets/items/13444');
        assert.equal(await tooltip.locator('.tooltip-result .tooltip-heading strong.quality-rare').count(),1);
        assert.equal(await tooltip.locator('.tooltip-result .tooltip-heading').count(),1);
        assert.ok((await tooltip.locator('.tooltip-result').innerText()).includes('Lokale Beschreibung'));
        assert.notEqual(await tooltip.locator('.tooltip-result').evaluate(e=>getComputedStyle(e).borderTopStyle),'none');
      }else assert.equal(await tooltip.locator('.tooltip-result').count(),0);
      await page.keyboard.press('Escape');
    }
    await page.goto(base+'/crafting?status=all');
    // The full recipe tooltip, not a second output-item link, is the one
    // interactive name and icon in the crafting table.
    const craftLink=page.locator('a.recipe-link[href*="/recipes/98765"]');
    const craftCell=craftLink.locator('..');
    assert.equal(await craftCell.locator('[data-item-tooltip]').count(),1);
    assert.equal(await craftCell.locator('.wow-icon').count(),1);
    assert.equal(await craftCell.locator('a[href="/items/13444"]').count(),0);
    await recipeCheck('a.recipe-link[href*="/recipes/98765"]',98765,'Reagenzien:','/assets/items/13444');
    await recipeCheck('a.recipe-link[href*="/recipes/98766"]',98766,'+9 Willenskraft','/assets/recipes/98766');
    await page.locator('#theme').click();
    await recipeCheck('a.recipe-link[href*="/recipes/98765"]',98765,'Reagenzien:','/assets/items/13444');
    await page.locator('#theme').click();
    await page.goto(base+'/professions');
    await check('a.item-link[href="/items/13444"]',13444,true);
    await recipeCheck('a.recipe-link[href="/recipes/98765"]',98765,'Reagenzien:','/assets/items/13444');
    await recipeCheck('a.recipe-link[href="/recipes/98766"]',98766,'+9 Willenskraft','/assets/recipes/98766');
    await page.goto(base+'/recipes/98765');
    await check('a.item-link[href="/items/13463"]',13463);
    await recipeCheck('h1[data-item-tooltip]',98765,'Reagenzien:','/assets/items/13444');
    await page.goto(base+'/items/13444');
    await check('h1[data-item-tooltip]',13444,true);
    await page.goto(base+'/items/13463#reagent-for');
    await check('#reagent-for a.item-link[href="/items/13444"]',13444);
    await recipeCheck('#reagent-for a.recipe-link[href="/recipes/98766"]',98766,'+9 Willenskraft','/assets/recipes/98766');
    await page.evaluate(()=>localStorage.setItem('auctionhouse.watchlist.v2',JSON.stringify([{id:13444,name:'Erheblicher Manatrank',variant:'',limit:null}])));
    await page.goto(base+'/watchlist');
    await check('#watch-rows a.item-link',13444);
    await page.locator('#watch-refresh').click();
    await check('#watch-rows a.item-link',13444,true);
    // One deterministic local price-alert check: base vs variant, same
    // snapshot reload/dedupe, stale data and user-edited threshold.
    const variant='a'.repeat(64);
    let fresh=true;
    await page.route('**/api/v2/watchlist?*',r=>r.fulfill({json:{
      snapshot_id:123,fresh,items:[{item_id:13444,name_de:'Testitem',minimum:10,units:2,
        variants:[{variant_key:variant,minimum_unit_price:30,buyable_units:1}]}]
    }}));
    await page.evaluate(variant=>localStorage.setItem('auctionhouse.watchlist.v2',JSON.stringify([
      {id:13444,name:'Testitem',variant:'',limit:20,lastAlert:null},
      {id:13444,name:'Testitem',variant,limit:20,lastAlert:null}
    ])),variant);
    await page.reload();
    await page.getByText('1 neue Preisalarme.').waitFor();
    assert.equal(await page.locator('#watch-rows tr').count(),2);
    assert.equal(await page.getByText('Preisgrenze erreicht',{exact:true}).count(),1);
    await page.reload();
    await page.getByText('Aktueller Blizzard-Snapshot.').waitFor();
    fresh=false;
    await page.locator('#watch-refresh').click();
    await page.getByText('Keine frischen Daten: Preisalarme ausgesetzt.').waitFor();
    assert.equal(await page.getByText('Preisgrenze erreicht',{exact:true}).count(),0);
    assert.deepEqual(external,[]);
    console.log('Local tooltip hover/focus: crafting, professions, recipe materials, reagent use, watchlist and refresh');
  } finally {await browser.close();}
})().catch(err=>{console.error(err);process.exit(1)});
