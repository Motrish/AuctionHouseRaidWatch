"""Validated, localized item presentation data. Only official Blizzard media URLs."""
import re
from urllib.parse import urlsplit

MEDIA_HOSTS=("render.worldofwarcraft.com","render-eu.worldofwarcraft.com","render-us.worldofwarcraft.com","render-kr.worldofwarcraft.com","render-tw.worldofwarcraft.com")
CATEGORY_REPRESENTATIVES={"Flasks":13510,"Elixirs":13454,"Potions":13444,"Weapon buffs":12404,"Food":13928,"Materials":13468,"Enchanting":14344,"Other":20520}
CATEGORY_SYMBOLS={"Flasks":"⚗","Elixirs":"✦","Potions":"✚","Weapon buffs":"⚔","Food":"🍖","Materials":"❋","Enchanting":"✧","Other":"◆"}

def safe_icon_url(value):
    if not isinstance(value,str) or len(value)>512:
        return None
    try:
        url=urlsplit(value)
        if url.scheme=="https" and url.netloc in MEDIA_HOSTS and not url.query and not url.fragment and re.fullmatch(r"/(?:[a-z]{2}/)?icons/(?:18|36|56|64|128)/[a-zA-Z0-9_-]+\.(?:jpg|jpeg|png|webp)",url.path):
            return value
    except ValueError:
        pass
    return None

def localized_text(value,locale):
    if isinstance(value,dict):
        value=value.get(locale)
    return value.strip()[:1200] if isinstance(value,str) and value.strip() else None

def tooltip_metadata(doc,locale):
    preview=doc.get("preview_item")
    preview=preview if isinstance(preview,dict) else {}
    def named(value):
        return localized_text(value.get("name"),locale) if isinstance(value,dict) else localized_text(value,locale)
    lines=[]
    def add(value):
        text=localized_text(value,locale)
        if text and text not in lines:
            lines.append(text)
    add(preview.get("description"));add(doc.get("description"))
    spells=preview.get("spells",[])
    for spell in spells[:8] if isinstance(spells,list) else []:
        if isinstance(spell,dict): add(spell.get("description"))
    requirements=preview.get("requirements")
    if isinstance(requirements,dict):
        level=requirements.get("level")
        if isinstance(level,dict): add(level.get("display_string"))
    return {"quality": named(preview.get("quality") or doc.get("quality")),"lines":lines[:10]}

def representative_rows(rows):
    result={}
    for row in rows:
        cat=row["category"]
        previous=result.get(cat)
        if previous is None or (row.get("icon_url") and (not previous.get("icon_url") or row["item_id"]==CATEGORY_REPRESENTATIVES.get(cat))):
            result[cat]=row
    return result
