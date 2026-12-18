"""Versioned, curated catalog; never ingest all auctionable items."""
import json
from pathlib import Path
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
