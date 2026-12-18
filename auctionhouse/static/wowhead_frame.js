"use strict";
// Runs in an opaque-origin sandbox. The only messages are readiness, bounded size and locale.
const content=document.getElementById("wowhead-content");
const item=Number(content.dataset.itemId),preferred=Number(content.dataset.locale);
const notify=(data)=>window.parent.postMessage({type:"raidwatch-wowhead",...data},"*");
function start(){
  const api=window.WH?.Tooltips,type=window.WH?.Types?.ITEM,env=window.WH?.dataEnv?.CLASSICPLUS;
  if(!api?.replaceWithTooltip||!api.getEntity||type!==3||env!==16||!Number.isSafeInteger(item)||item<=0){notify({state:"unavailable"});return;}
  const locales=preferred===3?[3,0]:[0];
  function attempt(index){
    if(index>=locales.length){notify({state:"unavailable"});return;}
    const locale=locales[index],target=document.createElement("div");content.replaceChildren(target);
    // Explicit Forever environment and locale: never fall back to Retail or Classic.
    try{if(!api.replaceWithTooltip(target,type,item,env,locale)){attempt(index+1);return;}}catch{attempt(index+1);return;}
    let elapsed=0;
    function check(){
      let entity;
      try{entity=api.getEntity(type,item,env,locale);}catch{attempt(index+1);return;}
      const rendered=target.querySelector('.wowhead-tooltip[data-env="classicplus"][data-visible="yes"]');
      if(rendered&&typeof entity?.data?.tooltip==="string"&&entity.data.tooltip.trim()&&typeof entity.data.name==="string"&&!entity.data.error){
        const report=()=>{const height=Math.ceil(content.getBoundingClientRect().height);if(height>0)notify({state:"ready",height,locale});};
        // Wait for CSS layout and then keep dimensions up to date if the widget loads images.
        requestAnimationFrame(()=>requestAnimationFrame(report));
        new ResizeObserver(report).observe(content);
        return;
      }
      if(entity?.data?.error||elapsed>=3700){attempt(index+1);return;}
      elapsed+=100;setTimeout(check,100);
    }
    check();
  }
  attempt(0);
}
if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",start,{once:true});else start();
