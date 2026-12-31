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
import random
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

from .craft_constraints import explicit_cooldown
from .blizzard import Blizzard
from .http import TransportError
from .recipe_api_probe import ProbeSettings, ids_from
from .recipe_import import integer, string

SOURCE = "blizzard_api"
NAMESPACE = "static-forever-eu"
LOCALES = ("en_GB", "de_DE")
MAX_REQUESTS = 10000
TRANSIENT_ERRORS = frozenset({"Upstream connection failed", *(f"Upstream HTTP {code}" for code in (500, 502, 503, 504))})
MAX_CAPTURE_RETRIES = 30


def name(value, locale):
    if isinstance(value, dict):
        value = value.get(locale)
    return string(value, "API name", limit=250) if value is not None else None


def ref_id(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"Invalid {label} reference")
    return integer(value.get("id"), label)


def exact_quantity(value,label):
    if type(value) is float and value.is_integer() and 0<value<=2147483647:
        value=int(value)
    return integer(value,label)


def output_quantity(doc):
    if doc is None:
        return None
    if not isinstance(doc, dict):
        raise ValueError("Invalid crafted quantity")
    if set(doc) == {"value"}:
        amount = exact_quantity(doc["value"], "crafted quantity")
        return {"minimum": amount, "maximum": amount}
    if set(doc) == {"minimum", "maximum"}:
        low = exact_quantity(doc["minimum"], "minimum crafted quantity")
        high = exact_quantity(doc["maximum"], "maximum crafted quantity")
        if high<low:
            raise ValueError("Invalid maximum crafted quantity")
        return {"minimum": low, "maximum": high}
    # Unrecognized representation must never become an assumed yield of 1.
    return None


def recipe_record(doc, ident, locale):
    if type(doc.get("id")) is not int or doc["id"] != ident:
        raise ValueError("Unexpected recipe identity")
    outputs = {}
    for field in ("crafted_item", "alliance_crafted_item", "horde_crafted_item"):
        if field in doc and doc[field] is not None:
            outputs[field] = ref_id(doc[field], field)
    reagents = None
    if "reagents" in doc and doc["reagents"] is not None:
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
                             "quantity": exact_quantity(row.get("quantity"), "reagent quantity")})
        reagents.sort(key=lambda r: r["item_id"])
    item_names={}
    refs=[doc.get(k) for k in ("crafted_item","alliance_crafted_item","horde_crafted_item")]
    refs.extend(row.get("reagent") for row in doc.get("reagents") or [] if isinstance(row,dict))
    for ref in refs:
        if isinstance(ref,dict) and type(ref.get("id")) is int:
            try: label=name(ref.get("name"),locale)
            except ValueError: label=None
            if label: item_names[str(ref["id"])]=label
    result = {
        "blizzard_recipe_id": ident,
        "spell_id": ref_id(doc["spell"], "spell") if doc.get("spell") is not None else None,
        "name": name(doc.get("name"), locale),
        "outputs": outputs,
        "crafted_quantity": output_quantity(doc.get("crafted_quantity")),
        "reagents": reagents,
        # No fabricated skill, cooldown, binding, learn-source or enchant ID.
        "unmapped_fields": sorted(set(doc) - {"_links", "id", "name", "spell", "media",
                                "crafted_item", "alliance_crafted_item", "horde_crafted_item",
                                "crafted_quantity", "reagents"}),
    }
    if explicit_cooldown(doc.get("cooldown")): result["cooldown_limited"]=True
    if item_names: result["item_names"]=item_names
    return result


def partial_recipe_record(doc, ident, locale):
    """Retain independently validated fields of an exact API resource.

    The quarantine flag always stays set until a valid second-locale response
    supplies consistent mechanics. Never infer output, reagent count or yield.
    """
    base = {"id": ident}
    record = recipe_record(base, ident, locale)
    reasons = []
    if doc is None:
        reasons.append("resource_404")
    else:
        if type(doc.get("id")) is not int or doc["id"] != ident:
            raise ValueError("Unexpected recipe identity")
        groups = (
            ("name", ("name",)), ("spell_id", ("spell",)),
            ("outputs", ("crafted_item", "alliance_crafted_item", "horde_crafted_item")),
            ("crafted_quantity", ("crafted_quantity",)), ("reagents", ("reagents",)),
        )
        item_names = {}
        for field, keys in groups:
            fragment = {**base, **{k: doc[k] for k in keys if k in doc}}
            try:
                valid = recipe_record(fragment, ident, locale)
            except ValueError:
                reasons.append("invalid_" + field)
                continue
            record[field] = valid[field]
            item_names.update(valid.get("item_names", {}))
        record["unmapped_fields"] = sorted(set(doc) - {"_links", "id", "name", "spell", "media",
            "crafted_item", "alliance_crafted_item", "horde_crafted_item", "crafted_quantity", "reagents"})
        if explicit_cooldown(doc.get("cooldown")):
            record["cooldown_limited"] = True
        if item_names:
            record["item_names"] = item_names
    record["mechanics_issue"] = True
    record["mechanics_issue_reasons"] = reasons or ["invalid_mechanics"]
    return record


def capture(client, *, approved=False, locale="en_GB", request_budget=5000, interval=0.25, observer=None, allow_partial=False, workers=1, fallback_budget=0):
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
    if type(workers) is not int or not 1<=workers<=12:
        raise ValueError("Invalid recipe worker count")
    if type(interval) not in (int, float) or not (0.1 if allow_partial else 0.25) <= interval <= 10:
        raise ValueError("Invalid request interval")
    if type(fallback_budget) is not int or not 0<=fallback_budget<=500 or (fallback_budget and not allow_partial):
        raise ValueError("Invalid secondary locale budget")
    gate=Lock()
    report_lock=Lock()
    aborted=None
    requested = []
    retries = 0
    retry_not_before = 0.0
    last_phase="index"
    started = datetime.now(timezone.utc).isoformat()

    def get(path, ident=None, requested_locale=locale):
        nonlocal last_phase,aborted,retries,retry_not_before
        phase=("index" if path.endswith("/profession/index") else "skill-tier" if "/skill-tier/" in path
               else "recipe" if "/recipe/" in path else "profession")
        attempt=0
        while True:
            # Every attempt, including retries, passes the same gate and budget.
            with gate:
                if aborted: raise aborted
                if len(requested) >= request_budget:
                    aborted=ValueError("Request budget exhausted; no complete export")
                    raise aborted
                if requested: time.sleep(max(interval,retry_not_before-time.monotonic()))
                last_phase=phase
                requested.append(path)
                count=len(requested)
            try:
                doc, _ = client.get(path, namespace="static", locale=requested_locale)
                break
            except TransportError as exc:
                with gate:
                    retry=(allow_partial and str(exc) in TRANSIENT_ERRORS and attempt<2
                           and retries<MAX_CAPTURE_RETRIES and exc.retry_after<=30
                           and not aborted and len(requested)<request_budget)
                    if retry:
                        retries+=1
                        attempt+=1
                        if exc.retry_after:
                            retry_not_before=max(retry_not_before,time.monotonic()+exc.retry_after)
                    elif not (allow_partial and phase=="recipe" and str(exc)=="Upstream HTTP 404"):
                        aborted=aborted or exc
                if observer:
                    with report_lock: observer(phase,"progress" if retry else "error",exc,count)
                if not retry: raise
                # Back off outside the gate, so healthy requests can finish.
                time.sleep(max(exc.retry_after,2**attempt+random.random()))
        if not isinstance(doc, dict):
            raise ValueError("Expected API JSON object")
        if ident is not None and (type(doc.get("id")) is not int or doc["id"] != ident):
            raise ValueError("Unexpected API resource identity")
        links = doc.get("_links", {})
        if not isinstance(links, dict) or "next" in links or "next" in doc or "next_page" in doc:
            raise ValueError("Unverified paginated API response")
        if observer and (phase=="index" or count%100==0):
            with report_lock: observer(phase,"progress",None,count)
        return doc

    try:
        root = get("/data/wow/profession/index")
        professions = ids_from(root.get("professions"), "profession")
        if not professions:
            raise ValueError("Empty profession index; no complete export")
        inventory = []
        memberships = {}
        incomplete_professions=[]
        unknown_mechanics=[]
        for pid in professions:
            profession = get(f"/data/wow/profession/{pid}", pid)
            entry = {"profession_id": pid, "name": name(profession.get("name"), locale), "tiers": []}
            if isinstance(profession.get("skill_tiers"),list):
                tiers=ids_from(profession["skill_tiers"],"skill tier")
                scope=[(tid,get(f"/data/wow/profession/{pid}/skill-tier/{tid}",tid)) for tid in tiers]
            elif allow_partial and ("recipes" in profession or "categories" in profession):
                # Some API layouts expose an explicit recipe inventory directly on
                # a profession, without a tier. Preserve that fact, not a fake ID.
                scope=[(None,profession)]
            elif allow_partial:
                incomplete_professions.append(pid)
                if observer: observer("profession","error",ValueError("Missing profession inventory"),len(requested))
                scope=[]
            else:
                raise ValueError("Unexpected skill tier list")
            for tid,tier in scope:
                last_phase="skill-tier" if tid is not None else "profession"
                categories=tier.get("categories")
                if allow_partial and categories is None and isinstance(tier.get("recipes"),list):
                    categories=[{"name":tier.get("name"),"recipes":tier["recipes"]}]
                if not isinstance(categories,list) or not all(isinstance(c,dict) for c in categories):
                    if allow_partial:
                        if pid not in incomplete_professions: incomplete_professions.append(pid)
                        if observer: observer(last_phase,"error",ValueError("Unexpected category list"),len(requested))
                        continue
                    raise ValueError("Unexpected category list")
                tier_entry={"skill_tier_id":tid,"name":name(tier.get("name"),locale),"categories":[]}
                for cat in categories:
                    ids=ids_from(cat.get("recipes"),"recipe")
                    label=name(cat.get("name"),locale)
                    tier_entry["categories"].append({"name":label,"recipe_ids":ids})
                    for rid in ids:
                        memberships.setdefault(rid,[]).append({"profession_id":pid,"skill_tier_id":tid,"category":label})
                entry["tiers"].append(tier_entry)
            entry["inventory_status"]="partial" if pid in incomplete_professions else "enumerated"
            inventory.append(entry)
        if not memberships:
            raise ValueError("No API recipes found; no complete export")
        if len(requested)+len(memberships)>request_budget:
            raise ValueError("Request budget cannot cover discovered inventory")
        records=[]
        if observer:
            observer("inventory","progress",None,len(memberships))
        def collect(rid):
            doc=None
            try:
                doc=get(f"/data/wow/recipe/{rid}",rid)
            except TransportError as exc:
                # An index-listed ID remains valid discovery evidence if the
                # individual official resource is missing. All other errors
                # (including 429) abort the run and preserve the previous catalog.
                if not allow_partial or str(exc)!="Upstream HTTP 404": raise
            try:
                if doc is None: raise ValueError("Recipe mechanics unknown")
                record=recipe_record(doc,rid,locale)
            except ValueError:
                if not allow_partial: raise
                record=partial_recipe_record(doc,rid,locale)
            if allow_partial:
                # Missing output is normal for some enchant/services; explicitly
                # track incomplete economics without inventing fields.
                missing=[field for field in ("name","crafted_quantity","reagents") if record[field] is None]
                if not record["outputs"]: missing.append("outputs")
                if missing: record["missing_fields"]=missing
            record["memberships"]=memberships[rid]
            return record
        ids=sorted(memberships)
        if workers==1:
            records=[collect(rid) for rid in ids]
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for offset in range(0,len(ids),workers):
                    records.extend(pool.map(collect,ids[offset:offset+workers]))
        # Retry a bounded set of incomplete exact API IDs in the second locale.
        # Prioritize malformed/missing mechanics before name-only gaps, rotating
        # the name candidates across runs so the same IDs do not starve others.
        if fallback_budget:
            alternate="en_GB" if locale=="de_DE" else "de_DE"
            critical=[r for r in records if r.get("mechanics_issue") or
                      (r["outputs"] and (r["reagents"] is None or r["crafted_quantity"] is None))]
            critical_ids={r["blizzard_recipe_id"] for r in critical}
            names_only=[r for r in records if r["blizzard_recipe_id"] not in critical_ids and not r["name"]]
            service_gaps=[r for r in records if r["blizzard_recipe_id"] not in critical_ids and r["name"] and r["reagents"] is None]
            # Rotate incomplete mechanics too: persistent unsupported IDs must not
            # consume every run's alternate-locale budget.
            if critical:
                offset=int(datetime.now(timezone.utc).timestamp()//21600)*fallback_budget%len(critical)
                critical=critical[offset:]+critical[:offset]
            if names_only:
                offset=int(datetime.now(timezone.utc).timestamp()//21600)*fallback_budget%len(names_only)
                names_only=names_only[offset:]+names_only[:offset]
            if service_gaps:
                offset=int(datetime.now(timezone.utc).timestamp()//21600)*fallback_budget%len(service_gaps)
                service_gaps=service_gaps[offset:]+service_gaps[:offset]
            candidates=(critical+names_only+service_gaps)[:min(fallback_budget,request_budget-len(requested))]
            def repair(original):
                rid=original["blizzard_recipe_id"]
                try:
                    other=recipe_record(get(f"/data/wow/recipe/{rid}",rid,alternate),rid,alternate)
                except TransportError as exc:
                    if str(exc)=="Upstream HTTP 404": return
                    raise
                except ValueError:
                    return
                # A locale change cannot alter an already verified recipe mechanic.
                keys=("spell_id","outputs","crafted_quantity","reagents")
                if any(original.get(k) is not None and original.get(k)!={} and other.get(k) is not None
                       and other.get(k)!={} and original[k]!=other[k] for k in keys):
                    if original.get("mechanics_issue"):
                        original["mechanics_issue_reasons"]=sorted(set(original.get("mechanics_issue_reasons",[])) | {"locale_conflict"})
                    return
                if not original.get("name") and other.get("name"):
                    original["name"]=other["name"]
                    original["name_locale"]=alternate
                # A verified secondary response may fill individual missing fields
                # even if it is not sufficient for an item-producing recipe.
                for k in keys:
                    if original.get(k) is None or original.get(k)=={}:
                        if other.get(k) is not None: original[k]=other[k]
                if other.get("cooldown_limited") is True: original["cooldown_limited"]=True
                if original.get("mechanics_issue") and other["reagents"] is not None and other["outputs"] and other["crafted_quantity"] is not None:
                    original.pop("mechanics_issue",None)
                    original.pop("mechanics_issue_reasons",None)
                # Do not store alternate language item names under the primary locale.
                missing=[k for k in ("name","crafted_quantity","reagents") if original[k] is None]
                if not original["outputs"]: missing.append("outputs")
                if missing: original["missing_fields"]=missing
                else: original.pop("missing_fields",None)
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for offset in range(0,len(candidates),workers):
                    list(pool.map(repair,candidates[offset:offset+workers]))
        unknown_mechanics=[r["blizzard_recipe_id"] for r in records if r.get("mechanics_issue")]
        if observer and unknown_mechanics:
            observer("recipe","progress",ValueError("Recipe mechanics unknown"),len(unknown_mechanics))
        result={"schema_version":1,"source":SOURCE,"namespace":NAMESPACE,"locale":locale,
                "started_at":started,"finished_at":datetime.now(timezone.utc).isoformat(),
                "request_count":len(requested),"inventory_enumerated":True,"game_completeness_verified":False,
                "build":None,"publication_authorized":False,"inventory":inventory,"records":records,
                "incomplete_professions":incomplete_professions,"unknown_mechanics":unknown_mechanics}
        result["content_sha256"]=hashlib.sha256(json.dumps(
            {"inventory":inventory,"records":records,"namespace":NAMESPACE,"locale":locale,
             "incomplete_professions":incomplete_professions,"unknown_mechanics":unknown_mechanics},
            sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()
        return result
    except (ValueError,TypeError,KeyError) as exc:
        if observer:
            observer(last_phase,"error",exc,len(requested))
        raise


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
