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
if(analyze){const status=document.getElementById("analysis-status");const queue=async()=>{analyze.disabled=true;try{const r=await fetch("/api/v1/items/"+Number(analyze.dataset.item)+"/analysis",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});if(!r.ok)throw Error();status.textContent="Analyse eingeplant. Ergebnisse werden nach Verarbeitung beim Neuladen angezeigt.";}catch{status.textContent="Analyse nicht verfügbar.";analyze.disabled=false;}};analyze.addEventListener("click",queue);}

// Accessible hover/focus tooltips stay above scroll containers; all upstream text is inserted as text.
function prepareIcon(img){
  const fallback=()=>{
    const alternative=img.dataset.fallbackSrc;
    if(alternative){delete img.dataset.fallbackSrc;img.src=alternative;return;}
    if(img.src.includes("/static/recipe-generic.png")){img.hidden=true;return;}img.src="/static/recipe-generic.png";
  };
  img.addEventListener("error",fallback);
  if(img.complete&&!img.naturalWidth&&!img.hidden)fallback();
}
document.querySelectorAll(".wow-icon img").forEach(prepareIcon);
const tooltip=document.createElement("div");tooltip.className="item-tooltip";tooltip.id="item-tooltip";tooltip.setAttribute("role","tooltip");tooltip.hidden=true;document.body.append(tooltip);
let tooltipTarget=null,hideTimer=null;
function cancelHide(){clearTimeout(hideTimer);hideTimer=null;}
function scheduleHide(){cancelHide();hideTimer=setTimeout(hideTooltip,180);}
function hideTooltip(){cancelHide();tooltipTarget?.removeAttribute("aria-describedby");tooltipTarget=null;tooltip.hidden=true;}
function localItemIcon(id){
  const icon=document.createElement("span");icon.className="wow-icon";icon.setAttribute("aria-hidden","true");
  const img=document.createElement("img");img.src="/assets/items/"+id;img.alt="";img.width=56;img.height=56;img.decoding="async";img.referrerPolicy="no-referrer";
  prepareIcon(img);icon.append(img);return icon;
}
function applyQuality(node,quality){
  const valid=/^quality-(?:poor|common|uncommon|rare|epic|legendary|artifact|heirloom)$/;
  node.classList.add("quality-name",valid.test(quality||"")?quality:"quality-unknown");
}
function showTooltip(target){
  let data;try{data=JSON.parse(target.dataset.itemTooltip);}catch{return;}
  cancelHide();
  if(tooltipTarget===target||!Number.isInteger(data.id)||data.id<=0||data.id>2147483647)return;
  hideTooltip();tooltipTarget=target;tooltip.replaceChildren();
  const fallback=document.createElement("div");fallback.className="local-tooltip-content";tooltip.append(fallback);
  const heading=document.createElement("div");heading.className="tooltip-heading";const icon=target.querySelector(".wow-icon")?.cloneNode(true)||localItemIcon(data.id);icon.querySelectorAll("img").forEach(prepareIcon);heading.append(icon);
  const name=document.createElement("strong");name.textContent=data.name;applyQuality(name,data.quality_class);heading.append(name);fallback.append(heading);
  const add=(value,cls,parent=fallback)=>{if(!value)return;const p=document.createElement("p");if(cls)p.className=cls;p.textContent=value;(cls==="tooltip-price"?tooltip:parent).append(p);};
  const lineClass=line=>/^(?:\+|Benutzen:|Anlegen:|Use:|Equip:)/i.test(line)?"tooltip-effect":undefined;
  add([data.quality_source&&data.quality?data.quality_source+": "+data.quality:data.quality,data.category,(data.kind==="recipe"?"Rezept #":"Item #")+data.id].filter(Boolean).join(" · "),"tooltip-meta");
  const result=data.kind==="recipe"?data.result_item:null;
  function addResult(){
    if(!result||!Number.isInteger(result.id)||result.id<=0||result.id>2147483647)return;
    const frame=document.createElement("div");frame.className="tooltip-result";
    const caption=document.createElement("p");caption.className="tooltip-meta";caption.textContent="Ergebnisitem";frame.append(caption);
    const head=document.createElement("div");head.className="tooltip-heading";head.append(localItemIcon(result.id));
    const title=document.createElement("strong");title.textContent=result.name;applyQuality(title,result.quality_class);head.append(title);frame.append(head);
    if(Array.isArray(result.lines)&&result.lines.length)result.lines.forEach(line=>add(line,lineClass(line),frame));
    else add("Keine Spielbeschreibung verfügbar.","tooltip-meta",frame);
    fallback.append(frame);
  }
  const lines=Array.isArray(data.lines)?data.lines:[];
  const split=Math.min(lines.length,Math.max(0,Number.isInteger(data.result_after)?data.result_after:lines.length));
  lines.slice(0,split).forEach(line=>add(line,lineClass(line)));
  addResult();
  lines.slice(split).forEach(line=>add(line,lineClass(line)));
  if(!lines.length&&!result)add("Keine Spielbeschreibung verfügbar.","tooltip-meta");
  if(data.price&&data.price!=="—")add("Marktpreis: "+data.price,"tooltip-price");
  target.setAttribute("aria-describedby",tooltip.id);tooltip.hidden=false;positionTooltip();
}
function positionTooltip(){
  if(!tooltipTarget)return;
  if(!tooltipTarget.getClientRects().length){hideTooltip();return;}
  const surface=tooltip.hidden?null:tooltip;
  if(!surface)return;
  const r=tooltipTarget.getBoundingClientRect(),gap=9,margin=10,w=surface.offsetWidth,h=surface.offsetHeight;
  const left=r.left,below=r.bottom+gap,above=r.top-gap-h;
  surface.style.left=Math.max(margin,Math.min(left,window.innerWidth-w-margin))+"px";
  surface.style.top=Math.max(margin,Math.min(below+h<=window.innerHeight-margin?below:above,window.innerHeight-h-margin))+"px";
}
// Delegation also covers watchlist rows rendered or replaced after page load.
const tooltipElement=e=>e.target instanceof Element?e.target.closest("[data-item-tooltip]"):null;
const staysInside=(el,other)=>other instanceof Node&&el.contains(other);
document.addEventListener("pointerover",e=>{const el=tooltipElement(e);if(el&&e.pointerType!=="touch"&&!staysInside(el,e.relatedTarget))showTooltip(el);});
document.addEventListener("pointerout",e=>{const el=tooltipElement(e);if(el===tooltipTarget&&el&&!staysInside(el,e.relatedTarget)&&!el.contains(document.activeElement))scheduleHide();});
document.addEventListener("focusin",e=>{const el=tooltipElement(e);if(el)showTooltip(el);});
document.addEventListener("focusout",e=>{const el=tooltipElement(e);if(el===tooltipTarget&&el&&!staysInside(el,e.relatedTarget))hideTooltip();});
document.addEventListener("keydown",e=>{if(e.key==="Escape")hideTooltip();});tooltip.addEventListener("pointerenter",cancelHide);tooltip.addEventListener("pointerleave",()=>{if(!tooltipTarget?.contains(document.activeElement))scheduleHide();});window.addEventListener("scroll",e=>{if(e.target!==tooltip)hideTooltip();},true);window.addEventListener("resize",positionTooltip);

// Browser-local watchlist; no account, cookies, external delivery or server writes.
(() => {
  const key="auctionhouse.watchlist.v2";
  const load=()=>{try{const x=JSON.parse(localStorage.getItem(key)||"[]");return Array.isArray(x)?x.filter(r=>Number.isSafeInteger(r.id)&&r.id>0&&r.id<=2147483647).slice(0,60):[]}catch{return []}};
  const save=rows=>{try{localStorage.setItem(key,JSON.stringify(rows));return true}catch{return false}};
  const identity=(id,variant)=>id+":"+(variant||"");
  document.querySelectorAll("[data-watch-item]").forEach(button=>{
    const id=Number(button.dataset.watchItem),name=button.dataset.watchName||"Item #"+id,variant=button.dataset.watchVariant||"";
    const update=()=>{const found=load().some(r=>identity(r.id,r.variant)===identity(id,variant));button.textContent=button.classList.contains("market-star")?(found?"★":"☆"):(found?"★ Beobachtet":"☆ Beobachten");button.setAttribute("aria-pressed",String(found));};
    update();
    button.addEventListener("click",()=>{
      let rows=load(),index=rows.findIndex(r=>identity(r.id,r.variant)===identity(id,variant));
      if(index>=0)rows.splice(index,1);
      else if(rows.length<60)rows.push({id,name,variant,limit:null,lastAlert:null});
      else{button.textContent="Liste voll (60)";return;}
      if(save(rows))update();else button.textContent="Lokaler Speicher nicht verfügbar";
    });
  });
  const body=document.querySelector("#watch-rows"),status=document.querySelector("#watch-status");
  if(!body||!status)return;
  const money=n=>n===null||n===undefined?"—":Math.floor(n/10000)+"g "+String(Math.floor(n/100)%100).padStart(2,"0")+"s "+String(n%100).padStart(2,"0")+"c";
  const source=document.querySelector("#watch-source");
  const percent=n=>Number.isFinite(n)?(n>0?"+":"")+n.toLocaleString("de-DE",{maximumFractionDigits:2})+" %":"—";
  const signals={normal:"Unauffällig",buy:"Unter Referenz",wait:"Über Referenz",insufficient:"Zu wenig Daten"};
  let running=false;
  async function render(){
    if(running)return;running=true;
    const rows=load(), initialState=JSON.stringify(rows);
    if(tooltipTarget&&body.contains(tooltipTarget))hideTooltip();
    body.replaceChildren();
    if(source)source.textContent="";
    if(!rows.length){status.textContent="Noch keine Gegenstände beobachtet.";running=false;return;}
    status.textContent="Marktdaten werden geladen …";
    let payload;
    try{
      const response=await fetch("/api/v2/watchlist?ids="+encodeURIComponent([...new Set(rows.map(r=>r.id))].join(",")),{cache:"no-store"});
      if(!response.ok)throw Error("HTTP");
      payload=await response.json();
      if(!Array.isArray(payload.items))throw Error("Invalid response");
    }catch{payload={items:[],fresh:false,snapshot_id:null}}
    // A different tab may have changed a rule while our request was in flight.
    // Never replace newer local settings or resurrect removed favorites.
    if(JSON.stringify(load())!==initialState){running=false;return render();}
    if(source&&payload.source_at){
      const timestamp=new Date(payload.source_at);
      if(Number.isFinite(timestamp.getTime()))source.textContent="Blizzard-Datenstand: "+timestamp.toLocaleString("de-DE",{timeZone:"Europe/Berlin",timeZoneName:"short"});
    }
    const byId=new Map(payload.items.map(r=>[r.item_id,r]));
    const add=(tr,text)=>{const td=document.createElement("td");td.textContent=text;tr.append(td);return td;};
    let alerts=0,changed=false;
    for(const row of rows){
      const tr=document.createElement("tr"),first=add(tr,""),link=document.createElement("a");
      link.href="/items/"+row.id+(row.variant?"?variant="+encodeURIComponent(row.variant):"");
      const data=byId.get(row.id);
      const itemName=data?.name_de||data?.name_en||row.name||"Item #"+row.id;
      link.className="item-link";
      link.dataset.itemTooltip=JSON.stringify({id:row.id,name:itemName,category:data?.category||"",quality:data?.display_quality||null,quality_class:data?.quality_class,lines:data?.tooltip?.lines||[],price:money(row.variant?data?.variants?.find(v=>v.variant_key===row.variant)?.minimum_unit_price:data?.market)});
      const label=document.createElement("span");label.textContent=itemName+(row.variant?" · Variante":"");applyQuality(label,data?.quality_class);link.append(localItemIcon(row.id),label);first.append(link);
      const variant=row.variant?data?.variants?.find(v=>v.variant_key===row.variant):null;
      const price=row.variant?variant?.minimum_unit_price:data?.minimum;
      const units=row.variant?variant?.buyable_units:data?.units;
      add(tr,money(price));add(tr,String(units??"—"));
      const comparable=payload.fresh&&!row.variant&&data;
      add(tr,comparable?money(data.market):"—");
      add(tr,comparable?money(data.depth20):"—");
      add(tr,comparable?percent(data.trend24):"—");
      add(tr,comparable?percent(data.trend7):"—");
      add(tr,comparable?money(data.reference)+" · "+percent(data.delta)+" · "+(data.samples??0)+" Stichproben · "+(signals[data.signal]||signals.insufficient):row.variant?"Nur Einzelvariante":"—");
      const input=document.createElement("input");input.type="number";input.min="1";input.max="1000000000000000";input.value=row.limit??"";input.setAttribute("aria-label","Preisgrenze für "+row.name);
      input.addEventListener("change",()=>{const value=Number(input.value),all=load();const target=all.find(r=>identity(r.id,r.variant)===identity(row.id,row.variant));if(target){const limit=input.value&&Number.isSafeInteger(value)&&value>0&&value<=1000000000000000?value:null;
        if(target.limit!==limit){target.limit=limit;target.lastAlert=null;save(all);}}render();});
      add(tr,"").append(input);
      const qualifying=payload.fresh&&price!=null&&units>0&&row.limit!=null&&price<=row.limit&&payload.snapshot_id!=null;
      const state=add(tr,!payload.fresh?"Veraltet / ausstehend":price==null?"Kein Sofortkauf":qualifying?"Preisgrenze erreicht":"Beobachtung aktiv");
      if(qualifying){state.className="positive";if(row.lastAlert!==payload.snapshot_id){row.lastAlert=payload.snapshot_id;changed=true;alerts++;}}
      const remove=document.createElement("button");remove.type="button";remove.className="ghost";remove.textContent="Entfernen";remove.addEventListener("click",()=>{save(load().filter(r=>identity(r.id,r.variant)!==identity(row.id,row.variant)));render();});
      add(tr,"").append(remove);body.append(tr);
    }
    if(changed&&JSON.stringify(load())===initialState)save(rows);
    status.textContent=alerts?alerts+" neue Preisalarme.":payload.fresh?"Aktueller Blizzard-Snapshot.":"Keine frischen Daten: Preisalarme ausgesetzt.";
    running=false;
  }
  document.querySelector("#watch-refresh")?.addEventListener("click",render);
  window.addEventListener("storage",e=>{if(e.key===key&&!body.contains(document.activeElement))render();});
  render();setInterval(()=>{if(!body.contains(document.activeElement))render();},60000);
})();
