"""Bounded read queries for the full market, no work in HTTP request reaches Blizzard."""
from datetime import timedelta
from .full_capture import MARKET
from .full_store import latest_full_market
from .statistics import change,signal
from .local_assets import icon_path
from .db import now

PAGE_SIZE=60
SORTS={"name":"lower(coalesce(i.name_de,i.name_en,'')) ASC","price":"h.minimum ASC NULLS LAST",
       "price_desc":"h.minimum DESC NULLS LAST","market":"h.market DESC NULLS LAST","units":"h.units DESC NULLS LAST",
       "new":"i.first_seen DESC"}
PERIODS={1,7,30,90,365}


def snapshot(c,s):
    if s.market!=MARKET:
        return None
    row=latest_full_market(c)
    if not isinstance(row,dict):
        return None
    return {**row,"id":row["observation_id"],"source_at":min(row["regular_source_at"],row["commodity_source_at"]),
            "observed_at":row["checked_at"],"coverage":"full_market"}


def fresh(shot):
    return bool(shot and min(shot["observed_at"],shot["source_at"])>=now()-timedelta(hours=2))


def row_view(row, locale):
    r=dict(row)
    i=r["item_id"]
    r["name"]=(r.get("name_de") if locale=="de_DE" else r.get("name_en")) or r.get("name_en") or r.get("name_de") or f"Item #{i}"
    r["name_en"]=r.get("name_en") or r["name"]
    r["category_label"]=r.get("category") or "Unbekannt"
    r["category"]=r["category_label"]
    r["icon_url"]=icon_path(i)
    r["name_source"]="Blizzard API" if r.get("name_de") or r.get("name_en") else "Unbekannte Item-ID"
    r["source"]="https://develop.battle.net/"
    r["name_locale"]=locale
    for key in ("units","cheap_units","listings","bid_only_listings","samples"):
        r[key]=int(r.get(key) or 0)
    r["delta"]=change(r.get("market"),r.get("reference"))
    r["trend24"]=change(r.get("market"),r.get("previous24"))
    r["signal"]=signal(r)
    return r


# SQL fragments are fixed; only allowlisted sort expressions are assembled.
BASE="""FROM market_items i LEFT JOIN full_market_item_history h ON h.item_id=i.item_id AND h.observation_id=%s"""
STATS="""i.*,h.units,h.listings,h.bid_only_listings,h.minimum,h.market,h.maximum,h.p10,h.p90,h.cheap_units,h.depth20"""
HISTORY="""LEFT JOIN LATERAL (
    SELECT percentile_disc(0.5) WITHIN GROUP (ORDER BY x.market) AS reference,count(x.market) AS samples
    FROM full_market_item_history x JOIN full_market_observations o ON o.id=x.observation_id
    WHERE x.item_id=i.item_id AND o.id<>%s AND o.observed_at >= %s - interval '7 days'
      AND o.observed_at<=%s AND x.market IS NOT NULL
) past ON true
LEFT JOIN LATERAL (
    SELECT x.market AS previous24 FROM full_market_item_history x JOIN full_market_observations o ON o.id=x.observation_id
    WHERE x.item_id=i.item_id AND o.observed_at<=%s - interval '24 hours' AND o.observed_at>=%s - interval '48 hours'
    ORDER BY o.observed_at DESC LIMIT 1
) day ON true"""


def page(c,s,shot,args):
    q=str(args.get("q",""))[:100].strip()
    category=str(args.get("category",""))[:100]
    subclass=str(args.get("subclass",""))[:100]
    quality=str(args.get("quality",""))[:100]
    try:
        index=max(1,min(100000,int(args.get("page",1))))
        min_price=int(args.get("min_price") or 0)
        max_price=int(args["max_price"]) if args.get("max_price") not in (None,"") else None
        min_units=int(args.get("min_units") or 0)
        if not 0<=min_price<=10**15 or not 0<=min_units<=10**15 or (
                max_price is not None and not min_price<=max_price<=10**15):
            raise ValueError()
        selected=int(args.get("item") or 0)
        min_level=int(args.get("min_level") or 0)
        max_level=int(args["max_level"]) if args.get("max_level") not in (None,"") else None
        if not 0<=min_level<=10000 or (max_level is not None and not min_level<=max_level<=10000):
            raise ValueError()
    except (TypeError,ValueError):
        raise ValueError("Invalid market filter") from None
    sort=args.get("sort","units")
    if sort not in SORTS:
        sort="units"
    # Escape LIKE wildcards; literal query including Umlauts.
    pattern="%"+q.replace("\\","\\\\").replace("%","\\%").replace("_","\\_")+"%"
    clauses=["(%s='' OR i.item_id::text=%s OR i.name_de ILIKE %s OR i.name_en ILIKE %s)",
             "(%s='' OR coalesce(nullif(i.category,''),'Unbekannt')=%s)",
             "(%s='' OR coalesce(nullif(i.subclass,''),'Unbekannt')=%s)",
             "(%s=0 OR i.item_level>=%s)", "(%s::integer IS NULL OR i.item_level<=%s)",
             "(%s='' OR coalesce(i.quality,'Unbekannt')=%s)",
             "(%s=0 OR i.item_id=%s)",
             "(%s=0 OR h.minimum>=%s)","(%s::bigint IS NULL OR h.minimum<=%s)",
             "(%s=0 OR h.units>=%s)"]
    params=(q,q,pattern,pattern,category,category,subclass,subclass,min_level,min_level,max_level,max_level,quality,quality,selected,selected,
            min_price,min_price,max_price,max_price,min_units,min_units)
    availability=args.get("availability","")
    if availability=="buyable":
        clauses.append("h.minimum IS NOT NULL AND h.units>0")
    elif availability=="not_buyable":
        clauses.append("(h.minimum IS NULL OR coalesce(h.units,0)=0)")
    where=" WHERE "+" AND ".join(clauses)
    sid=shot["observation_id"]
    total=c.execute("SELECT count(*) AS n "+BASE+where,(sid,*params)).fetchone()["n"]
    # Page before calculating historical metrics; SQL fragments are static and bound values.
    sql="WITH selected AS (SELECT "+STATS+" "+BASE+where+" ORDER BY "+SORTS[sort]+",i.item_id LIMIT %s OFFSET %s) "
    sql+="SELECT i.*,past.reference,past.samples,day.previous24 FROM selected i "+HISTORY+" ORDER BY "+SORTS[sort].replace("h.","i.")+",i.item_id"
    result=c.execute(sql,(sid,*params,PAGE_SIZE,(index-1)*PAGE_SIZE,sid,shot["observed_at"],shot["observed_at"],shot["observed_at"],shot["observed_at"])).fetchall()
    return [row_view(r,s.item_locale) for r in result],total,index


# Catalog metadata from Blizzard, never guessed from price or name.
BROWSE_FILTERS=("q","category","subclass","quality","sort","min_price","max_price",
                "availability","min_units","min_level","max_level","item","page")


def browse_args(args):
    """Only transport known list filters through item/variant navigation."""
    return {key:str(args.get(key))[:100] for key in BROWSE_FILTERS if args.get(key) not in (None,"")}


def browse_tree(c,shot):
    sid=shot["observation_id"] if shot else 0
    rows=c.execute("""SELECT coalesce(nullif(i.category,''),'Unbekannt') AS category,
       coalesce(nullif(i.subclass,''),'Unbekannt') AS subclass,
       count(*) AS total,count(h.item_id) AS offered
       FROM market_items i LEFT JOIN full_market_item_history h
       ON h.item_id=i.item_id AND h.observation_id=%s GROUP BY 1,2 ORDER BY 1,2""",(sid,)).fetchall()
    groups={}
    for row in rows:
        node=groups.setdefault(row["category"],{"name":row["category"],"offered":0,"total":0,"children":[]})
        node["total"]+=row["total"]
        node["offered"]+=row["offered"]
        node["children"].append({"name":row["subclass"],"offered":row["offered"],"total":row["total"]})
    return sorted(groups.values(),key=lambda g:(g["name"]=="Unbekannt",g["name"].casefold()))


def related_items(c,s,shot,row):
    if not shot or row.get("category") in (None,"","Unbekannt") or not row.get("subclass"):
        return []
    found=c.execute("SELECT "+STATS+" "+BASE+""" WHERE i.category=%s AND i.subclass=%s
        AND i.item_id<>%s AND h.units>0 ORDER BY h.units DESC,i.item_id LIMIT 8""",
        (shot["observation_id"],row["category"],row["subclass"],row["item_id"])).fetchall()
    return [row_view(r,s.item_locale) for r in found]


def detail(c,s,shot,item_id):
    if s.market!=MARKET:
        return None
    sid=shot["observation_id"] if shot else 0
    at=shot["observed_at"] if shot else now()
    row=c.execute("SELECT "+STATS+",past.reference,past.samples,day.previous24 "+BASE+" "+HISTORY+" WHERE i.item_id=%s",
                  (sid,sid,at,at,at,at,item_id)).fetchone()
    return row_view(row,s.item_locale) if isinstance(row,dict) else None


def watchlist_rows(c,s,shot,ids):
    """Bounded same-market historical comparisons for the browser's item favorites.
    No interpolation: report missing observations as unknown, not zero change.
    """
    if not ids:
        return []
    sid=shot["observation_id"] if shot else 0
    at=shot["observed_at"] if shot else now()
    rows=c.execute("""SELECT i.item_id,i.name_de,i.name_en,i.category,i.quality,i.tooltip,
        h.minimum,h.market,h.units,h.cheap_units,h.depth20,past.reference,past.samples,
        day.previous24,week.previous7 FROM market_items i
        LEFT JOIN full_market_item_history h ON h.item_id=i.item_id AND h.observation_id=%s
        LEFT JOIN LATERAL (
          SELECT percentile_disc(0.5) WITHIN GROUP (ORDER BY x.market) AS reference,count(x.market) AS samples
          FROM full_market_item_history x JOIN full_market_observations o ON o.id=x.observation_id
          WHERE x.item_id=i.item_id AND o.id<>%s AND o.market=%s
            AND o.observed_at >= %s - interval '7 days' AND o.observed_at<=%s AND x.market IS NOT NULL
        ) past ON true
        LEFT JOIN LATERAL (
          SELECT x.market AS previous24 FROM full_market_item_history x
          JOIN full_market_observations o ON o.id=x.observation_id
          WHERE x.item_id=i.item_id AND o.market=%s
            AND o.observed_at<=%s - interval '24 hours' AND o.observed_at>=%s - interval '48 hours'
          ORDER BY o.observed_at DESC LIMIT 1
        ) day ON true
        LEFT JOIN LATERAL (
          SELECT x.market AS previous7 FROM full_market_item_history x
          JOIN full_market_observations o ON o.id=x.observation_id
          WHERE x.item_id=i.item_id AND o.market=%s
            AND o.observed_at<=%s - interval '7 days' AND o.observed_at>=%s - interval '14 days'
          ORDER BY o.observed_at DESC LIMIT 1
        ) week ON true
        WHERE i.item_id=ANY(%s)""",(sid,sid,MARKET,at,at,MARKET,at,at,MARKET,at,at,ids)).fetchall()
    result=[]
    for row in rows:
        item=row_view(row,s.item_locale)
        item["trend7"]=change(item["market"],item["previous7"])
        result.append(item)
    return result


def history(c,item_id,days):
    if days not in PERIODS:
        raise ValueError("Invalid period")
    bucket="15 minutes" if days<=7 else "1 hour" if days<=90 else "1 day"
    return c.execute("""SELECT date_bin(%s::interval,o.observed_at,'2000-01-01T00:00:00Z'::timestamptz) AS at,
       percentile_disc(0.5) WITHIN GROUP(ORDER BY h.market) FILTER(WHERE h.market IS NOT NULL) AS market,
       min(h.minimum) AS minimum, round(avg(h.units))::bigint AS units
       FROM full_market_item_history h JOIN full_market_observations o ON o.id=h.observation_id
       WHERE o.market=%s AND h.item_id=%s AND o.observed_at>=now()-(%s*interval '1 day')
       GROUP BY 1 ORDER BY 1""",(bucket,MARKET,item_id,days)).fetchall()


def depth(c,shot,item_id,variant=None,limit=100):
    if not shot:
        return [],[]
    sid=shot["observation_id"]
    variants=c.execute("""SELECT variant_key,variant,listing_count,buyable_units,bid_only_listings,minimum_unit_price
        FROM full_market_variant_history WHERE observation_id=%s AND item_id=%s ORDER BY minimum_unit_price NULLS LAST,variant_key LIMIT 200""",(sid,item_id)).fetchall()
    offers=c.execute("""SELECT route,quantity,buyout_total,unit_price,bid_total,variant_key,
        ceil(buyout_total::numeric/quantity)::bigint AS effective_price FROM full_market_offers
        WHERE observation_id=%s AND item_id=%s AND (%s::text IS NULL OR variant_key=%s)
        ORDER BY effective_price NULLS LAST,auction_id LIMIT %s""",(sid,item_id,variant,variant,limit)).fetchall()
    return variants,offers
