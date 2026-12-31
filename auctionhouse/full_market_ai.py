"""Bounded optional AI reports on direct full-market observations.
Legacy tracked-catalog forecasts/checkpoints remain immutable and separate.
"""
from psycopg.types.json import Jsonb
from . import market_read
from .ai import market_report
from .db import connect

MAX_CANDIDATES=30


def candidates(c,s,shot):
    # Compare every currently sufficiently liquid item with observed 7-day
    # references, then send only a bounded, deterministic ranked subset.
    rows=c.execute("""WITH eligible AS (
        SELECT h.item_id,i.name_de,i.name_en,h.market,h.units,h.minimum,h.cheap_units,h.p10,h.p90
        FROM full_market_item_history h JOIN market_items i ON i.item_id=h.item_id
        WHERE h.observation_id=%s AND h.market>0 AND h.units>=10
    ), refs AS (
        SELECT h.item_id,percentile_disc(0.5) WITHIN GROUP (ORDER BY h.market) AS reference,count(*) AS samples
        FROM full_market_item_history h JOIN full_market_observations o ON o.id=h.observation_id
        JOIN eligible e ON e.item_id=h.item_id
        WHERE o.market=%s AND o.observed_at >= %s - interval '7 days'
          AND o.observed_at<=%s AND o.id<>%s AND h.market>0
        GROUP BY h.item_id HAVING count(*)>=4
    )
    SELECT e.*,r.reference,r.samples,count(*) OVER () AS eligible_count
    FROM eligible e JOIN refs r ON r.item_id=e.item_id
    ORDER BY abs((e.market::numeric-r.reference)/r.reference) DESC,e.units DESC,e.item_id
    LIMIT %s""",(shot["id"],s.market,shot["observed_at"],shot["observed_at"],shot["id"],MAX_CANDIDATES)).fetchall()
    result=[]
    for row in rows:
        viewed=market_read.row_view(row,s.item_locale)
        # Only selected numerical evidence and a bounded display name.
        result.append({k:viewed.get(k) for k in ("item_id","name","market","units","minimum",
            "cheap_units","p10","p90","reference","samples","delta","signal")})
        result[-1]["name"]=result[-1]["name"][:120]
    return result,int(rows[0]["eligible_count"]) if rows else 0


def latest_report(c,s):
    return c.execute("""SELECT * FROM full_market_ai_reports WHERE market=%s
        ORDER BY created_at DESC,observation_id DESC LIMIT 1""",(s.market,)).fetchone()


def generate(s):
    if not s.ai_enabled:
        return "KI deaktiviert: "+s.ai_issue
    with connect(s) as c:
        c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        c.execute("SET LOCAL statement_timeout = '10s'")
        shot=market_read.snapshot(c,s)
        if not market_read.fresh(shot):
            return "Full market data unavailable or stale; no new recommendations"
        if c.execute("""SELECT 1 FROM full_market_ai_reports WHERE market=%s AND observation_id=%s
            AND provider=%s AND model=%s""",(s.market,shot["id"],s.provider,s.model)).fetchone():
            return "Current full market observation already interpreted"
        rows,eligible=candidates(c,s,shot)
    if not rows:
        return "Full market: insufficient historical evidence; no AI request"
    payload=market_report(s,rows,"full_market")
    with connect(s) as c:
        c.execute("""INSERT INTO full_market_ai_reports
            (market,observation_id,provider,model,source_at,eligible_count,selected_count,payload)
            VALUES(%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
            (s.market,shot["id"],s.provider,s.model,shot["source_at"],eligible,len(rows),Jsonb(payload)))
    return "Stored validated full market analysis"
