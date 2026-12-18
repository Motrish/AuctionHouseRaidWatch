"""Versioned, curated catalog; never ingest all auctionable items."""
import json
from pathlib import Path
from .item_visuals import forever_icon_url
DATA=Path(__file__).parent/"data"/"items.json"

def load_catalog():
    doc=json.loads(DATA.read_text(encoding="utf-8"))
    items={}
    for entry in doc["items"]:
        ident=entry["id"]
        if type(ident) is not int or ident<=0 or ident in items or not entry["name"] or not entry["category"]:
            raise ValueError("Invalid catalog entry")
        items[ident]=entry
    for entry in items.values():
        for ingredient in entry.get("ingredients",[]):
            if ingredient["id"] not in items or type(ingredient["quantity"]) is not int or ingredient["quantity"]<=0:
                raise ValueError("Invalid ingredient reference")
    return items


CATEGORY_LABELS={"Materials":"Herstellungsmaterialien","Flasks":"Fläschchen","Elixirs":"Elixiere","Potions":"Tränke",
                 "Weapon buffs":"Waffenverbesserungen","Other":"Sonstiges","Food":"Buff-Food","Enchanting":"Verzauberungsmaterialien"}

def present_catalog(catalog,locale,official_names=None):
    """Stable IDs, categories and English search aliases; explicit translation provenance."""
    official_names=official_names or {}
    result={}
    for i,entry in catalog.items():
        localized=official_names.get(i)
        fallback=entry.get("name_de") if locale=="de_DE" else entry["name"]
        source="Blizzard-API" if localized else "Katalogübersetzung (nicht API-verifiziert)" if locale=="de_DE" and fallback else "Englischer Katalogname"
        result[i]={**entry,"name":localized or fallback or entry["name"],"name_en":entry["name"],
                   "category_label":CATEGORY_LABELS.get(entry["category"],entry["category"]),
                   "name_source":source,"name_locale":locale,"icon_url":forever_icon_url(i)}
    return result
