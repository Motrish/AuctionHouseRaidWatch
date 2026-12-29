"""Direct Blizzard EU Forever recipe inventory capture; isolated, no publication.

The official Retail routes are a hypothesis for Forever until tested with a
registered application. The export describes the returned API inventory, not
guaranteed in-game completeness. Never substitute another product or source.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
import time

from .blizzard import Blizzard
from .http import TransportError
from .recipe_api_probe import ProbeSettings, ids_from
from .recipe_import import integer, string

SOURCE = "blizzard_api"
NAMESPACE = "static-forever-eu"
LOCALES = ("en_GB", "de_DE")
MAX_REQUESTS = 10000


def name(value, locale):
    if isinstance(value, dict):
        value = value.get(locale)
    return string(value, "API name", limit=250) if value is not None else None


def ref_id(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"Invalid {label} reference")
    return integer(value.get("id"), label)


def output_quantity(doc):
    if doc is None:
        return None
    if not isinstance(doc, dict):
        raise ValueError("Invalid crafted quantity")
    if set(doc) == {"value"}:
        amount = integer(doc["value"], "crafted quantity")
        return {"minimum": amount, "maximum": amount}
    if set(doc) == {"minimum", "maximum"}:
        low = integer(doc["minimum"], "minimum crafted quantity")
        high = integer(doc["maximum"], "maximum crafted quantity", minimum=low)
        return {"minimum": low, "maximum": high}
    # Unrecognized representation must never become an assumed yield of 1.
    return None


def recipe_record(doc, ident, locale):
    if type(doc.get("id")) is not int or doc["id"] != ident:
        raise ValueError("Unexpected recipe identity")
    outputs = {}
    for field in ("crafted_item", "alliance_crafted_item", "horde_crafted_item"):
        if field in doc:
            outputs[field] = ref_id(doc[field], field)
    reagents = None
    if "reagents" in doc:
        if not isinstance(doc["reagents"], list):
            raise ValueError("Invalid reagent list")
        reagents = []
        seen = set()
        for row in doc["reagents"]:
            if not isinstance(row, dict):
                raise ValueError("Invalid reagent")
            item_id = ref_id(row.get("reagent"), "reagent")
            if item_id in seen:
                raise ValueError("Duplicate reagent")
            seen.add(item_id)
            reagents.append({"item_id": item_id,
                             "quantity": integer(row.get("quantity"), "reagent quantity")})
        reagents.sort(key=lambda r: r["item_id"])
    return {
        "blizzard_recipe_id": ident,
        "spell_id": ref_id(doc["spell"], "spell") if "spell" in doc else None,
        "name": name(doc.get("name"), locale),
        "outputs": outputs,
        "crafted_quantity": output_quantity(doc.get("crafted_quantity")),
        "reagents": reagents,
        # No fabricated skill, cooldown, binding, learn-source or enchant ID.
        "unmapped_fields": sorted(set(doc) - {"_links", "id", "name", "spell", "media",
                                "crafted_item", "alliance_crafted_item", "horde_crafted_item",
                                "crafted_quantity", "reagents"}),
    }


def capture(client, *, approved=False, locale="en_GB", request_budget=5000, interval=0.25):
    """Enumerate official index, profession, skill-tier, recipe GETs.

    Fail the entire capture on transport/identity/schema/budget failure; no
    partial successful export. One request per recipe ID; preserve all tier
    memberships. Returned links are never followed, and pagination fails closed
    until a verified official contract supports it.
    """
    if approved is not True:
        raise PermissionError("Explicit dedicated test application capture approval required")
    if client.s.region != "eu" or locale not in LOCALES:
        raise ValueError("Only EU Forever with en_GB or de_DE is supported")
    integer(request_budget, "request budget", maximum=MAX_REQUESTS)
    if type(interval) not in (int, float) or not 0.25 <= interval <= 10:
        raise ValueError("Request interval must be between 0.25 and 10 seconds")
    requested = []
    started = datetime.now(timezone.utc).isoformat()

    def get(path, ident=None):
        if len(requested) >= request_budget:
            raise ValueError("Request budget exhausted; no complete export")
        if requested:
            time.sleep(interval)
        doc, _ = client.get(path, namespace="static", locale=locale)
        if not isinstance(doc, dict):
            raise ValueError("Expected API JSON object")
        if ident is not None and (type(doc.get("id")) is not int or doc["id"] != ident):
            raise ValueError("Unexpected API resource identity")
        links = doc.get("_links", {})
        if not isinstance(links, dict) or "next" in links or "next" in doc or "next_page" in doc:
            raise ValueError("Unverified paginated API response")
        requested.append(path)
        return doc

    root = get("/data/wow/profession/index")
    professions = ids_from(root.get("professions"), "profession")
    if not professions:
        raise ValueError("Empty profession index; no complete export")
    inventory = []
    memberships = {}
    for pid in professions:
        profession = get(f"/data/wow/profession/{pid}", pid)
        tiers = ids_from(profession.get("skill_tiers"), "skill tier")
        entry = {"profession_id": pid, "name": name(profession.get("name"), locale), "tiers": []}
        for tid in tiers:
            tier = get(f"/data/wow/profession/{pid}/skill-tier/{tid}", tid)
            categories = tier.get("categories")
            if not isinstance(categories, list) or not all(isinstance(c, dict) for c in categories):
                raise ValueError("Unexpected category list")
            tier_entry = {"skill_tier_id": tid, "name": name(tier.get("name"), locale), "categories": []}
            for cat in categories:
                ids = ids_from(cat.get("recipes"), "recipe")
                label = name(cat.get("name"), locale)
                tier_entry["categories"].append({"name": label, "recipe_ids": ids})
                for rid in ids:
                    memberships.setdefault(rid, []).append({"profession_id": pid, "skill_tier_id": tid,
                                                            "category": label})
            entry["tiers"].append(tier_entry)
        inventory.append(entry)
    if not memberships:
        raise ValueError("No API recipes found; no complete export")
    if len(requested) + len(memberships) > request_budget:
        raise ValueError("Request budget cannot cover discovered inventory")
    records = []
    for rid in sorted(memberships):
        record = recipe_record(get(f"/data/wow/recipe/{rid}", rid), rid, locale)
        record["memberships"] = memberships[rid]
        records.append(record)
    result = {"schema_version": 1, "source": SOURCE, "namespace": NAMESPACE,
              "locale": locale, "started_at": started,
              "finished_at": datetime.now(timezone.utc).isoformat(),
              "request_count": len(requested), "inventory_enumerated": True,
              "game_completeness_verified": False, "build": None,
              "publication_authorized": False, "inventory": inventory, "records": records}
    result["content_sha256"] = hashlib.sha256(json.dumps(
        {"inventory": inventory, "records": records, "namespace": NAMESPACE, "locale": locale},
        sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute-test-collect", action="store_true")
    parser.add_argument("--locale", choices=LOCALES, default="en_GB")
    parser.add_argument("--request-budget", type=int, default=5000)
    parser.add_argument("--interval", type=float, default=0.25)
    args = parser.parse_args()
    if not args.execute_test_collect:
        parser.error("Explicit --execute-test-collect required")
    ident = os.getenv("AH_RECIPE_PROBE_CLIENT_ID")
    secret = os.getenv("AH_RECIPE_PROBE_CLIENT_SECRET")
    if not ident or not secret:
        parser.error("Dedicated registered test application credentials required")
    try:
        result = capture(Blizzard(ProbeSettings(ident, secret)), approved=True, locale=args.locale,
                         request_budget=args.request_budget, interval=args.interval)
    except TransportError as exc:
        parser.exit(1, f"Blizzard capture aborted: {exc}; retry-after={exc.retry_after}s\n")
    except (ValueError, TypeError):
        parser.exit(1, "Blizzard capture aborted: schema, scope or request limit unverified\n")
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
