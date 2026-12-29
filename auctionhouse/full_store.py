"""Isolated additive full-market storage (not wired to the legacy worker/UI)."""
from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
from .db import connect
from .full_capture import MARKET, check_scope
from .full_market import full_market_fingerprint
from .statistics import Offer, summarize as item_stats

@dataclass(frozen=True)
class StoreResult:
    status: str
    observation_id: int

def variant_key(offer):
    return sha256(offer.variant.encode("utf-8")).hexdigest()

def summarize(offers):
    grouped = defaultdict(list)
    for offer in offers:
        grouped[(offer.item_id, variant_key(offer))].append(offer)
    for (item_id, key), rows in grouped.items():
        labels = {row.variant for row in rows}
        if len(labels) != 1:
            raise ValueError("Variant hash conflict")
        buyable = [row for row in rows if not row.bid_only]
        yield (item_id, key, rows[0].variant, len(rows), len(buyable),
               sum(r.quantity for r in buyable), len(rows)-len(buyable),
               sum(r.quantity for r in rows if r.bid_only),
               min((r.effective_unit_price for r in buyable), default=None))

def latest_full_market(c):
    return c.execute("""SELECT st.*,o.listing_count,o.item_count,o.variant_count,o.observed_at
        FROM full_market_state st JOIN full_market_observations o ON o.id=st.observation_id
        WHERE st.market=%s""", (MARKET,)).fetchone()

def save_full_market(settings, capture):
    check_scope(settings)
    if capture.market != MARKET:
        raise ValueError("Unexpected capture market")
    # Same connection and transaction for state, history, aggregate and raw depth.
    with connect(settings) as c:
        return persist(c, capture)

def persist(c, capture):
    if capture.market != MARKET:
        raise ValueError("Unexpected capture market")
    from datetime import timedelta
    for route in (capture.regular, capture.commodities):
        if (route.source_at.tzinfo is None or route.fetched_at.tzinfo is None
                or route.source_at > route.fetched_at + timedelta(minutes=5)):
            raise ValueError("Invalid capture route timestamps")
    regular_digest = full_market_fingerprint(o for o in capture.offers if o.route == "auction")
    commodity_digest = full_market_fingerprint(o for o in capture.offers if o.route == "commodity")
    c.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("full-market:" + MARKET,))
    prior = latest_full_market(c)
    stamps = (capture.regular.source_at, capture.commodities.source_at)
    digests = (regular_digest, commodity_digest)
    if prior:
        old_stamps = (prior["regular_source_at"], prior["commodity_source_at"])
        old_digests = (prior["regular_fingerprint"], prior["commodity_fingerprint"])
        if any(new < old for new, old in zip(stamps, old_stamps)):
            return StoreResult("older", prior["observation_id"])
        if (capture.regular.fetched_at < prior["regular_fetched_at"]
                or capture.commodities.fetched_at < prior["commodity_fetched_at"]):
            return StoreResult("older", prior["observation_id"])
        if any(new == old and d != od for new, old, d, od in zip(stamps, old_stamps, digests, old_digests)):
            raise ValueError("Conflicting listing payload at the same route source timestamp")
        has_items=c.execute("SELECT EXISTS(SELECT 1 FROM full_market_item_history WHERE observation_id=%s) AS yes", (prior["observation_id"],)).fetchone()["yes"]
        if digests == old_digests and (has_items or not prior["item_count"]):
            c.execute("""UPDATE full_market_state SET regular_source_at=%s,commodity_source_at=%s,
                regular_fetched_at=%s,commodity_fetched_at=%s,checked_at=%s
                WHERE market=%s""", (*stamps,capture.regular.fetched_at,capture.commodities.fetched_at,
                    capture.observed_at,MARKET))
            return StoreResult("unchanged", prior["observation_id"])
    summaries = list(summarize(capture.offers))
    sid = c.execute("""INSERT INTO full_market_observations
        (market,observed_at,regular_source_at,commodity_source_at,regular_fetched_at,commodity_fetched_at,
         regular_fingerprint,commodity_fingerprint,listing_count,item_count,variant_count)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        (MARKET,capture.observed_at,*stamps,capture.regular.fetched_at,capture.commodities.fetched_at,
         *digests,len(capture.offers),len({o.item_id for o in capture.offers}),len(summaries))).fetchone()["id"]
    # COPY batches without expansion by quantity; numeric quantities preserve exact copper/stack totals.
    groups=defaultdict(list)
    bids=defaultdict(int)
    for o in capture.offers:
        if o.bid_only:
            bids[o.item_id]+=1
            groups.setdefault(o.item_id,[])
        else:
            groups[o.item_id].append(Offer(o.item_id,o.auction_id,o.quantity,o.effective_unit_price,o.route))
    with c.cursor() as cur:
        cur.executemany("INSERT INTO market_items(item_id) VALUES(%s) ON CONFLICT DO NOTHING", [(i,) for i in sorted(groups)])
        with cur.copy("""COPY full_market_item_history(observation_id,item_id,units,listings,bid_only_listings,
            minimum,market,maximum,p10,p90,cheap_units,depth20) FROM STDIN""") as cp:
            for i, offers in groups.items():
                stat=item_stats(offers)
                cp.write_row((sid,i,stat["units"],stat["listings"]+bids[i],bids[i],
                              *(stat[k] for k in ("minimum","market","maximum","p10","p90","cheap_units","depth20"))))
    with c.cursor() as cur:
        with cur.copy("""COPY full_market_variant_history
            (observation_id,item_id,variant_key,variant,listing_count,buyable_listings,buyable_units,bid_only_listings,
             bid_only_units,minimum_unit_price) FROM STDIN""") as cp:
            for summary in summaries:
                cp.write_row((sid,*summary))
        with cur.copy("""COPY full_market_offers
            (observation_id,route,auction_id,item_id,variant_key,quantity,buyout_total,unit_price,bid_total)
            FROM STDIN""") as cp:
            for o in capture.offers:
                cp.write_row((sid,o.route,o.auction_id,o.item_id,variant_key(o),o.quantity,
                              o.buyout_total,o.unit_price,o.bid_total))
    c.execute("""INSERT INTO full_market_state
        (market,observation_id,regular_source_at,commodity_source_at,regular_fetched_at,commodity_fetched_at,
         checked_at,regular_fingerprint,commodity_fingerprint)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(market) DO UPDATE SET
          observation_id=excluded.observation_id,regular_source_at=excluded.regular_source_at,
          commodity_source_at=excluded.commodity_source_at,regular_fetched_at=excluded.regular_fetched_at,
          commodity_fetched_at=excluded.commodity_fetched_at,checked_at=excluded.checked_at,
          regular_fingerprint=excluded.regular_fingerprint,commodity_fingerprint=excluded.commodity_fingerprint""",
        (MARKET,sid,*stamps,capture.regular.fetched_at,capture.commodities.fetched_at,capture.observed_at,*digests))
    # Keep one complete raw order book; keep historical per-variant summaries independently.
    c.execute("""DELETE FROM full_market_offers WHERE observation_id IN
        (SELECT id FROM full_market_observations WHERE market=%s AND id<>%s)""", (MARKET,sid))
    return StoreResult("stored", sid)
