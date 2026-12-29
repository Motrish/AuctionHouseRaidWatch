const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const base = process.env.RAIDWATCH_BROWSER_URL || 'http://127.0.0.1:8091';
const fixture = process.env.AH_DESIGN_FIXTURE === '1';
const artifactPrefix = fixture ? 'fixture-nexus' : 'market-shell';
(async () => {
  const browser = await chromium.launch(process.env.AH_CHROMIUM_PATH
    ? {executablePath:process.env.AH_CHROMIUM_PATH,headless:true}
    : {channel:'chrome',headless:true});
  try {
    const page = await browser.newPage();
    await page.route('https://wow.zamimg.com/**',r=>r.request().resourceType()==='image'
      ? r.fulfill({contentType:'image/png',body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/r1sAAAAASUVORK5CYII=','base64')})
      : r.abort());
    const errors=[];page.on('pageerror',e=>errors.push(e.message));
    fs.mkdirSync('icon-visuals',{recursive:true});
    const views = fixture ? [['nexus','/items/20725','Auktionshaus']]
      : [['ah','/items','Auktionshaus'],['item','/items/13444','Auktionshaus'],['professions','/professions','Rezepte & Berufe']];
    for (const width of [390,1280,1920]) {
      await page.setViewportSize({width,height:width===390?844:1080});
      for (const [name,path,active] of views) {
        const response=await page.goto(base+path);
        assert.equal(response.status(),200,path);
        assert.equal(await page.locator('nav[aria-label="Hauptnavigation"] [aria-current="page"]').innerText(),active);
        assert.match(await page.locator('.market-scope').innerText(),/EU · PvE · Allianz/);
        assert.equal(await page.locator('main#content').count(),1);
        assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false,name+' '+width+'px');
        if(fixture) assert.match(await page.locator('h1').innerText(),/Nexuskristall/);
        // WCAG contrast of text colors against the actual surface tokens.
        const ratios=await page.evaluate(()=>{
          const style=getComputedStyle(document.documentElement);
          const rgb=k=>style.getPropertyValue(k).trim().match(/[0-9a-f]{2}/gi).map(x=>parseInt(x,16)/255);
          const lum=k=>rgb(k).map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4)
            .reduce((a,v,i)=>a+v*[.2126,.7152,.0722][i],0);
          return ['--text','--muted','--gold','--green','--red'].map(k=>{
            const values=[lum(k),lum('--panel')].sort((a,b)=>a-b);
            return (values[1]+.05)/(values[0]+.05);
          });
        });
        assert(ratios.every(x=>x>=4.5),'foreground contrast against panel: '+ratios);
        await page.screenshot({path:'icon-visuals/'+artifactPrefix+'-'+name+'-'+width+'.png',fullPage:false});
      }
    }
    if(!fixture) {
      await page.goto(base+'/items');
      await page.keyboard.press('Tab');
      assert.equal(await page.evaluate(()=>document.activeElement.className),'skip-link');
      await page.keyboard.press('Enter');
      assert.equal(await page.evaluate(()=>document.activeElement.id),'content');
      await page.locator('#global-item-search').fill('13444');
      await page.locator('#global-item-search').press('Enter');
      assert.equal(await page.locator('tbody .item-link').count(),1);
      assert.equal(await page.locator('tbody .item-link').getAttribute('href'),'/items/13444');
      await page.getByRole('navigation',{name:'Hauptnavigation'}).getByRole('link',{name:'Rezepte & Berufe'}).click();
      assert.match(await page.locator('.notice').filter({hasText:'Legacy-Katalog'}).innerText(),/Legacy-Katalog: 49/);
      await page.getByRole('link',{name:'Kochkunst (3)',exact:true}).click();
      assert.equal(await page.locator('tbody tr').count(),3);
      await page.getByRole('searchbox',{name:'Rezeptsuche'}).fill('zzzz-unbekannt');
      await page.getByRole('button',{name:'Filtern',exact:true}).click();
      assert.match(await page.locator('tbody').innerText(),/Keine passenden Rezepte/);
    }
    assert.deepEqual(errors,[]);
    console.log(artifactPrefix+': 390/1280/1920px, responsive navigation and contrast validated');
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exit(1);});
