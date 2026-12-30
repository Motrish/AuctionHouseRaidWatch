"""Read-only direct Blizzard recipe portal queries."""
from .recipe_sync import state
from .craft_runtime import product
from .market_read import PAGE_SIZE
from .local_assets import icon_path

def current(c):
    row=state(c)
    if not isinstance(row,dict) or not row.get("run_id"):
        return None,None
    run=c.execute("SELECT * FROM blizzard_recipe_runs WHERE id=%s",(row["run_id"],)).fetchone()
    return row,run

def list_recipes(c,run_id,args):
    try:
        page=max(1,min(100000,int(args.get("page") or 1)))
        prof=max(0,int(args.get("profession") or 0))
    except (ValueError,TypeError):
        page,prof=1,0
    q=str(args.get("q",""))[:100].strip()
    pattern="%"+q.replace("\\","\\\\").replace("%","\\%").replace("_","\\_")+"%"
    change_filter=args.get("change","")
    if change_filter not in {"new","changed"}: change_filter=""
    incomplete=args.get("incomplete","")=="1"
    prev=c.execute("SELECT id FROM blizzard_recipe_runs WHERE id<%s ORDER BY id DESC LIMIT 1",(run_id,)).fetchone()
    previous_id=prev["id"] if prev else 0
    params=(previous_id,run_id,prof,prof,q,q,pattern,q,pattern,pattern,change_filter,change_filter,change_filter,incomplete)
    where=""" FROM blizzard_recipe_records r LEFT JOIN blizzard_recipe_records prior ON prior.run_id=%s AND prior.recipe_id=r.recipe_id WHERE r.run_id=%s AND (%s=0 OR %s=ANY(r.profession_ids))
        AND (%s='' OR r.recipe_id::text=%s OR r.definition->>'name' ILIKE %s OR
          EXISTS(SELECT 1 FROM market_items i WHERE i.item_id=ANY(r.item_ids) AND
             (i.item_id::text=%s OR i.name_de ILIKE %s OR i.name_en ILIKE %s)))
        AND (%s='' OR (%s='new' AND prior.recipe_id IS NULL) OR (%s='changed' AND prior.digest<>r.digest))
        AND (NOT %s OR r.definition->>'name' IS NULL OR r.definition->'outputs'='{}'::jsonb OR
            r.definition->'crafted_quantity'='null'::jsonb OR r.definition->'reagents'='null'::jsonb)"""
    total=c.execute("SELECT count(*) AS n"+where,params).fetchone()["n"]
    records=c.execute("SELECT r.recipe_id,r.definition,CASE WHEN prior.recipe_id IS NULL THEN 'new' WHEN prior.digest<>r.digest THEN 'changed' ELSE 'unchanged' END AS revision_status"+where+" ORDER BY lower(coalesce(r.definition->>'name','')),r.recipe_id LIMIT %s OFFSET %s",
                     (*params,PAGE_SIZE,(page-1)*PAGE_SIZE)).fetchall()
    for r in records:
        r["product"]=product(r["definition"])
    return records,total,page,prof

def by_item(c,run_id,item_id):
    # item_ids is the indexed union of reagents and outputs. Inspect the
    # actual reagent entries: an output-only recipe is not a reagent use.
    rows=c.execute("""SELECT recipe_id,definition,profession_ids,output_ids
        FROM blizzard_recipe_records WHERE run_id=%s AND item_ids @> ARRAY[%s]::integer[]
        ORDER BY lower(coalesce(definition->>'name','')),recipe_id""",
        (run_id,item_id)).fetchall()
    related=[]
    for row in rows:
        d=row["definition"]
        quantity=next((r["quantity"] for r in d.get("reagents") or [] if r["item_id"]==item_id),None)
        produces=item_id in row["output_ids"]
        if produces or quantity is not None:
            related.append({"recipe_id":row["recipe_id"],"name":d.get("name"),
                "produces":produces,"quantity":quantity,
                "profession_ids":row["profession_ids"],"output_ids":row["output_ids"]})
    return related


def item_relationships(c,run,item_id,shot=None):
    if not run:
        return {"produced":[],"reagents":[],"run":None,"names":{}}
    related=by_item(c,run["id"],item_id)
    professions={p["profession_id"]:p.get("name") or f"Beruf #{p['profession_id']}"
                 for p in run["inventory"]}
    for r in related:
        r["professions"]=[professions.get(pid,f"Beruf #{pid}") for pid in r["profession_ids"]]
    return {"produced":[r for r in related if r["produces"]],
            "reagents":[r for r in related if r["quantity"] is not None],
            "run":run,"names":names(c,{i for r in related for i in r["output_ids"]},shot)}

def recipe(c,run_id,recipe_id):
    row=c.execute("SELECT * FROM blizzard_recipe_records WHERE run_id=%s AND recipe_id=%s",(run_id,recipe_id)).fetchone()
    return row if isinstance(row,dict) else None

def names(c,ids,shot=None):
    """Batch the local item cards, including description and same-snapshot price."""
    ids=sorted(set(ids))
    if not ids:
        return {}
    rows=c.execute("""SELECT i.item_id,i.name_de,i.name_en,i.category,i.quality,i.tooltip,h.market
        FROM market_items i LEFT JOIN full_market_item_history h
          ON h.item_id=i.item_id AND h.observation_id=%s
        WHERE i.item_id=ANY(%s)""",(shot["id"] if shot else 0,ids))
    return {r["item_id"]:{**r,"name":r["name_de"] or r["name_en"] or f"Item #{r['item_id']}",
            "category_label":r["category"] or "","icon_url":icon_path(r["item_id"])} for r in rows}


def calculation_item_ids(result):
    """All item references on the rendered material tree, including intermediates."""
    ids={r["item_id"] for r in result.get("purchases",[])}
    ids.update(result.get("surplus",{}))
    pending=[result["tree"]] if result.get("tree") else []
    while pending:
        node=pending.pop()
        ids.add(node["item_id"])
        pending.extend(node.get("children") or [])
    return ids
