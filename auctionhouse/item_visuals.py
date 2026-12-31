"""Validated item media: pinned Forever icon identities and optional Blizzard media."""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

MEDIA_HOSTS=("render.worldofwarcraft.com","render-eu.worldofwarcraft.com","render-us.worldofwarcraft.com","render-kr.worldofwarcraft.com","render-tw.worldofwarcraft.com")
CATEGORY_REPRESENTATIVES={"Flasks":13510,"Elixirs":13454,"Potions":13444,"Weapon buffs":12404,"Food":18254,"Materials":13468,"Enchanting":14344,"Other":20520}
WOWHEAD_ICON_HOST="wow.zamimg.com"
# Source: official Forever (dataEnv=16) tooltip responses, by exact item ID.
# The additional 4496 entry is the real bag icon for the two reset controls.
FOREVER_ICONS=json.loads((Path(__file__).parent/"data"/"forever_icons.json").read_text(encoding="utf-8"))["items"]

USER_ITEM_ICONS={"16054":{"icon":"inv_scroll_06","name":"Bauplan: Arkanitdrachling"}}
ITEM_ICON_IDS=set(FOREVER_ICONS)|set(USER_ITEM_ICONS)

def forever_icon_url(item_id):
    metadata=FOREVER_ICONS.get(str(item_id)) or USER_ITEM_ICONS.get(str(item_id),{})
    filename=metadata.get("icon")
    if not isinstance(filename,str) or not re.fullmatch(r"[a-z0-9_-]{1,128}",filename):
        return None
    return f"https://{WOWHEAD_ICON_HOST}/images/wow/icons/large/{filename}.jpg"


def safe_icon_url(value):
    if not isinstance(value,str) or len(value)>512:
        return None
    try:
        url=urlsplit(value)
        if url.scheme=="https" and url.netloc in MEDIA_HOSTS and not url.query and not url.fragment and re.fullmatch(r"/(?:(?:forever-)?(?:eu|us|kr|tw)/)?icons/(?:18|36|56|64|128)/[a-zA-Z0-9_-]+\.(?:jpg|jpeg|png|webp)",url.path):
            return value
    except ValueError:
        pass
    return None

def localized_text(value,locale):
    if isinstance(value,dict):
        value=value.get(locale)
    return value.strip()[:1200] if isinstance(value,str) and value.strip() else None

def _object(value):
    return value if isinstance(value,dict) else {}


def _array(value):
    return value if isinstance(value,list) else []


def tooltip_metadata(doc,locale,include_recipe=True):
    """Render bounded, localized API tooltip fields; never synthesize stats."""
    preview=_object(doc.get("preview_item"))
    def named(value):
        return localized_text(value.get("name"),locale) if isinstance(value,dict) else localized_text(value,locale)
    lines=[]
    def add(value):
        text=localized_text(value,locale)
        if text and text not in lines and len(lines)<48:
            lines.append(text)
    def display(value):
        obj=_object(value)
        return localized_text(obj.get("display_string"),locale) or localized_text(_object(obj.get("display")).get("display_string"),locale)
    def number(value):
        return value if type(value) is int and 0<=value<=10**12 else None
    def numeric_line(field,value):
        n=number(value)
        if n is not None: add(f"{field} {n}")
    level=display(preview.get("level"))
    if level: add(level)
    else: numeric_line("Gegenstandsstufe",doc.get("level"))
    add(named(preview.get("binding")))
    add(preview.get("unique_equipped"));add(preview.get("limit_category"))
    add(named(preview.get("inventory_type") or doc.get("inventory_type")))
    if not preview.get("is_subclass_hidden"):
        add(named(preview.get("item_subclass") or doc.get("item_subclass")))
    for field,label in (("armor","Rüstung"),("shield_block","Blocken"),("container_slots","Plätze"),("charges","Aufladungen")):
        val=preview.get(field)
        shown=display(val)
        if shown: add(shown)
        else:
            amount=number(_object(val).get("value"))
            if amount is not None: add(f"{amount} {label}")
    weapon=_object(preview.get("weapon"))
    for field in ("damage","attack_speed","dps"):
        val=_object(weapon.get(field)); shown=display(val)
        if shown: add(shown)
        elif field=="damage":
            low=number(val.get("min_value")); high=number(val.get("max_value"))
            if low is not None and high is not None and low<=high: add(f"{low}–{high} Schaden")
        elif type(val.get("value")) in (int,float) and 0<=val["value"]<=10**12:
            add(f"{'Tempo' if field=='attack_speed' else 'Schaden pro Sekunde'}: {val['value']:g}")
    for stat in _array(preview.get("stats"))[:32]:
        obj=_object(stat); shown=display(obj)
        if shown: add(shown)
        else:
            name=named(obj.get("type")); value=obj.get("value")
            if name and type(value) is int and -10**12<=value<=10**12: add(f"{value:+d} {name}")
    for field in ("socket_bonus","crafting_reagent","conjured","legacy"):
        add(preview.get(field))
    for socket in _array(preview.get("sockets"))[:8]:
        add(named(_object(socket).get("socket_type")))
    for field in ("effect","relic_type"):
        add(_object(preview.get("gem_properties")).get(field))
    add(display(preview.get("durability")))
    requirements=_object(preview.get("requirements"))
    for field in ("level","skill","playable_classes","playable_races","reputation","ability","faction","holiday"):
        obj=_object(requirements.get(field)); line=display(obj)
        if not line and field=="skill":
            prof=named(obj.get("profession")); rank=number(obj.get("level"))
            if prof and rank is not None: line=f"Benötigt {prof} ({rank})"
        if not line and field=="level" and number(doc.get("required_level")) not in (0,None):
            line=f"Benötigt Stufe {doc['required_level']}"
        add(line)
    add(display(preview.get("item_starts_quest")))
    add(preview.get("description"));add(doc.get("description"))
    for spell in _array(preview.get("spells"))[:16]:
        if isinstance(spell,dict): add(spell.get("description"))
    for effect in _array(_object(preview.get("set")).get("effects"))[:12]:
        add(display(effect))
    price=number(_object(preview.get("sell_price")).get("value"))
    if price is None: price=number(doc.get("sell_price"))
    if price is not None and price>0:
        add(f"Verkaufspreis: {price//10000}g {price//100%100:02d}s {price%100:02d}c")
    # Keep the original payload contract; version requests a one-time bounded backfill.
    result={"quality": named(preview.get("quality") or doc.get("quality")),"lines":lines,"version":2}
    recipe=_object(preview.get("recipe"))
    # Explicit crafted-item preview only; not a guessed recipe/spell ID.
    learned=_object(_object(recipe.get("item")).get("item")).get("id")
    if type(learned) is int and 0<learned<=2147483647:
        result["teaches_item_id"]=learned
    if include_recipe and recipe:
        crafted=_object(recipe.get("item")); crafted_name=localized_text(crafted.get("name"),locale)
        # Keep structured preview separate for recipe cards while retaining the
        # legacy flat tooltip for standalone item pages and existing consumers.
        header=list(lines)
        if crafted_name: add("Ergebnis: "+crafted_name)
        preview_lines=[]
        if crafted:
            # Preview only: no recursive recipe graph or new recipe definitions.
            preview_lines=tooltip_metadata({"preview_item":crafted},locale,False)["lines"]
            for line in preview_lines: add(line)
        if crafted_name or preview_lines:
            result["recipe_header_lines"]=header
            result["recipe_preview"]={"item_id":learned if type(learned) is int and learned>0 else None,
                                      "name":crafted_name,"lines":preview_lines}
        reagent_display=localized_text(recipe.get("reagents_display_string"),locale)
        if reagent_display: add(reagent_display)
        else:
            materials=[]
            for row in _array(recipe.get("reagents"))[:40]:
                ref=_object(_object(row).get("reagent")); label=named(ref); amount=number(_object(row).get("quantity"))
                if label and amount is not None: materials.append(f"{amount} × {label}")
            if materials: add("Reagenzien: "+", ".join(materials))
    return result

def representative_rows(rows):
    result={}
    for row in rows:
        cat=row["category"]
        previous=result.get(cat)
        if previous is None or (row.get("icon_url") and (not previous.get("icon_url") or row["item_id"]==CATEGORY_REPRESENTATIVES.get(cat))):
            result[cat]=row
    return result
