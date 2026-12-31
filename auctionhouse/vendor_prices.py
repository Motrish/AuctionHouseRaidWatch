"""Local verified merchant offers. Never infer availability from an item sell price."""
import json
from pathlib import Path

DATA = json.loads((Path(__file__).parent / "data" / "vendor_offers.json").read_text(encoding="utf-8"))

def vendor_offer(item_id):
    """Minimum verified unrestricted single-unit Alliance offer (reference price)."""
    if type(item_id) is not int or DATA.get("scope") != "forever-eu-pve-alliance":
        return None
    offers = [o for o in DATA["items"].get(str(item_id), [])
              if o.get("alliance") is True and o.get("stock") == "unlimited"
              and o.get("bundle") == 1 and not o.get("condition")
              and type(o.get("copper")) is int and o["copper"] > 0]
    best = min(offers, key=lambda o: o["copper"], default=None)
    return {**best, "checked": DATA["checked"]} if best else None

def lowest_purchase(offer, ah_unit, current):
    """Compare reference unit prices, not the cost of an indivisible AH stack."""
    if not offer:
        return None
    if current and ah_unit is not None and ah_unit < offer["copper"]:
        return {"price": ah_unit, "source": "AH"}
    return {"price": offer["copper"], "source": "Händler"}

def purchase_quote(rows, amount, vendor=None):
    """Bounded cost quote from ordered AH offers and an unrestricted merchant.

    Greedy AH curve (same ordering as market planner), skip uneconomic whole
    stacks when a merchant can fill the remainder. No global optimum claim.
    Returns explicit takes; does not mutate offers.
    """
    if amount <= 0:
        return {"cost": 0, "ah_cost": 0, "ah_quantity": 0, "vendor_quantity": 0,
                "vendor_cost": 0, "surplus": 0, "takes": []}
    unit = vendor["copper"] if vendor else None
    rem, ah_cost, ah_quantity, surplus = amount, 0, 0, 0
    takes = []
    for idx, row in enumerate(rows):
        if not rem:
            break
        available = row["quantity"]
        if not available:
            continue
        take = min(rem, available) if row["route"] == "commodity" else available
        paid = take * row["unit_price"] if row["route"] == "commodity" else row["buyout_total"]
        consumed = min(rem, take)
        if unit is not None and paid >= consumed * unit:
            continue
        takes.append((idx, take))
        ah_cost += paid
        ah_quantity += take
        rem -= consumed
        surplus += take - consumed
    if rem and unit is None:
        return None
    vendor_cost = rem * unit if unit is not None else 0
    return {"cost": ah_cost + vendor_cost, "ah_cost": ah_cost, "ah_quantity": ah_quantity,
            "vendor_quantity": rem, "vendor_cost": vendor_cost, "surplus": surplus, "takes": takes}
