"""Local merchant evidence, separately attributed from Blizzard market/recipe data."""
import json
from pathlib import Path
from fractions import Fraction

DATA = json.loads((Path(__file__).parent / "data" / "vendor_offers.json").read_text(encoding="utf-8"))
MAX_EXACT_QUANTITY = 256

def _eligible(o):
    return (o.get("alliance") is True and o.get("stock") == "unlimited"
            and not o.get("condition")
            and type(o.get("bundle")) is int and 1 <= o["bundle"] <= 1000
            and type(o.get("copper")) is int and o["copper"] > 0)

def _units(o):
    return o.get("bundle", 1)

def unit_price(o):
    """Copper per item, rounded up for display only."""
    b = _units(o)
    return (o["copper"] + b - 1) // b

def vendor_sources(item_id):
    """Display all known evidence, including offers ineligible for calculation."""
    if type(item_id) is not int or DATA.get("scope") != "forever-eu-pve-alliance":
        return []
    return [{**o, "checked": DATA["checked"], "eligible": _eligible(o),
             "unit_price": unit_price(o) if o.get("copper") and o.get("bundle") else None}
            for o in DATA["items"].get(str(item_id), []) if o.get("alliance") is not False]

def vendor_offer(item_id):
    """Best documented unrestricted Alliance unit reference (pack size retained)."""
    return min((o for o in vendor_sources(item_id) if o["eligible"]),
               key=lambda o: (Fraction(o["copper"], o["bundle"]), o["copper"]), default=None)

def vendor_coverage():
    ids = [int(i) for i in DATA["items"]]
    return {"known": sum(bool(vendor_sources(i)) for i in ids),
            "priced": sum(vendor_offer(i) is not None for i in ids)}

def lowest_purchase(offer, ah_unit, current):
    """Compare reference unit prices, never claim purchases of fractional bundles."""
    if not offer:
        return None
    if current and ah_unit is not None and ah_unit * _units(offer) < offer["copper"]:
        return {"price": ah_unit, "source": "AH"}
    return {"price": unit_price(offer), "source": "Händler"}

def _vendor_fill(remaining, vendor):
    pack = _units(vendor)
    packs = (max(0, remaining) + pack - 1) // pack
    return packs * vendor["copper"], packs * pack

def _result(amount, ah_cost, ah_quantity, takes, vendor=None):
    if vendor is None and ah_quantity < amount:
        return None
    vc, vq = _vendor_fill(amount - ah_quantity, vendor) if vendor else (0, 0)
    return {"cost": ah_cost + vc, "ah_cost": ah_cost, "ah_quantity": ah_quantity,
            "vendor_quantity": vq, "vendor_cost": vc, "surplus": ah_quantity + vq - amount,
            "takes": list(takes)}

def _better(candidate, best):
    return candidate is not None and (best is None or
            (candidate["cost"], candidate["surplus"], candidate["ah_quantity"]) <
            (best["cost"], best["surplus"], best["ah_quantity"]))

def _exact(rows, amount, vendor):
    # Commodity unit cost curve: all cheaper units before more expensive units.
    commodities = sorted(((idx, o) for idx,o in enumerate(rows)
                          if o["quantity"] and o["route"] == "commodity"),
                         key=lambda r: (r[1]["unit_price"], r[0]))
    costs = [0]
    for _, o in commodities:
        for _ in range(min(o["quantity"], amount - len(costs) + 1)):
            costs.append(costs[-1] + o["unit_price"])
        if len(costs) > amount:
            break
    # For each residual, choose the cheapest mix of commodity units and whole
    # merchant packs. Retain the actual quantity bought, not just consumed.
    fill = []
    for need in range(amount + 1):
        if vendor is None:
            fill.append((costs[need],0,need) if need < len(costs) else None)
            continue
        choices = []
        for k in range(min(need, len(costs) - 1) + 1):
            vc, vq = _vendor_fill(need - k, vendor)
            choices.append((costs[k] + vc, k + vq - need, k))
        fill.append(min(choices))
    # Bounded 0/1 knapsack for regular stacks. Cap the state at target quantity;
    # overbuy is tracked separately for shopping lists and inventory reuse.
    book = {0: (0, 0, ())}
    # A positive-cost optimum never needs more than ceil(target / stack size)
    # identical-size stacks. Prune only dominated rows inside the bounded book.
    groups={}
    for idx,o in enumerate(rows):
        if o["quantity"] and o["route"] != "commodity":
            groups.setdefault(min(amount,o["quantity"]),[]).append((idx,o))
    candidates=[]
    for size,group in groups.items():
        group.sort(key=lambda pair:(pair[1]["buyout_total"],pair[1]["quantity"],pair[0]))
        candidates.extend(group[:(amount+size-1)//size])
    for idx, o in sorted(candidates):
        for qty, (cost, actual, picks) in list(book.items()):
            if qty == amount:
                continue
            q = min(amount, qty + o["quantity"])
            candidate = (cost + o["buyout_total"], actual + o["quantity"], picks + (idx,))
            previous = book.get(q)
            if previous is None or candidate[:2] < previous[:2]:
                book[q] = candidate
    best, selection = None, None
    for qty, (cost, actual, picks) in book.items():
        option=fill[amount - qty]
        if option is None:
            continue
        _, _, k = option
        result = _result(amount, cost + costs[k], actual + k, [], vendor)
        if _better(result, best):
            best, selection = result, (picks,k)
    if best is None:
        return None
    picks, k = selection
    best["takes"] = [(idx, rows[idx]["quantity"]) for idx in picks]
    for idx, o in commodities:
        take = min(k, o["quantity"])
        if take:
            best["takes"].append((idx,take))
            k -= take
        if not k:
            break
    return best

def _curve(rows, amount, vendor):
    """Bounded prefix heuristic for very large quantities."""
    best = _result(amount, 0, 0, [], vendor)
    paid, bought, takes = 0, 0, []
    for idx, row in enumerate(rows):
        rem = amount - bought
        if rem <= 0:
            break
        available = row["quantity"]
        if not available:
            continue
        take = min(rem, available) if row["route"] == "commodity" else available
        if vendor:
            # Try endpoints at which a whole merchant pack can be avoided.
            if row["route"] == "commodity":
                pack = _units(vendor)
                first = rem % pack or pack
                candidates = {take}
                if first <= take:
                    candidates.update((first, first + ((take-first)//pack)*pack))
                for q in candidates:
                    candidate = _result(amount, paid+q*row["unit_price"], bought+q, takes+[(idx,q)], vendor)
                    if _better(candidate,best):
                        best = candidate
            elif row["buyout_total"] >= _vendor_fill(min(rem,take), vendor)[0]:
                continue  # never cheaper than filling those units with merchant packs
        cost = take * row["unit_price"] if row["route"] == "commodity" else row["buyout_total"]
        paid += cost
        bought += take
        takes.append((idx,take))
        candidate = _result(amount,paid,bought,takes,vendor)
        if _better(candidate,best):
            best = candidate
    return best

def purchase_quote(rows, amount, vendor=None):
    """Price complete purchases, with no fractional merchant or auction stacks.

    Exact across the supplied bounded AH book and chosen merchant offer for up
    to MAX_EXACT_QUANTITY units. Larger requests use a disclosed bounded curve;
    neither is a claim of market-wide optimality or current merchant stock.
    """
    if amount <= 0:
        return _result(0,0,0,[],vendor)
    if amount <= MAX_EXACT_QUANTITY:
        return _exact(rows,amount,vendor)
    return _curve(rows,amount,vendor)
