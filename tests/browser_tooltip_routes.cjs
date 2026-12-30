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
    async function check(selector,id,focus=false){
      const target=page.locator(selector).first();
      await target.waitFor({state:'visible'});
      if(focus) await target.focus(); else await target.hover();
      await tooltip.waitFor({state:'visible'});
      assert.match(await tooltip.innerText(),new RegExp('Item #'+id));
      assert.match(await tooltip.innerText(),new RegExp('Lokale Beschreibung '+id));
      assert.equal(await tooltip.locator('img').getAttribute('src'),'/assets/items/'+id);
      await page.keyboard.press('Escape');
      await tooltip.waitFor({state:'hidden'});
    }
    async function recipeCheck(selector,id,phrase,expectedIcon){
      const target=page.locator(selector).first();await target.hover();
      await tooltip.waitFor({state:'visible'});
      const text=await tooltip.innerText();
      assert.ok(text.includes('Rezept #'+id),text);
      assert.ok(text.includes(phrase),text);
      assert.equal(await tooltip.locator('img').getAttribute('src'),expectedIcon);
      await page.keyboard.press('Escape');
    }
    await page.goto(base+'/crafting?status=all');
    await check('a.item-link[href="/items/13444"]',13444);
    await recipeCheck('a.recipe-link[href*="/recipes/98765"]',98765,'Reagenzien:','/assets/items/13444');
    await recipeCheck('a.recipe-link[href*="/recipes/98766"]',98766,'+9 Willenskraft','/assets/recipes/98766');
    await page.goto(base+'/professions');
    await check('a.item-link[href="/items/13444"]',13444,true);
    await recipeCheck('a.recipe-link[href="/recipes/98765"]',98765,'Reagenzien:','/assets/items/13444');
    await recipeCheck('a.recipe-link[href="/recipes/98766"]',98766,'+9 Willenskraft','/assets/recipes/98766');
    await page.goto(base+'/recipes/98765');
    await check('a.item-link[href="/items/13463"]',13463);
    await recipeCheck('h1[data-item-tooltip]',98765,'Reagenzien:','/assets/items/13444');
    await page.goto(base+'/items/13463#reagent-for');
    await check('#reagent-for a.item-link[href="/items/13444"]',13444);
    await recipeCheck('#reagent-for a.recipe-link[href="/recipes/98766"]',98766,'+9 Willenskraft','/assets/recipes/98766');
    await page.evaluate(()=>localStorage.setItem('auctionhouse.watchlist.v2',JSON.stringify([{id:13444,name:'Erheblicher Manatrank',variant:'',limit:null}])));
    await page.goto(base+'/watchlist');
    await check('#watch-rows a.item-link',13444);
    await page.locator('#watch-refresh').click();
    await check('#watch-rows a.item-link',13444,true);
    assert.deepEqual(external,[]);
    console.log('Local tooltip hover/focus: crafting, professions, recipe materials, reagent use, watchlist and refresh');
  } finally {await browser.close();}
})().catch(err=>{console.error(err);process.exit(1)});
