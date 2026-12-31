"""Local, separately attributed acquisition notes and explicit Wowhead links.

No upstream traffic, prices, copied recipe mechanics or implicit conversion
between Blizzard recipe IDs and Wowhead spell IDs.
"""
import json
from pathlib import Path
from urllib.parse import urlencode

BASE = "https://www.wowhead.com/forever/de/"
DATA = json.loads((Path(__file__).parent / "data" / "acquisition.json").read_text(encoding="utf-8"))


def valid_id(value):
    return type(value) is int and 0 < value <= 2147483647


def wowhead_item(item_id):
    return BASE + f"item={item_id}" if valid_id(item_id) else None


def wowhead_spell(spell_id):
    return BASE + f"spell={spell_id}" if valid_id(spell_id) else None


def item_sources(item_id):
    return DATA["items"].get(str(item_id), []) if valid_id(item_id) else []


def recipe_source(definition):
    """Match verified spell or a curated exact output AND exact localized name.

    Blizzard recipe IDs inhabit a separate ID space. Never use them as spells.
    Without a verified match, supply a search link, not invented learning data.
    """
    spell = definition.get("spell_id")
    outputs = set((definition.get("outputs") or {}).values())
    name = definition.get("name")
    match = DATA["recipes"].get(str(spell)) if valid_id(spell) else None
    if match and outputs and match["output_id"] not in outputs:
        match = None
    if not valid_id(spell) and isinstance(name, str):
        matches = [(int(key), entry) for key, entry in DATA["recipes"].items()
                   if entry["output_id"] in outputs and name in entry["names"]]
        if len(matches) == 1:
            spell, match = matches[0]
    # Do not treat a conflicting curated mapping as proof of the spell page.
    link = wowhead_spell(spell)
    if not link and isinstance(name, str) and name.strip():
        link = BASE + "search?" + urlencode({"q": name[:250]})
    item = match["learning_item_id"] if match else None
    return {"link": link, "exact_spell": valid_id(spell), "learning_item": item,
            "sources": item_sources(item)}


def recipe_source_entries():
    """Compact local source descriptors for the portal's SQL filter.

    Uses exactly the same spell/output/name checks as recipe_source().
    """
    return [{"spell_id":int(spell),"output_id":entry["output_id"],
             "names":entry["names"],
             "kinds":sorted({source["kind"] for source in item_sources(entry["learning_item_id"])})}
            for spell,entry in DATA["recipes"].items() if item_sources(entry["learning_item_id"])]


def recipe_source_kinds():
    return sorted({kind for entry in recipe_source_entries() for kind in entry["kinds"]})
