"""Presentation-only recipe media and spell details; no recipe economics import."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import time
from urllib.parse import urlsplit
from psycopg.types.json import Jsonb
from .acquisition import recipe_source, valid_id, DATA
from .db import connect
from .http import TransportError, request
from .item_visuals import localized_text, safe_icon_url
from .local_assets import icon_path, image_type, MAX_BYTES
from .diagnostics import fault, event
from .presentation import item_quality, quality_class
from .craft_constraints import explicit_cooldown, visual_cooldown

# Exact user-supplied examples are presentation references, not API mechanics.
ENCHANT_NAMES={"Armschiene - Überragende Willenskraft","Enchant Bracer - Superior Spirit"}
ENCHANT_ICON="https://wow.zamimg.com/images/wow/icons/large/inv_enchant_formulagood_01.jpg"
ITEM_EXAMPLES={
    16054:["Gegenstandsstufe 60","Benötigt Ingenieurskunst (300)","Lehrt die Herstellung eines Arkanitdrachlings."],
    16022:["Gegenstandsstufe 60","Wird beim Anlegen gebunden","Einzigartig anlegbar","Schmuck","Benötigt Stufe 50","Benötigt Ingenieurskunst (300)","Aktiviert einen Arkanitdrachling für 1 Minute; 1 Stunde Abklingzeit."],
}


def example_item_lines(ident, lines):
    lines=lines if isinstance(lines,list) else []
    if ident not in ITEM_EXAMPLES or len(lines)>=3:
        return lines
    return list(dict.fromkeys([*lines,"Anzeige-Referenz: Betreiberbeispiel (Wowhead Forever)",*ITEM_EXAMPLES[ident]]))


def example_item_name(ident,name=None):
    if name and name!=f"Item #{ident}": return name
    return {16054:"Bauplan: Arkanitdrachling",16022:"Arkanitdrachling"}.get(ident,name or f"Item #{ident}")


def enchant_example(d):
    spell=d.get("spell_id")
    return (spell==20009 or (spell is None and d.get("name") in ENCHANT_NAMES
            and any(m.get("profession_id")==333 for m in d.get("memberships",[])))) and not d.get("outputs")


def recipe_media_id(doc):
    media=doc.get("media")
    if not isinstance(media,dict) or not valid_id(media.get("id")):
        return None
    # Never follow an arbitrary upstream href. Only an explicit official same-scope recipe media reference.
    href=media.get("key",{}).get("href") if isinstance(media.get("key"),dict) else None
    if isinstance(href,str):
        try:
            u=urlsplit(href)
            if u.scheme=="https" and u.netloc=="eu.api.blizzard.com" and u.path==f"/data/wow/media/recipe/{media['id']}":
                return media["id"]
        except ValueError:
            pass
    return None



def cooldown_line(value,locale):
    """Render only an explicit recipe/spell cooldown, without assuming units."""
    if not explicit_cooldown(value):
        return None
    text=localized_text(value,locale)
    if not text and isinstance(value,dict):
        text=localized_text(value.get("display_string"),locale)
    if text:
        if visual_cooldown([text]): return text
        label="Abklingzeit: "+text
        if visual_cooldown([label]): return label
    return "Abklingzeit vorhanden (Dauer unbekannt)"

def spell_lines(doc,locale):
    def obj(value): return value if isinstance(value,dict) else {}
    tooltip=obj(doc.get("spell_tooltip"))
    lines=[]
    for value in (tooltip.get("cast_time"),cooldown_line(tooltip.get("cooldown"),locale),tooltip.get("range"),
                  tooltip.get("description"),doc.get("description")):
        line=localized_text(value,locale)
        if line and line not in lines: lines.append(line)
    return lines


def recipe_lines(doc,locale):
    lines=[]
    for field in ("description","cast_time","cooldown"):
        line=cooldown_line(doc.get(field),locale) if field=="cooldown" else localized_text(doc.get(field),locale)
        if line and line not in lines: lines.append(line)
    return lines


def resolve_visual(client,definition,rid,locale):
    """Read verified direct recipe and optional actual spell/media. HTTP 404 is a known gap."""
    def get(path,ident):
        try: doc,_=client.get(path,namespace="static",locale=locale)
        except TransportError as exc:
            if str(exc)=="Upstream HTTP 404": return {}
            raise
        if not isinstance(doc,dict) or type(doc.get("id")) is not int or doc["id"]!=ident:
            raise TransportError("Unexpected recipe visual identity")
        return doc
    doc=get(f"/data/wow/recipe/{rid}",rid)
    media_id=recipe_media_id(doc)
    spell=definition.get("spell_id")
    ref=doc.get("spell")
    if isinstance(ref,dict) and valid_id(ref.get("id")):
        if spell is None: spell=ref["id"]
        elif spell!=ref["id"]: raise TransportError("Conflicting recipe spell identity")
    if not valid_id(spell): spell=20009 if enchant_example(definition) else None
    lines=recipe_lines(doc,locale)
    source=None
    def icon(media):
        assets=media.get("assets")
        return next((url for a in assets if isinstance(a,dict) and a.get("key")=="icon" and (url:=safe_icon_url(a.get("value")))),None) if isinstance(assets,list) else None
    if media_id:
        source=icon(get(f"/data/wow/media/recipe/{media_id}",media_id))
    if spell:
        for line in spell_lines(get(f"/data/wow/spell/{spell}",spell),locale):
            if line not in lines: lines.append(line)
        if not source: source=icon(get(f"/data/wow/media/spell/{spell}",spell))
    if not source and enchant_example(definition): source=ENCHANT_ICON
    body=mime=digest=None
    if source:
        try:
            body,headers=request(source,limit=MAX_BYTES,timeout=12)
            mime=image_type(body,headers);digest=sha256(body).hexdigest()
        except TransportError as exc:
            if str(exc)=="Upstream HTTP 429": raise
            body=mime=digest=None
    return lines,source,body,mime,digest,spell


def refresh_recipe_visuals(s,client,limit=24):
    """Bounded worker-only queue, sharing the existing client's pacing and Retry-After."""
    with connect(s) as c:
        paused=c.execute("""SELECT EXISTS(SELECT 1 FROM runtime_diagnostics WHERE market=%s
            AND reason='rate_limited' AND recorded_at+retry_after_seconds*interval '1 second'>now()) AS paused""",(s.market,)).fetchone()["paused"]
        if paused: return "Rezeptsymbole: Retry-After aktiv"
        # Seed explicitly proven learning-item metadata, never a new recipe.
        for item in {v["learning_item_id"] for v in DATA["recipes"].values()}:
            c.execute("INSERT INTO market_items(item_id) VALUES(%s) ON CONFLICT DO NOTHING",(item,))
        pending=c.execute("""SELECT r.recipe_id,r.definition FROM blizzard_recipe_state s
          JOIN blizzard_recipe_records r ON r.run_id=s.run_id LEFT JOIN blizzard_recipe_visuals v USING(recipe_id)
          WHERE s.singleton AND (v.recipe_id IS NULL OR v.last_attempt<now()-CASE WHEN v.body IS NULL THEN interval '1 day' ELSE interval '7 days' END)
          ORDER BY (v.recipe_id IS NOT NULL), CASE WHEN r.definition->>'spell_id'='20009' OR r.definition->>'name' IN ('Armschiene - Überragende Willenskraft','Enchant Bracer - Superior Spirit') THEN 0 WHEN cardinality(r.output_ids)=0 THEN 1 ELSE 2 END,v.last_attempt NULLS FIRST,r.recipe_id LIMIT %s""",(limit,)).fetchall()
    def one(row):
        rid=row["recipe_id"];d=row["definition"]
        lines,source,body,mime,digest,spell=resolve_visual(client,d,rid,s.item_locale)
        with connect(s) as c:
            c.execute("""INSERT INTO blizzard_recipe_visuals(recipe_id,spell_id,lines,source_url,body,mime,digest,last_attempt)
               VALUES(%s,%s,%s,%s,%s,%s,%s,now()) ON CONFLICT(recipe_id) DO UPDATE SET
               spell_id=coalesce(excluded.spell_id,blizzard_recipe_visuals.spell_id),
               lines=CASE WHEN excluded.lines='[]'::jsonb THEN blizzard_recipe_visuals.lines ELSE excluded.lines END,
               source_url=CASE WHEN excluded.body IS NULL THEN blizzard_recipe_visuals.source_url ELSE excluded.source_url END,
               body=coalesce(excluded.body,blizzard_recipe_visuals.body),mime=coalesce(excluded.mime,blizzard_recipe_visuals.mime),
               digest=coalesce(excluded.digest,blizzard_recipe_visuals.digest),last_attempt=now()""",
               (rid,spell,Jsonb(lines),source,body,mime,digest))
        return bool(body)
    done=checked=0
    start=time.monotonic()
    try:
        # Keep each batch short and stop on upstream failure.
        with ThreadPoolExecutor(max_workers=4) as pool:
            for offset in range(0,len(pending),4):
                if time.monotonic()-start>35: break
                batch=pending[offset:offset+4]
                done+=sum(pool.map(one,batch));checked+=len(batch)
    except TransportError as exc:
        reason,http,retry=fault(exc)
        with connect(s) as c:
            event(c,s.market,"metadata","recipe_visuals","error",reason=reason,http_status=http,
                  retry_after_seconds=max(300,retry) if http==429 else retry,count=done)
        raise
    return f"Rezeptsymbole: {checked} geprüft, {done} lokal gespeichert"


def referenced_ids(definition):
    out=set((definition.get("outputs") or {}).values())
    out.update(m["item_id"] for m in definition.get("reagents") or [])
    learning=recipe_source(definition)["learning_item"]
    if learning: out.add(learning)
    return out


def split_learning_preview(meta,output,output_names,reagent_names):
    """Split cached v2 flat learning tooltips without waiting for re-import.

    Prefer the embedded game preview, identified by explicit taught item ID
    or exact output name. Never use a preview of a different output.
    The authoritative recipe definition supplies reagent quantities separately.
    """
    lines=[line for line in meta.get("lines",[]) if isinstance(line,str)]
    preview=meta.get("recipe_preview")
    if isinstance(preview,dict) and isinstance(meta.get("recipe_header_lines"),list):
        same=preview.get("item_id")==output or (preview.get("item_id") is None
              and preview.get("name") in output_names)
        return meta["recipe_header_lines"],preview.get("lines",[]) if same else []
    # Older flattened v2 metadata (including the current production cache).
    for pos,line in enumerate(lines):
        if line.startswith(("Ergebnis: ","Result: ")):
            name=line.split(": ",1)[1]
            same=meta.get("teaches_item_id")==output or (
                meta.get("teaches_item_id") is None and name in output_names)
            if not same:
                return lines[:pos],[]  # conflicting preview is not the selected result
            body=[]
            for tail in lines[pos+1:]:
                # Old Blizzard preview ends with a rendered reagent summary.
                # It may have no "Reagenzien:" label: check exact known names.
                if tail.startswith(("Reagenzien:","Reagents:","Ergebnis: ","Result: ")) or (
                        reagent_names and any(ch.isdigit() for ch in tail) and all(n.casefold() in tail.casefold() for n in reagent_names)):
                    break
                body.append(tail)
            return lines[:pos],body
    return lines,[]



def card(rid,d,names,visual=None,learning_override=None,*,prefer_output_quality=False):
    """Recipe click target is independent from item/spell ID space."""
    info=recipe_source(d); learning=info["learning_item"] or learning_override
    output=(d.get("outputs") or {}).get("alliance_crafted_item") or (d.get("outputs") or {}).get("crafted_item")
    item=learning or output
    known=names.get(item,{})
    label=d.get("name") or names.get(output,{}).get("name") or f"Rezept #{rid}"
    def label_for(ident):
        return names.get(ident,{}).get("name_de") or names.get(ident,{}).get("name_en") or (d.get("item_names") or {}).get(str(ident)) or ("Bauplan: Arkanitdrachling" if ident==16054 else f"Item #{ident}")
    lines=[]
    result_item=None
    preview_lines=[]
    if visual and visual.get("lines"): lines.extend(visual["lines"])
    if learning:
        # Learning item card has its own identity and full tooltip.
        lines.append("Rezeptgegenstand: "+label_for(learning))
        meta=known.get("tooltip") or {}
        output_row=names.get(output,{})
        output_names={n for n in (label_for(output),label,output_row.get("name_de"),output_row.get("name_en")) if n}
        reagent_names={label_for(m["item_id"]) for m in d.get("reagents") or []}
        reagent_names={n for n in reagent_names if not n.startswith("Item #")}
        header,preview_lines=split_learning_preview(meta,output,output_names,reagent_names)
        lines.extend(example_item_lines(learning,header))
    if enchant_example(d) and not (visual and visual.get("lines")):
        lines.extend(["Wirken: 5 Sek.","Benötigt Armschienen; Runenverzierte Echtsilberrute",
                      "Armschienen dauerhaft mit +9 Willenskraft verzaubern.","Anzeige-Referenz: Betreiberbeispiel (Wowhead Forever)"])
    result_after=len(lines)
    if output:
        output_row=names.get(output,{})
        direct_lines=example_item_lines(output,(output_row.get("tooltip") or {}).get("lines",[]))
        # One item card: prefer the recipe's embedded preview. The directly
        # resolved item is a fallback, not a second copy of the same item.
        item_lines=list(dict.fromkeys(preview_lines or direct_lines))
        # Old flat previews may have suppressed the duplicate item-level
        # string. Restore a verified level if absent, never invent a value.
        if preview_lines and not any(l.startswith(("Gegenstandsstufe ","Item Level ")) for l in item_lines):
            level=next((l for l in direct_lines if l.startswith(("Gegenstandsstufe ","Item Level "))),None)
            if level: item_lines.insert(0,level)
        result_item={"id":output,"name":label_for(output),"quality_class":quality_class(item_quality(output_row)),
                     "lines":item_lines[:48]}
        quantity=d.get("crafted_quantity")
        if quantity: lines.append(f"Ausbeute: {quantity['minimum']}–{quantity['maximum']}")
    else: lines.append("Kein Itemoutput bestätigt")
    reagents=d.get("reagents")
    if reagents is None: lines.append("Reagenzien unbekannt")
    elif reagents: lines.append("Reagenzien: "+", ".join(f"{m['quantity']} × {label_for(m['item_id'])}" for m in reagents[:40]))
    else: lines.append("Keine Reagenzien gemeldet")
    spell=d.get("spell_id") or (visual or {}).get("spell_id") or (20009 if enchant_example(d) else None)
    if spell: lines.append(f"Zauber #{spell}")
    if not (visual and visual.get("lines")) and not learning and not enchant_example(d):
        lines.append("Keine bestätigte Zauberbeschreibung verfügbar.")
    # Prefer the learning-item graphic, then exact recipe/spell graphic; output is explicitly marked as such.
    if learning:
        icon=icon_path(learning); lines.append("Symbol: Rezeptgegenstand")
    elif visual and visual.get("cached"):
        icon=f"/assets/recipes/{rid}"
        if enchant_example(d): lines.append("Symbol: lokal gespeicherte Zauber-/Betreiberreferenz")
    elif output:
        icon=icon_path(output);lines.append("Symbol: Ergebnisitem")
    else:
        icon="/static/recipe-enchant.png" if any(m.get("profession_id")==333 for m in d.get("memberships",[])) else "/static/recipe-generic.png"
        lines.append("Symbol: Platzhalter (Original nicht verfügbar)")
    # Spell recipes have no intrinsic item rarity. Color a recipe by its
    # documented learning item, or by the crafted item where appropriate.
    candidates=[(learning,"Rezeptgegenstand"),(output,"Ergebnisitem")]
    if prefer_output_quality:
        candidates.reverse()
    quality,quality_source=None,None
    for ident,source in candidates:
        quality=item_quality(names.get(ident,{}))
        if quality:
            quality_source=source
            break
    return {"kind":"recipe","id":rid,"name":label,"category":"Rezept","quality":quality,
            "quality_source":quality_source,"icon":icon,"lines":lines[:64],"learning_item":learning,
            "result_item":result_item,"result_after":result_after}
