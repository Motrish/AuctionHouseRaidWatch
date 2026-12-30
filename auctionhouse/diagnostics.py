"""Public diagnostic events contain only fixed labels and numeric counters.

No payload fragments, URLs/headers, exception bodies, tokens, usernames, IPs,
database connection strings or request parameters are accepted.
"""
import re
from .http import TransportError

MARKET="eu:2:111"
COMPONENTS={"market","recipes","metadata","worker"}
PHASES={"capture","index","regular","commodities","publish","inventory","profession","skill-tier","recipe",
        "refresh","startup","schema","scheduler"}
STATUSES={"start","ok","error","progress","skip"}
REASONS={"http_error","connection","invalid_json","response_limit","missing_source_time","invalid_scope","invalid_schema",
         "missing_credentials","database","rate_limited","stale_source","unknown","unchanged","stored","not_due","busy",
         "disabled","capture_rejected","upstream_error","inventory_complete","request_budget","metadata_refreshed",
         "profession_index_shape","profession_tiers_shape","category_shape","recipe_list_shape","identity_mismatch",
         "invalid_name","quantity_shape","reagent_shape","empty_inventory","pagination","missing_profession_inventory",
         "recipe_mechanics_unknown","partial_inventory","media_not_requested","media_identity","media_shape","media_ok","media_url_rejected","media_no_icon","media_404"}

def fault(exc):
    if isinstance(exc,TransportError):
        message=str(exc)
        match=re.fullmatch(r"Upstream HTTP ([1-5][0-9]{2})",message)
        if match:
            code=int(match.group(1))
            return ("rate_limited" if code==429 else "http_error",code,exc.retry_after)
        if "Last-Modified" in message: return "missing_source_time",None,0
        if message=="Upstream connection failed": return "connection",None,0
        if message=="Invalid upstream JSON": return "invalid_json",None,0
        if message=="Response exceeds configured limit": return "response_limit",None,0
        if message=="Blizzard credentials not configured": return "missing_credentials",None,0
        if "scope" in message.lower() or "faction" in message.lower() or "ruleset" in message.lower(): return "invalid_scope",None,0
        return "invalid_schema",None,0
    if isinstance(exc,ValueError):
        message=str(exc).lower()
        # A fixed classification, never exception contents.
        for fragment,reason in (
            ("budget","request_budget"),("identity","identity_mismatch"),("pagination","pagination"),
            ("paginated","pagination"),("empty profession","empty_inventory"),("no api recipes","empty_inventory"),
            ("profession list","profession_index_shape"),("profession id","profession_index_shape"),
            ("skill tier","profession_tiers_shape"),("category list","category_shape"),
            ("recipe list","recipe_list_shape"),("recipe id","recipe_list_shape"),
            ("api name","invalid_name"),("quantity","quantity_shape"),("reagent","reagent_shape"),
            ("missing profession inventory","missing_profession_inventory"),("recipe mechanics unknown","recipe_mechanics_unknown")):
            if fragment in message:
                return reason,None,0
        return "invalid_schema",None,0
    return "database" if type(exc).__module__.startswith("psycopg") else "unknown",None,0

def event(c,market,component,phase,status,*,reason=None,http_status=None,count=None,elapsed_ms=None,retry_after_seconds=None):
    if market!=MARKET:
        return
    if component not in COMPONENTS or phase not in PHASES or status not in STATUSES or (reason is not None and reason not in REASONS):
        raise ValueError("Invalid diagnostic label")
    for number in (http_status,count,elapsed_ms,retry_after_seconds):
        if number is not None and (type(number) is not int or number<0 or number>10**15):
            raise ValueError("Invalid diagnostic counter")
    c.execute("""INSERT INTO runtime_diagnostics(market,component,phase,status,reason,http_status,count,elapsed_ms,retry_after_seconds)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",(market,component,phase,status,reason,http_status,count,elapsed_ms,retry_after_seconds))
    # These are transient operational logs, not price/recipe/history records.
    c.execute("""DELETE FROM runtime_diagnostics WHERE market=%s AND id<(
         SELECT id FROM runtime_diagnostics WHERE market=%s ORDER BY id DESC OFFSET 999 LIMIT 1)""",(market,market))

def recent(c,market,limit=60):
    return c.execute("""SELECT recorded_at,component,phase,status,reason,http_status,count,elapsed_ms,retry_after_seconds
        FROM runtime_diagnostics WHERE market=%s ORDER BY id DESC LIMIT %s""",(market,min(max(1,limit),200))).fetchall()
