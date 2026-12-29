"""Full-market transport normalization, without metadata dependencies or live activation.

The two route namespaces remain distinct; ambiguous identical listings across
routes fail closed instead of silently counting them twice. All exact amounts
are integer copper. No catalog filter is applied.
"""
from dataclasses import dataclass
import hashlib
import json
from typing import Optional

MAX_ID = 2**63 - 1
MAX_ITEM_ID = 2**31 - 1
MAX_AMOUNT = 10**15
MAX_VARIANT_BYTES = 8192

@dataclass(frozen=True, slots=True)
class MarketOffer:
    route: str
    auction_id: int
    item_id: int
    variant: str
    quantity: int
    buyout_total: Optional[int]
    unit_price: Optional[int]
    bid_total: Optional[int]

    @property
    def bid_only(self):
        return self.buyout_total is None

    @property
    def effective_unit_price(self):
        # For display/aggregation only. Crafting must use exact indivisible buyout.
        return ((self.buyout_total + self.quantity - 1) // self.quantity
                if self.buyout_total is not None else None)

    def canonical(self):
        return (self.route, self.auction_id, self.item_id, self.variant,
                self.quantity, self.buyout_total, self.unit_price, self.bid_total)

def bounded_int(value, field, maximum=MAX_AMOUNT, minimum=1):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"Invalid {field}")
    return value

def variant_json(item):
    """Stable identity that includes unknown item attributes, not guessed metadata.

    Bonus list / modifier order isn't a variant dimension; unknown lists retain
    their original ordering because their semantics are unknown.
    """
    attributes = {k: v for k, v in item.items() if k != "id"}
    if "bonus_lists" in attributes:
        bonuses = attributes["bonus_lists"]
        if not isinstance(bonuses, list):
            raise ValueError("Invalid bonus list")
        attributes["bonus_lists"] = sorted(bounded_int(v, "bonus ID", MAX_ITEM_ID) for v in bonuses)
    if "modifiers" in attributes:
        modifiers = attributes["modifiers"]
        if not isinstance(modifiers, list) or any(
            not isinstance(m, dict) or set(m) != {"type", "value"} for m in modifiers
        ):
            raise ValueError("Invalid item modifiers")
        attributes["modifiers"] = sorted(
            [{"type": bounded_int(m["type"], "modifier type", MAX_ITEM_ID, 0),
              "value": bounded_int(m["value"], "modifier value", MAX_ITEM_ID, 0)}
             for m in modifiers], key=lambda m: (m["type"], m["value"]))
    try:
        # Preserve unknown JSON-compatible attributes. NaN and non-finite numbers
        # are not valid JSON and are rejected instead of inventing an identity.
        canonical = json.dumps(attributes, ensure_ascii=False, sort_keys=True,
                               separators=(",", ":"), allow_nan=False)
    except (ValueError, TypeError, RecursionError) as exc:
        raise ValueError("Invalid item variant") from exc
    if len(canonical.encode("utf-8")) > MAX_VARIANT_BYTES:
        raise ValueError("Item variant exceeds limit")
    return canonical

def _listing(route, record):
    if not isinstance(record, dict) or not isinstance(record.get("item"), dict):
        raise ValueError("Malformed auction record")
    item = record["item"]
    item_id = bounded_int(item.get("id"), "item ID", MAX_ITEM_ID)
    auction_id = bounded_int(record.get("id"), "auction ID", MAX_ID)
    quantity = bounded_int(record.get("quantity"), "quantity")
    variant = variant_json(item)
    bid = record.get("bid")
    if bid is not None:
        bid = bounded_int(bid, "bid", minimum=0)
        bid = bid or None
    if route == "commodity":
        unit = bounded_int(record.get("unit_price"), "commodity unit price")
        total = bounded_int(unit * quantity, "commodity total")
        if bid is not None:
            raise ValueError("Commodity unexpectedly has a bid")
    else:
        unit = None  # Preserve original stack amount, not rounded price.
        total = record.get("buyout")
        if total is not None:
            total = bounded_int(total, "buyout", minimum=0)
            total = total or None
        if total is None and bid is None:
            raise ValueError("Auction has neither buyout nor bid")
    return MarketOffer(route, auction_id, item_id, variant, quantity, total, unit, bid)

def normalize_full_market(regular, commodities):
    """Atomic parsing of both responses; malformed/incomplete input never means zero.

    Route-local duplicate IDs are always rejected, including exact repetitions.
    Distinct IDs can naturally have identical item/price/quantity; those count.
    Cross-route numeric ID collisions are retained if economics/identity differ,
    as routes need not share an ID namespace. An apparent identical listing on
    both routes is ambiguous and rejects the capture pending upstream proof.
    """
    results = []
    by_route = set()
    regular_by_id = {}
    for route, document in (("auction", regular), ("commodity", commodities)):
        if not isinstance(document, dict) or not isinstance(document.get("auctions"), list):
            raise ValueError(f"Missing or invalid {route} list")
        for record in document["auctions"]:
            offer = _listing(route, record)
            key = (route, offer.auction_id)
            if key in by_route:
                raise ValueError("Duplicate route-local auction ID")
            by_route.add(key)
            if route == "auction":
                regular_by_id[offer.auction_id] = offer
            else:
                other = regular_by_id.get(offer.auction_id)
                if other and (other.item_id, other.variant, other.quantity, other.buyout_total) == (
                    offer.item_id, offer.variant, offer.quantity, offer.buyout_total):
                    raise ValueError("Ambiguous equivalent listing across auction routes")
            results.append(offer)
    return results

def full_market_fingerprint(offers):
    """Order independent; exact totals, bid-only listings and variants contribute."""
    digest = hashlib.sha256()
    for offer in sorted(offers, key=lambda x: (x.route, x.auction_id)):
        digest.update(json.dumps(offer.canonical(), ensure_ascii=False,
                                 separators=(",", ":")).encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()
