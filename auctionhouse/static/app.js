"use strict";
const root=document.documentElement;
try {const mode=localStorage.getItem("raidwatch-theme"); if(mode==="light")root.dataset.theme=mode;}catch{}
document.getElementById("theme")?.addEventListener("click",()=>{root.dataset.theme=root.dataset.theme==="light"?"dark":"light";try{localStorage.setItem("raidwatch-theme",root.dataset.theme);}catch{}window.dispatchEvent(new Event("resize"));});
const canvas=document.querySelector("[data-chart]");
if(canvas){
  const ctx=canvas.getContext("2d"),status=document.querySelector("[data-chart-status]");
  let points=[],days=7,item=Number(canvas.dataset.item),requestId=0;
  let events=[];try{events=JSON.parse(canvas.dataset.events||"[]").map(v=>new Date(v).getTime());}catch{}
  const colors=()=>getComputedStyle(root);
  function draw(){
    const css=colors(), rect=canvas.getBoundingClientRect(),dpr=window.devicePixelRatio||1;
    let w=Math.max(1,rect.width),h=Math.max(1,rect.height);canvas.width=w*dpr;canvas.height=h*dpr;ctx.scale(dpr,dpr);
    ctx.clearRect(0,0,w,h);ctx.font="12px system-ui";ctx.fillStyle=css.getPropertyValue("--muted");
    const values=points.flatMap(p=>[p.market,p.minimum]).filter(v=>v!==null&&Number.isFinite(v));
    if(!values.length){ctx.textAlign="center";ctx.fillText("Noch keine Preishistorie",w/2,h/2);return;}
    const left=65,right=w-15,top=18,bottom=h-32, max=Math.max(...values)*1.1||1, min=0;
    const start=new Date(points[0].at).getTime(),end=new Date(points[points.length-1].at).getTime();
    const x=t=>left+(right-left)*(t-start)/Math.max(1,end-start), y=v=>bottom-(bottom-top)*(v-min)/(max-min);
    ctx.textAlign="right";
    for(let i=0;i<=4;i++){const price=max*i/4,yy=y(price);ctx.strokeStyle=css.getPropertyValue("--line");ctx.beginPath();ctx.moveTo(left,yy);ctx.lineTo(right,yy);ctx.stroke();ctx.fillText((price/10000).toFixed(price<10000?2:1)+"g",left-8,yy+4);}
    ctx.textAlign="left";ctx.fillText(new Date(start).toLocaleDateString("de-DE"),left,bottom+20);ctx.textAlign="right";ctx.fillText(new Date(end).toLocaleDateString("de-DE"),right,bottom+20);
    ctx.setLineDash([4,4]);ctx.strokeStyle=css.getPropertyValue("--muted");for(const t of events){if(t>=start&&t<=end){ctx.beginPath();ctx.moveTo(x(t),top);ctx.lineTo(x(t),bottom);ctx.stroke();}}ctx.setLineDash([]);
    for(const [key,color] of [["market","--gold"],["minimum","--blue"]]){ctx.strokeStyle=css.getPropertyValue(color);ctx.fillStyle=ctx.strokeStyle;ctx.lineWidth=2;ctx.beginPath();let active=false,last=null;
      for(const p of points){const v=p[key],t=new Date(p.at).getTime();if(v===null||!Number.isFinite(v)){active=false;last=null;continue;}const px=x(t),py=y(v);
        if(!active||last!==null&&t-last>(days<=7?2:days<=90?8:72)*3600000){ctx.moveTo(px,py);}else{ctx.lineTo(px,py);}active=true;last=t;}ctx.stroke();
      if(points.length===1&&points[0][key]!==null){ctx.beginPath();ctx.arc(left,y(points[0][key]),3,0,Math.PI*2);ctx.fill();}
    }
  }
  async function load(){const id=++requestId;status.textContent="Lade Preisverlauf …";try{const result=await fetch("/api/v1/items/"+item+"/history?days="+days);if(!result.ok)throw Error();const json=await result.json();if(id!==requestId)return;points=json.points;status.textContent=points.length?points.length+" Zeitpunkte · Preise in Gold · Angebotsdaten, keine Verkäufe":"Keine historischen Beobachtungen.";}catch{if(id!==requestId)return;points=[];status.textContent="Preisdaten momentan nicht verfügbar.";}draw();}
  document.querySelectorAll("[data-days]").forEach(b=>b.addEventListener("click",()=>{days=Number(b.dataset.days);document.querySelectorAll("[data-days]").forEach(x=>x.classList.toggle("active",x===b));load();}));
  const picker=document.querySelector("[data-chart-picker]");
  if(picker){
    const categories=[...picker.querySelectorAll("[data-chart-category]")], choices=[...picker.querySelectorAll("[data-chart-item]")];
    const details=[...document.querySelectorAll("[data-chart-detail]")];
    const craftNote=document.querySelector("[data-chart-craft-note]");
    function choose(b,refresh=true){
      if(!b)return;
      item=Number(b.dataset.chartItem);
      choices.forEach(x=>{x.setAttribute("aria-pressed",String(x===b));x.dataset.itemActive=String(x===b);});
      details.forEach(x=>{x.hidden=Number(x.dataset.chartDetail)!==item;});
      const selectedDetail=details.find(x=>!x.hidden);
      if(craftNote)craftNote.hidden=!selectedDetail?.querySelector("[data-chart-recipe]");
      for(const key of ["market","minimum","craft","verdict"]){
        const el=document.querySelector("[data-chart-"+key+"]");
        if(el)el.textContent=b.dataset[key]||(key==="verdict"?"":"—");
      }
      if(refresh)load();
    }
    categories.forEach(b=>b.addEventListener("click",()=>{const category=b.dataset.chartCategory;categories.forEach(x=>x.setAttribute("aria-pressed",String(x===b)));choices.forEach(x=>x.hidden=Boolean(category)&&x.dataset.category!==category);const visible=choices.filter(x=>!x.hidden);if(!visible.some(x=>Number(x.dataset.chartItem)===item))choose(visible[0]);}));
    choices.forEach(b=>b.addEventListener("click",()=>choose(b)));
    choose(choices.find(b=>Number(b.dataset.chartItem)===item)||choices.find(b=>!b.hidden),false);
  }
  window.addEventListener("resize",draw);load();
}
const analyze=document.getElementById("analyze");
if(analyze){const status=document.getElementById("analysis-status");const queue=async()=>{analyze.disabled=true;try{const r=await fetch("/api/v1/items/"+Number(analyze.dataset.item)+"/analysis",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});if(!r.ok)throw Error();status.textContent="Analyse eingeplant. Ergebnisse werden nach Verarbeitung beim Neuladen angezeigt.";}catch{status.textContent="Analyse nicht verfügbar.";analyze.disabled=false;}};analyze.addEventListener("click",queue);queue();}

// Accessible hover/focus tooltips stay above scroll containers; all upstream text is inserted as text.
function prepareIcon(img){
  const fallback=()=>{
    const alternative=img.dataset.fallbackSrc;
    if(alternative){delete img.dataset.fallbackSrc;img.src=alternative;return;}
    img.hidden=true;
  };
  img.addEventListener("error",fallback);
  if(img.complete&&!img.naturalWidth&&!img.hidden)fallback();
}
document.querySelectorAll(".wow-icon img").forEach(prepareIcon);
const tooltip=document.createElement("div");tooltip.className="item-tooltip";tooltip.id="item-tooltip";tooltip.setAttribute("role","tooltip");tooltip.hidden=true;document.body.append(tooltip);
let tooltipTarget=null,whFrame=null,whDelay=null,whTimeout=null;
function clearWowhead(){clearTimeout(whDelay);clearTimeout(whTimeout);whFrame?.remove();whFrame=null;}
function hideTooltip(){clearWowhead();tooltipTarget?.removeAttribute("aria-describedby");tooltipTarget=null;tooltip.hidden=true;}
function showLocalTooltip(){
  clearWowhead();
  if(!tooltipTarget)return;
  tooltip.hidden=false;positionTooltip();
}
function loadWowhead(target){
  if(!target.dataset.wowheadUrl){showLocalTooltip();return;}
  whDelay=setTimeout(()=>{
    if(tooltipTarget!==target)return;
    const frame=document.createElement("iframe");frame.className="wowhead-frame";
    frame.setAttribute("sandbox","allow-scripts");frame.setAttribute("referrerpolicy","no-referrer");
    frame.setAttribute("aria-hidden","true");frame.tabIndex=-1;frame.title="Wowhead Forever";
    // Independent floating surface: the provider is never inside the fallback card.
    frame.src=target.dataset.wowheadUrl;whFrame=frame;document.body.append(frame);
    whTimeout=setTimeout(showLocalTooltip,10000);
  },160);
}
window.addEventListener("message",event=>{
  const data=event.data;
  // Opaque origin + exact active WindowProxy. No HTML, URLs, API calls or credentials cross this boundary.
  if(!whFrame||event.source!==whFrame.contentWindow||event.origin!=="null"||data?.type!=="raidwatch-wowhead")return;
  if(data.state==="unavailable"){showLocalTooltip();return;}
  if(data.state!=="ready"||!Number.isFinite(data.width)||data.width<1||data.width>1600||!Number.isFinite(data.height)||data.height<1||data.height>1600||![0,3].includes(data.locale))return;
  clearTimeout(whTimeout);
  whFrame.style.width=Math.ceil(Math.min(data.width,window.innerWidth-20))+"px";
  whFrame.style.height=Math.ceil(Math.min(data.height,window.innerHeight-20))+"px";
  tooltip.hidden=true;whFrame.classList.add("is-ready");whFrame.dataset.wowheadLocale=String(data.locale);positionTooltip();
});
function showTooltip(target){
  let data;try{data=JSON.parse(target.dataset.itemTooltip);}catch{return;}
  if(tooltipTarget===target)return;
  hideTooltip();tooltipTarget=target;tooltip.replaceChildren();
  const fallback=document.createElement("div");fallback.className="local-tooltip-content";tooltip.append(fallback);
  const heading=document.createElement("div");heading.className="tooltip-heading";const icon=target.querySelector(".wow-icon")?.cloneNode(true);if(icon){icon.querySelectorAll("img").forEach(prepareIcon);heading.append(icon);}
  const name=document.createElement("strong");name.textContent=data.name;heading.append(name);fallback.append(heading);
  const add=(value,cls)=>{if(!value)return;const p=document.createElement("p");if(cls)p.className=cls;p.textContent=value;(cls==="tooltip-price"?tooltip:fallback).append(p);};
  add([data.quality,data.category,"Item #"+data.id].filter(Boolean).join(" · "),"tooltip-meta");
  if(Array.isArray(data.lines)&&data.lines.length)data.lines.forEach(line=>add(line));else add("Keine Spielbeschreibung verfügbar.","tooltip-meta");
  if(data.price&&data.price!=="—")add("Marktpreis: "+data.price,"tooltip-price");
  target.setAttribute("aria-describedby",tooltip.id);loadWowhead(target);
}
function positionTooltip(){
  if(!tooltipTarget)return;
  if(!tooltipTarget.getClientRects().length){hideTooltip();return;}
  const surface=whFrame?.classList.contains("is-ready")?whFrame:tooltip.hidden?null:tooltip;
  if(!surface)return;
  const r=tooltipTarget.getBoundingClientRect(),gap=9,margin=10,w=surface.offsetWidth,h=surface.offsetHeight;
  const left=r.left,below=r.bottom+gap,above=r.top-gap-h;
  surface.style.left=Math.max(margin,Math.min(left,window.innerWidth-w-margin))+"px";
  surface.style.top=Math.max(margin,Math.min(below+h<=window.innerHeight-margin?below:above,window.innerHeight-h-margin))+"px";
}
document.querySelectorAll("[data-item-tooltip]").forEach(el=>{el.addEventListener("pointerenter",e=>{if(e.pointerType!=="touch")showTooltip(el);});el.addEventListener("pointerleave",()=>{if(document.activeElement!==el&&tooltipTarget===el)hideTooltip();});el.addEventListener("focus",()=>showTooltip(el));el.addEventListener("blur",()=>{if(tooltipTarget===el)hideTooltip();});});
document.addEventListener("keydown",e=>{if(e.key==="Escape")hideTooltip();});window.addEventListener("scroll",hideTooltip,true);window.addEventListener("resize",positionTooltip);
