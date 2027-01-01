"""Bounded optional AI reports on direct full-market observations.
Legacy tracked-catalog forecasts/checkpoints remain immutable and separate.
"""
from psycopg.errors import QueryCanceled
from psycopg.types.json import Jsonb
from . import market_read
from .ai import market_report
from .db import connect
from .http import TransportError

MAX_CANDIDATES=30
CORE_CANDIDATES=20
FOCUS_POOL=200
SELECTION_POLICY="active-market-v1"


def candidates(c,s,shot):
    # Use the latest observation per UTC hour: this gives equal weight to hours
    # regardless of polling frequency and bounds history to at most 169 snapshots.
    # The lateral read is intentionally tied to each selected observation, so
    # PostgreSQL can use the existing (observation_id,item_id) primary key.
    # Typical offer depth (not actual sales) and hourly presence drive rank.
    # Reserve 20 places for the most active items; up to 10 for significant
    # price deviations in the remaining top 200, otherwise fill by activity.
    rows=c.execute("""WITH sampled AS MATERIALIZED (
        SELECT DISTINCT ON (date_trunc('hour',observed_at AT TIME ZONE 'UTC')) id
        FROM full_market_observations
        WHERE market=%s AND observed_at >= %s - interval '7 days'
          AND observed_at<=%s AND id<>%s
        ORDER BY date_trunc('hour',observed_at AT TIME ZONE 'UTC'),observed_at DESC,id DESC
    ), eligible AS (
        SELECT h.item_id,i.name_de,i.name_en,h.market,h.units,h.minimum,h.cheap_units,h.p10,h.p90,
            h.listings-h.bid_only_listings AS buyable_listings
        FROM full_market_item_history h JOIN market_items i ON i.item_id=h.item_id
        WHERE h.observation_id=%s AND h.market>0 AND h.units>=10
    ), refs AS (
        SELECT h.item_id,percentile_disc(0.5) WITHIN GROUP (ORDER BY h.market) AS reference,
            percentile_disc(0.5) WITHIN GROUP (ORDER BY h.units) AS typical_units,
            percentile_disc(0.5) WITHIN GROUP (ORDER BY h.buyable_listings) AS typical_listings,
            count(*) AS samples
        FROM sampled o CROSS JOIN LATERAL (
            SELECT item_id,market,units,listings-bid_only_listings AS buyable_listings
            FROM full_market_item_history
            WHERE observation_id=o.id AND market>0 AND units>0 OFFSET 0
        ) h
        GROUP BY h.item_id HAVING count(*)>=4
    ), activity AS (
        SELECT e.*,r.reference,r.samples,r.typical_units,r.typical_listings,
            (SELECT count(*) FROM sampled) AS observed_hours,
            0.5*percent_rank() OVER (ORDER BY r.typical_listings)
            +0.3*percent_rank() OVER (ORDER BY r.typical_units)
            +0.2*r.samples::numeric/NULLIF((SELECT count(*) FROM sampled),0) AS activity_score
        FROM eligible e JOIN refs r ON r.item_id=e.item_id
    ), ranked AS (
        SELECT *,row_number() OVER (ORDER BY activity_score DESC,typical_listings DESC,
            typical_units DESC,samples DESC,buyable_listings DESC,item_id) AS activity_rank,
            count(*) OVER () AS eligible_count
        FROM activity
    ), focus AS (
        SELECT *,abs((market::numeric-reference)/reference) AS deviation,
            CASE WHEN activity_rank<=%s THEN 0
                WHEN abs((market::numeric-reference)/reference)>=0.15 THEN 1 ELSE 2 END AS priority
        FROM ranked WHERE activity_rank<=%s
    )
    SELECT *,CASE WHEN priority=1 THEN 'opportunity' ELSE 'common' END AS selection
    FROM focus ORDER BY priority,CASE WHEN priority=1 THEN deviation END DESC,activity_rank
    LIMIT %s""",(s.market,shot["observed_at"],shot["observed_at"],shot["id"],shot["id"],
        CORE_CANDIDATES,FOCUS_POOL,MAX_CANDIDATES)).fetchall()
    result=[]
    for row in rows:
        viewed=market_read.row_view(row,s.item_locale)
        # Only selected numerical evidence and a bounded display name.
        result.append({k:viewed.get(k) for k in ("item_id","name","market","units","minimum",
            "cheap_units","p10","p90","reference","samples","delta","signal")})
        result[-1]["name"]=result[-1]["name"][:120]
        result[-1].update({k:int(row[k]) for k in ("activity_rank","buyable_listings","typical_units","typical_listings","observed_hours")})
        result[-1]["selection"]=row["selection"]
    return result,int(rows[0]["eligible_count"]) if rows else 0


def latest_report(c,s):
    return c.execute("""SELECT * FROM full_market_ai_reports WHERE market=%s
        ORDER BY created_at DESC,observation_id DESC LIMIT 1""",(s.market,)).fetchone()


def generate(s):
    if not s.ai_enabled:
        return "KI deaktiviert: "+s.ai_issue
    with connect(s) as c:
        c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        c.execute("SET LOCAL statement_timeout = '25s'")
        shot=market_read.snapshot(c,s)
        if not market_read.fresh(shot):
            return "Full market data unavailable or stale; no new recommendations"
        if c.execute("""SELECT 1 FROM full_market_ai_reports WHERE market=%s AND observation_id=%s
            AND provider=%s AND model=%s""",(s.market,shot["id"],s.provider,s.model)).fetchone():
            return "Current full market observation already interpreted"
        try:
            rows,eligible=candidates(c,s,shot)
        except QueryCanceled:
            raise TransportError("Full-market AI historical reference query timed out") from None
    if not rows:
        return "Full market: insufficient historical evidence; no AI request"
    payload=market_report(s,rows,"full_market")
    payload={**payload,"reference_sampling":"hourly-latest-utc","selection_policy":SELECTION_POLICY,
             "common_count":sum(r["selection"]=="common" for r in rows),
             "focus_pool":min(eligible,FOCUS_POOL)}
    with connect(s) as c:
        c.execute("""INSERT INTO full_market_ai_reports
            (market,observation_id,provider,model,source_at,eligible_count,selected_count,payload)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
            (s.market,shot["id"],s.provider,s.model,shot["source_at"],eligible,len(rows),Jsonb(payload)))
    return "Stored validated full market analysis"
