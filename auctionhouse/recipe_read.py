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
    return c.execute("""SELECT recipe_id,definition->>'name' AS name,%s=ANY(output_ids) AS produces
        FROM blizzard_recipe_records WHERE run_id=%s AND item_ids @> ARRAY[%s]::integer[] ORDER BY produces DESC,recipe_id LIMIT 100""",
        (item_id,run_id,item_id)).fetchall()

def recipe(c,run_id,recipe_id):
    row=c.execute("SELECT * FROM blizzard_recipe_records WHERE run_id=%s AND recipe_id=%s",(run_id,recipe_id)).fetchone()
    return row if isinstance(row,dict) else None

def names(c,ids):
    return {r["item_id"]:{**r,"icon_url":icon_path(r["item_id"])} for r in c.execute("SELECT item_id,name_de,name_en FROM market_items WHERE item_id=ANY(%s)",(list(ids),))}
