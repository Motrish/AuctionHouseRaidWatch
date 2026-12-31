"""One-batch direct-purchase opportunities, ranked before pagination.

Use a single immutable recipe run and full market observation. Exact auction
stacks, commodity quantities, known minimum yield and configurable AH fee.
No external calls or database writes on page load.
"""
from .craft_runtime import product,yield_min,MAX_OFFERS
from .craft_constraints import restricted, with_visual_cooldown
from .market_read import PAGE_SIZE,fresh
from .vendor_prices import vendor_offer,purchase_quote,MAX_EXACT_QUANTITY

SORTS={
    "profit":lambda r:r["profit"],
    "roi":lambda r:r["roi"],
    "cost":lambda r:-r["cost"] if r["cost"] is not None else None,
    "price":lambda r:r["price"],
    "units":lambda r:r["units"],
}

def quote(recipe,prices,costs,fee_bps,*,current):
    item=product(recipe)
    count=yield_min(recipe)
    reagents=recipe.get("reagents")
    price,units=prices.get(item,(None,0))
    cooldown=restricted(recipe)
    result={"cooldown_restricted":cooldown,"product":item,"yield":count,"price":price,"units":units,"cost":None,
            "unit_cost":None,"gross":None,"net":None,"profit":None,"roi":None,
            "conditional_profit":None,"status":"unknown"}
    if recipe.get("mechanics_issue") or not item or not count or not reagents:
        return result
    amounts=[costs.get((m["item_id"],m["quantity"])) for m in reagents]
    if any(v is None for v in amounts):
        result["status"]="missing_material"
        return result
    cost=sum(amounts)
    result.update(cost=cost,unit_cost=(cost+count-1)//count,status="no_market")
    if price is None: return result
    if not current:
        result["status"]="stale"
        return result
    gross=price*count
    net=gross*(10000-fee_bps)//10000
    if cooldown:
        result.update(gross=gross,net=net,conditional_profit=net-cost,status="cooldown")
        return result
    profit=net-cost
    result.update(gross=gross,net=net,profit=profit,roi=round(profit/cost*100,2) if cost else None,
                  status="profitable" if profit>0 else "unprofitable")
    return result

def direct_purchase_costs(c,shot,pairs,vendor_lookup=vendor_offer):
    """Reusable bounded one-craft quotes for the ranking and profession portal."""
    costs={}; vendor_used=set()
    if not shot:
        return costs,vendor_used
    sid=shot["observation_id"]
    pairs=sorted(set(pairs))
    vendors={i:vendor_lookup(i) for i in {i for i,_ in pairs} if vendor_lookup}
    vendors={i:o for i,o in vendors.items() if o}
    exact=[(i,q) for i,q in pairs if q<=MAX_EXACT_QUANTITY or i in vendors]
    large=[(i,q) for i,q in pairs if q>MAX_EXACT_QUANTITY and i not in vendors]
    if large:
        # Large AH-only quantities retain the bounded, disclosed prefix curve.
        # Pay the full auction stack; commodities can be bought individually.
        results=c.execute("""WITH needs AS (
            SELECT * FROM unnest(%s::integer[],%s::bigint[]) AS n(item_id,amount)
          )
          SELECT n.item_id,n.amount, q.cost FROM needs n CROSS JOIN LATERAL (
            SELECT CASE WHEN sum(quantity)>=n.amount THEN sum(
                CASE WHEN route='commodity' THEN least(quantity,n.amount-prior)*unit_price::numeric
                     ELSE buyout_total::numeric END) END AS cost
            FROM (
              SELECT b.*,coalesce(sum(quantity) OVER (
                ORDER BY effective,auction_id,route ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING),0) AS prior
              FROM (
                SELECT o.route,o.auction_id,o.quantity,o.buyout_total,o.unit_price,ceil(o.buyout_total::numeric/o.quantity) AS effective
                FROM full_market_offers o JOIN full_market_variant_history v USING(observation_id,item_id,variant_key)
                WHERE o.observation_id=%s AND o.item_id=n.item_id AND o.buyout_total IS NOT NULL AND v.variant='{}'
                ORDER BY effective,o.auction_id,o.route LIMIT %s
              ) b
            ) curve WHERE prior<n.amount
          ) q WHERE q.cost IS NOT NULL""",([i for i,_ in large],[q for _,q in large],sid,MAX_OFFERS)).fetchall()
        costs={(r["item_id"],r["amount"]):int(r["cost"]) for r in results}
    if exact:
        # One bounded book per distinct item for all exact quotes, rather than
        # fetching or sorting the same auctions for every recipe amount.
        books={i:[] for i,_ in exact}
        offers=c.execute("""SELECT n.item_id,b.route,b.quantity,b.unit_price,b.buyout_total
            FROM unnest(%s::integer[]) AS n(item_id) CROSS JOIN LATERAL (
            SELECT o.route,o.quantity,o.unit_price,o.buyout_total,o.auction_id,ceil(o.buyout_total::numeric/o.quantity) AS effective
            FROM full_market_offers o JOIN full_market_variant_history v USING(observation_id,item_id,variant_key)
            WHERE o.observation_id=%s AND o.item_id=n.item_id AND o.buyout_total IS NOT NULL AND v.variant='{}'
            ORDER BY ceil(o.buyout_total::numeric/o.quantity),o.auction_id,o.route LIMIT %s
            ) b ORDER BY n.item_id,b.effective,b.auction_id,b.route""",(sorted(books),sid,MAX_OFFERS))
        for o in offers:
            books[o["item_id"]].append(o)
        for i,q in exact:
            mixed=purchase_quote(books[i],q,vendors.get(i))
            if mixed is None:
                continue
            costs[i,q]=mixed["cost"]
            if mixed["vendor_quantity"]:
                vendor_used.add((i,q))
    return costs,vendor_used

def opportunities(c,run,shot,args,fee_bps,vendor_lookup=vendor_offer):
    page=max(1,min(100000,int(args.get("page") or 1)))
    prof=max(0,min(2147483647,int(args.get("profession") or 0)))
    status=args.get("status","profitable")
    if status not in {"all","profitable","unprofitable","incomplete","cooldown"}: status="profitable"
    sort=args.get("sort","profit")
    if sort not in SORTS: sort="profit"
    query=str(args.get("q",""))[:100].strip().casefold()
    if not run:
        return [],0,page,prof,status,sort
    records=c.execute("""SELECT r.recipe_id,r.definition,v.lines AS visual_lines FROM blizzard_recipe_records r
      LEFT JOIN blizzard_recipe_visuals v USING(recipe_id)
      WHERE r.run_id=%s AND (%s=0 OR %s=ANY(r.profession_ids)) ORDER BY r.recipe_id LIMIT 10000""",(run["id"],prof,prof)).fetchall()
    ids={product(r["definition"]) for r in records}
    ids.discard(None)
    names={r["item_id"]:r for r in c.execute("SELECT item_id,name_de,name_en FROM market_items WHERE item_id=ANY(%s)",(list(ids),))}
    def label(r):
        d=r["definition"]; item=product(d); info=names.get(item,{})
        return d.get("name") or info.get("name_de") or info.get("name_en") or f"Rezept #{r['recipe_id']}"
    if query:
        records=[r for r in records if query in label(r).casefold() or query==str(r["recipe_id"]) or query==str(product(r["definition"])) or
                 any(query in (names.get(product(r["definition"]),{}).get(k) or "").casefold() for k in ("name_de","name_en"))]
    pairs=sorted({(m["item_id"],m["quantity"]) for r in records for m in r["definition"].get("reagents") or []})
    costs={}; prices={}; vendor_used=set()
    if shot and records:
        sid=shot["observation_id"]
        prices={r["item_id"]:(r["minimum_unit_price"],int(r["buyable_units"])) for r in c.execute("""
            SELECT item_id,minimum_unit_price,buyable_units FROM full_market_variant_history WHERE observation_id=%s
               AND variant='{}' AND item_id=ANY(%s) AND minimum_unit_price IS NOT NULL""",(sid,list(ids)))}
        costs,vendor_used=direct_purchase_costs(c,shot,pairs,vendor_lookup)
    rows=[]
    for r in records:
        d=r["definition"]; item=product(d); info=names.get(item,{})
        result=quote(with_visual_cooldown(d,r.get("visual_lines")),prices,costs,fee_bps,current=fresh(shot))
        result.update(vendor_materials=sum((m["item_id"],m["quantity"]) in vendor_used for m in d.get("reagents") or []),recipe_id=r["recipe_id"],definition=d,name=label(r),recipe_name=d.get("name"),
                      product_name=info.get("name_de") or info.get("name_en") or (f"Item #{item}" if item else None),
                      memberships=d["memberships"])
        if status=="all" or result["status"]==status or (status=="cooldown" and result["cooldown_restricted"]) or (status=="incomplete" and result["status"] not in {"profitable","unprofitable"}):
            rows.append(result)
    key=(lambda r:r["conditional_profit"]) if status=="cooldown" and sort=="profit" else SORTS[sort]
    rows.sort(key=lambda r:(key(r) is not None,key(r) if key(r) is not None else 0,-r["recipe_id"]),reverse=True)
    total=len(rows)
    return rows[(page-1)*PAGE_SIZE:page*PAGE_SIZE],total,page,prof,status,sort
