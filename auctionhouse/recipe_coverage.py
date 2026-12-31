"""Read-only, bounded direct Blizzard catalog coverage; never claim game completeness."""
from collections import defaultdict
from .recipe_read import current


def coverage(c):
    state,run=current(c)
    if not run:
        from .recipe_sync import state as job_state
        job=job_state(c)
        return {"source":"blizzard_api","namespace":"static-forever-eu","status":job["status"] if job else "pending",
                "game_completeness_verified":False,"build":None}
    expected=defaultdict(set)
    profession_details={}
    for entry in run["inventory"]:
        pid=entry["profession_id"]
        profession_details[pid]={"profession_id":pid,"name":entry.get("name"),
                                 "inventory_status":entry.get("inventory_status","not_recorded")}
        for tier in entry.get("tiers",[]):
            for category in tier.get("categories",[]):
                expected[pid].update(category.get("recipe_ids",[]))
    actual=defaultdict(set)
    fields={key:[] for key in ("name","outputs","crafted_quantity","reagents","mechanics")}
    mechanics={}
    records=c.execute("""SELECT recipe_id,definition,profession_ids FROM blizzard_recipe_records
        WHERE run_id=%s ORDER BY recipe_id""",(run["id"],)).fetchall()
    for r in records:
        rid=r["recipe_id"];d=r["definition"]
        for pid in r["profession_ids"]:
            actual[pid].add(rid)
        for key in ("name","crafted_quantity","reagents"):
            if d.get(key) is None:
                fields[key].append(rid)
        if not d.get("outputs"):
            fields["outputs"].append(rid)
        if d.get("mechanics_issue"):
            fields["mechanics"].append(rid)
            mechanics[str(rid)]=d.get("mechanics_issue_reasons",[])
    professions=[]
    for pid in sorted(set(profession_details)|set(actual)):
        ex,got=expected[pid],actual[pid]
        professions.append({**profession_details.get(pid,{"profession_id":pid,"name":None,"inventory_status":"not_recorded"}),
            "indexed_ids":len(ex),"published_ids":len(got),"missing_ids":sorted(ex-got),
            "unindexed_ids":sorted(got-ex)})
    indexed=set().union(*expected.values())
    published={r["recipe_id"] for r in records}
    items=c.execute("""WITH refs AS (SELECT DISTINCT unnest(item_ids) AS item_id
          FROM blizzard_recipe_records WHERE run_id=%s)
        SELECT r.item_id,coalesce(i.status,'pending') AS api_status,
          (i.name_de IS NOT NULL OR i.name_en IS NOT NULL) AS has_name,
          (i.icon_url IS NOT NULL) AS has_icon
        FROM refs r LEFT JOIN market_items i USING(item_id)
        WHERE i.status IS DISTINCT FROM 'ok' OR (i.name_de IS NULL AND i.name_en IS NULL)
        ORDER BY r.item_id""",(run["id"],)).fetchall()
    publication=c.execute("""SELECT published_at,previous_run_id,run_id,schedule_kind,request_count,
        added_ids,changed_ids,missing_ids,incomplete_professions,unknown_mechanics
        FROM blizzard_recipe_publications WHERE run_id=%s ORDER BY id DESC LIMIT 1""",(run["id"],)).fetchone()
    return {"source":"blizzard_api","namespace":"static-forever-eu","status":state["status"],
        "game_completeness_verified":False,"build":None,"locale":run["locale"],
        "run_id":run["id"],"content_sha256":run["digest"],"captured_at":run["captured_at"].isoformat(),
        "last_success":state["last_success"].isoformat() if state["last_success"] else None,
        "request_count_at_capture":run["requests"],"indexed_ids":len(indexed),
        "published_ids":len(published),"missing_inventory_ids":sorted(indexed-published),
        "unindexed_published_ids":sorted(published-indexed),"professions":professions,
        "missing_fields":fields,"mechanics_reasons":mechanics,"referenced_item_api_gaps":items,
        "last_publication":({**publication,"published_at":publication["published_at"].isoformat()} if publication else None)}
