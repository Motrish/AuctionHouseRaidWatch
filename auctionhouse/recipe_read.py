"""Read-only direct Blizzard recipe portal queries."""
from psycopg.types.json import Jsonb
from .acquisition import recipe_source, recipe_source_entries, recipe_source_kinds
from .recipe_sync import state
from .craft_runtime import product
from .market_read import PAGE_SIZE
from .local_assets import icon_path
from .recipe_visuals import card, referenced_ids

def current(c):
    row=state(c)
    if not isinstance(row,dict) or not row.get("run_id"):
        return None,None
    run=c.execute("SELECT * FROM blizzard_recipe_runs WHERE id=%s",(row["run_id"],)).fetchone()
    return row,run

def list_recipes(c,run_id,args):
    try:
        page=max(1,min(100000,int(args.get("page") or 1)))
        prof=max(0,min(2147483647,int(args.get("profession") or 0)))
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
            r.definition->'crafted_quantity'='null'::jsonb OR r.definition->'reagents'='null'::jsonb OR r.definition->>'mechanics_issue'='true')"""
    if args.get("mechanics")=="1":
        where+=" AND r.definition->>'mechanics_issue'='true'"
    output=args.get("output","")
    if output=="item":
        where+=" AND cardinality(r.output_ids)>0"
    elif output=="no_item":
        where+=" AND cardinality(r.output_ids)=0"
    category=str(args.get("category",""))[:250]
    if category:
        where+=" AND EXISTS (SELECT 1 FROM jsonb_array_elements(r.definition->'memberships') m WHERE m->>'category'=%s AND (%s=0 OR m->>'profession_id'=%s::text))"
        params+= (category,prof,prof)
    source=args.get("source","")
    if source=="unknown" or source in recipe_source_kinds():
        # Match only curated exact spell or exact product+name where there is
        # no spell; a mismatching known spell cannot inherit a source.
        exists="""EXISTS (SELECT 1 FROM jsonb_to_recordset(%s::jsonb)
            AS a(spell_id int, output_id int, names text[], kinds text[])
            WHERE ((r.definition->>'spell_id'=a.spell_id::text AND
                  (cardinality(r.output_ids)=0 OR a.output_id=ANY(r.output_ids)))
               OR (r.definition->>'spell_id' IS NULL AND a.output_id=ANY(r.output_ids)
                   AND r.definition->>'name'=ANY(a.names)))
              AND (%s='unknown' OR %s=ANY(a.kinds)))"""
        where+=" AND "+("NOT " if source=="unknown" else "")+exists
        params+=(Jsonb(recipe_source_entries()),source,source)
    total=c.execute("SELECT count(*) AS n"+where,params).fetchone()["n"]
    records=c.execute("SELECT r.recipe_id,r.definition,CASE WHEN prior.recipe_id IS NULL THEN 'new' WHEN prior.digest<>r.digest THEN 'changed' ELSE 'unchanged' END AS revision_status"+where+" ORDER BY lower(coalesce(r.definition->>'name','')),r.recipe_id LIMIT %s OFFSET %s",
                     (*params,PAGE_SIZE,(page-1)*PAGE_SIZE)).fetchall()
    for r in records:
        r["product"]=product(r["definition"])
        r["source_kinds"]=sorted({source["kind"] for source in recipe_source(r["definition"])["sources"]})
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
                "definition":d,"produces":produces,"quantity":quantity,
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
    cards,lookup=recipe_cards(c,related,shot,run["id"])
    return {"produced":[r for r in related if r["produces"]],
            "reagents":[r for r in related if r["quantity"] is not None],
            "run":run,"names":lookup,"cards":cards}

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

def recipe_cards(c,rows,shot=None,run_id=None,*,prefer_output_quality=False):
    """Batch all recipe display references and cached visual info, no HTTP I/O."""
    if not rows:
        return {},{}
    ids={i for r in rows for i in referenced_ids(r["definition"])}
    ids.update(i for r in rows for i in r.get("output_ids",[]))
    # Match only a unique learning item and unique current recipe for that product.
    # The explicit API preview relationship is independent of AH prices.
    inferred={}
    outputs={product(r["definition"]) for r in rows}-{None}
    if run_id and outputs:
        candidates=c.execute("""SELECT i.item_id,(i.tooltip->>'teaches_item_id')::integer AS output_id
          FROM market_items i WHERE i.tooltip->>'teaches_item_id'=ANY(%s)""",(list(map(str,outputs)),)).fetchall()
        counts=c.execute("""SELECT u AS output_id,count(*) AS n FROM blizzard_recipe_records r,unnest(r.output_ids) u
          WHERE r.run_id=%s AND u=ANY(%s) GROUP BY u""",(run_id,list(outputs))).fetchall()
        unique={r["output_id"] for r in counts if r["n"]==1}
        for out in unique:
            matches=[r["item_id"] for r in candidates if r["output_id"]==out]
            if len(matches)==1:
                inferred[out]=matches[0]
                ids.add(matches[0])
    lookup=names(c,ids,shot)
    rids=[r["recipe_id"] for r in rows]
    cached={r["recipe_id"]:r for r in c.execute("""SELECT recipe_id,spell_id,lines,(body IS NOT NULL) AS cached
        FROM blizzard_recipe_visuals WHERE recipe_id=ANY(%s)""",(rids,)).fetchall()}
    return {r["recipe_id"]:card(r["recipe_id"],r["definition"],lookup,cached.get(r["recipe_id"]),inferred.get(product(r["definition"])),prefer_output_quality=prefer_output_quality) for r in rows},lookup
