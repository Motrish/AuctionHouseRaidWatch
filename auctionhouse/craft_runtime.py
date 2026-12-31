"""Conservative bounded buy/craft planner using exact stacks and one market observation."""
from copy import deepcopy
from math import ceil
from .market_read import fresh
from .vendor_prices import purchase_quote, vendor_offer, unit_price
from .craft_constraints import restricted, with_visual_cooldown

MAX_ITEMS=80
MAX_OFFERS=250
MAX_NODES=300
MAX_DEPTH=5

def product(recipe):
    outputs=recipe.get("outputs") or {}
    return outputs.get("alliance_crafted_item") or outputs.get("crafted_item")


def yield_min(recipe):
    qty=recipe.get("crafted_quantity")
    return qty["minimum"] if qty else None


def plan_recipe(recipe, quantity, lookup, alternatives, *, mode="best", fee_bps=500, price=None, is_fresh=False, vendor_lookup=None):
    if type(quantity) is not int or not 1<=quantity<=10000 or mode not in {"buy","best"} or not 0<=fee_bps<=10000:
        raise ValueError("Invalid craft request")
    root_restricted=restricted(recipe)
    root_yield=yield_min(recipe)
    if root_restricted and (not root_yield or quantity>root_yield):
        return {"complete":False,"cooldown_restricted":True,
                "reason":"Abklingzeit/Transmutation: nur ein Craft pro Berechnung, sofern der Cooldown bereit ist."}
    visits=[0]
    cache={}
    def inventory(item):
        if item not in cache:
            if len(cache)>=MAX_ITEMS:
                raise ValueError("Material graph exceeds bound")
            cache[item]=lookup(item)
        return deepcopy(cache[item])
    def purchase(item, amount, state):
        rem=amount
        stock=state["stock"].get(item,0)
        use=min(rem,stock)
        rem-=use
        state["stock"][item]=stock-use
        cost=0
        node={"item_id":item,"quantity":amount,"method":"buy","cost":0,"children":[]}
        if rem:
            rows=state["book"].setdefault(item,inventory(item))
            vendor=vendor_lookup(item) if vendor_lookup else None
            quote=purchase_quote(rows,rem,vendor)
            if quote is None:
                return None
            for idx,take in quote["takes"]:
                rows[idx]["quantity"]-=take
            state["stock"][item]+=quote["surplus"]
            cost=quote["cost"]
            if quote["ah_quantity"]:
                line=state["purchases"].setdefault((item,"ah"),{"item_id":item,"quantity":0,"cost":0})
                line["quantity"]+=quote["ah_quantity"]
                line["cost"]+=quote["ah_cost"]
            if quote["vendor_quantity"]:
                line=state["purchases"].setdefault((item,"vendor"),{"item_id":item,"quantity":0,"cost":0,
                    "source":"vendor","vendor":vendor["vendor"],"location":vendor["location"],
                    "source_url":vendor["source"],"unit_price":unit_price(vendor),
                    "bundle":vendor.get("bundle",1),"bundle_price":vendor["copper"]})
                line["quantity"]+=quote["vendor_quantity"]
                line["cost"]+=quote["vendor_cost"]
                node.update(vendor_quantity=quote["vendor_quantity"],ah_quantity=quote["ah_quantity"])
        node["cost"]=cost
        return node

    def craft(r, amount, state, ancestors, level):
        qty=yield_min(r)
        output=product(r)
        if r.get("mechanics_issue") or not qty or not r.get("reagents") or not output or output in ancestors or level>MAX_DEPTH:
            return None
        batches=ceil(amount/qty)
        if restricted(r) and (level>0 or batches>1):
            return None
        if batches>10000:
            return None
        children=[]
        for reagent in r["reagents"]:
            required=reagent["quantity"]*batches
            if required>1000000:
                return None
            child=fulfill(reagent["item_id"],required,state,ancestors|{output},level+1)
            if child is None:
                return None
            children.append(child)
        state["stock"][output]=state["stock"].get(output,0)+batches*qty-amount
        return {"item_id":output,"recipe_id":r["blizzard_recipe_id"],"quantity":amount,
                "produced":batches*qty,"batches":batches,"method":"craft","children":children,
                "cost":sum(c["cost"] for c in children)}

    def fulfill(item, amount, state, ancestors, level):
        visits[0]+=1
        if visits[0]>MAX_NODES:
            raise ValueError("Material calculation exceeds bound")
        if amount<=0:
            return None
        options=[]
        direct=deepcopy(state)
        node=purchase(item,amount,direct)
        if node is not None:
            options.append((node,direct))
        if mode=="best" and level<=MAX_DEPTH and item not in ancestors:
            for r in alternatives.get(item,[])[:5]:
                if restricted(r):
                    continue  # cooldown availability and opportunity cost are unknown
                trial=deepcopy(state)
                # Reuse both overbought and previously crafted material first.
                use=min(amount,trial["stock"].get(item,0))
                trial["stock"][item]=trial["stock"].get(item,0)-use
                if use==amount:
                    candidate={"item_id":item,"quantity":amount,"method":"stock","cost":0,"children":[]}
                else:
                    candidate=craft(r,amount-use,trial,ancestors,level)
                    if candidate:
                        candidate["quantity"]=amount
                if candidate is not None:
                    options.append((candidate,trial))
        if not options:
            return None
        node,chosen=min(options,key=lambda x:x[0]["cost"])
        state.update(chosen)
        return node

    state={"stock":{},"book":{},"purchases":{}}
    node=craft(recipe,quantity,state,set(),0)
    if node is None:
        return {"complete":False,"cooldown_restricted":root_restricted,
                "reason":"Unbekannte Rezeptmechanik oder nicht genügend belegte AH-/Händlerangebote. Transmutationen und Rezepte mit Abklingzeit werden nicht automatisch als Zwischenprodukte hergestellt."}
    cost=node["cost"]
    units=node["produced"]
    gross=price*units if price is not None and is_fresh else None
    net=gross*(10000-fee_bps)//10000 if gross is not None else None
    return {"complete":True,"tree":node,"purchases":list(state["purchases"].values()),
            "surplus":{i:q for i,q in state["stock"].items() if q},"cost":cost,"produced":units,
            "unit_cost":(cost+units-1)//units,"gross":gross,"net":net,"profit":net-cost if net is not None and not root_restricted else None,
            "cooldown_restricted":root_restricted,
            "conditional_profit":net-cost if net is not None and root_restricted else None,
            "fee_bps":fee_bps,"break_even":(cost*10000+(10000-fee_bps)*units-1)//((10000-fee_bps)*units) if fee_bps<10000 else None,
            "roi":round((net-cost)/cost*100,2) if net is not None and cost and not root_restricted else None,
            "margin":round((net-cost)/net*100,2) if net and not root_restricted else None,"fresh":is_fresh}



def output_price(c,sid,item,basis):
    """Match the same unmodified item variant used by purchase and ranking.

    Other variants may carry different properties. Do not mix their prices
    into a recipe whose exact output variant is not recorded.
    """
    if not item:
        return None
    if basis=="minimum":
        row=c.execute("""SELECT minimum_unit_price AS price FROM full_market_variant_history
            WHERE observation_id=%s AND item_id=%s AND variant='{}'""",(sid,item)).fetchone()
    elif basis=="market":
        # Weighted nearest-rank median, without expanding stacks into units.
        row=c.execute("""WITH prices AS (
            SELECT ceil(o.buyout_total::numeric/o.quantity)::bigint AS price,sum(o.quantity) AS units
            FROM full_market_offers o JOIN full_market_variant_history v USING(observation_id,item_id,variant_key)
            WHERE o.observation_id=%s AND o.item_id=%s AND o.buyout_total IS NOT NULL AND v.variant='{}'
            GROUP BY 1
        ), cumulative AS (
            SELECT price,sum(units) OVER (ORDER BY price) AS running,sum(units) OVER () AS total FROM prices
        ) SELECT price FROM cumulative WHERE running*2>=total ORDER BY price LIMIT 1""",(sid,item)).fetchone()
    else:
        raise ValueError("Invalid price basis")
    return row["price"] if row else None

def calculate(c,shot,recipe,run_id,quantity,mode,fee_bps,basis="minimum",vendor_lookup=vendor_offer):
    if not shot:
        return {"complete":False,"reason":"Kein vollständiger Marktsnapshot verfügbar"}
    # One repeatable-read transaction should be held by the HTTP caller. No upstream calls.
    sid=shot["observation_id"]
    visual=c.execute("SELECT lines FROM blizzard_recipe_visuals WHERE recipe_id=%s",
                     (recipe["blizzard_recipe_id"],)).fetchone()
    recipe=with_visual_cooldown(recipe,visual.get("lines") if visual else None)
    def lookup(item):
        return c.execute("""SELECT route,quantity,unit_price,buyout_total FROM full_market_offers
          WHERE observation_id=%s AND item_id=%s AND buyout_total IS NOT NULL
            AND variant_key IN (SELECT variant_key FROM full_market_variant_history WHERE observation_id=%s AND item_id=%s AND variant='{}')
          ORDER BY ceil(buyout_total::numeric/quantity),auction_id,route LIMIT %s""",(sid,item,sid,item,MAX_OFFERS)).fetchall()
    # Restrict alternative expansion to a bounded reachable graph.
    alternatives={}
    frontier={r["item_id"] for r in recipe.get("reagents") or []}
    seen=set()
    if mode=="best":
        for _ in range(MAX_DEPTH):
            frontier-=seen
            if not frontier:
                break
            if len(seen|frontier)>MAX_ITEMS:
                return {"complete":False,"reason":"Materialgraph zu groß"}
            seen|=frontier
            rows=c.execute("""SELECT r.definition,v.lines AS visual_lines FROM blizzard_recipe_records r
                    LEFT JOIN blizzard_recipe_visuals v USING(recipe_id)
                    WHERE r.run_id=%s AND r.output_ids && %s::integer[]
                    ORDER BY r.recipe_id LIMIT 501""",(run_id,list(frontier))).fetchall()
            if len(rows)>500:
                return {"complete":False,"reason":"Zu viele Rezeptvarianten"}
            frontier=set()
            for row in rows:
                r=with_visual_cooldown(row["definition"],row.get("visual_lines")); item=product(r)
                if restricted(r): continue
                if item in seen and not r.get("mechanics_issue"):
                    alternatives.setdefault(item,[]).append(r)
                    frontier.update(m["item_id"] for m in r.get("reagents") or [])
    output=product(recipe)
    price=output_price(c,sid,output,basis)
    try:
        return {**plan_recipe(recipe,quantity,lookup,alternatives,mode=mode,fee_bps=fee_bps,price=price,is_fresh=fresh(shot),vendor_lookup=vendor_lookup),
                "observation_id":sid,"recipe_run_id":run_id,"basis":basis}
    except ValueError as exc:
        return {"complete":False,"reason":str(exc)}
