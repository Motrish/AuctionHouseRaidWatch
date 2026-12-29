"""Full market reader and bounded official Blizzard item metadata worker."""
import time
from .db import connect, save_snapshot
from .full_capture import MARKET
from .full_job import run_full_job
from .full_store import latest_full_market
from .http import TransportError
from .item_visuals import localized_text, safe_icon_url, tooltip_metadata
from .statistics import Offer
from psycopg.types.json import Jsonb


def capture_runtime(s, blizzard, catalog):
    result=run_full_job(s,blizzard,approved=True)
    if result.status not in {"stored","unchanged","not_due"}:
        raise TransportError("Full-market capture: "+result.status)
    # Keep the existing tracked history/AI/bluepost paths alive without a second
    # upstream fetch. Full-market history and exact stack depth remain separate.
    with connect(s) as c:
        shot=latest_full_market(c)
        if not shot:
            return "Waiting for full market"
        raw=c.execute("""SELECT route,auction_id,item_id,quantity,buyout_total FROM full_market_offers
           WHERE observation_id=%s AND item_id=ANY(%s) AND buyout_total IS NOT NULL""",
           (shot["observation_id"],list(catalog))).fetchall()
    offers=[Offer(r["item_id"],r["auction_id"],r["quantity"],(r["buyout_total"]+r["quantity"]-1)//r["quantity"],r["route"]) for r in raw]
    save_snapshot(s,offers,catalog,min(shot["regular_source_at"],shot["commodity_source_at"]),shot["checked_at"])
    return f"Full market: {shot['item_count']} items / {shot['listing_count']} listings ({result.status})"


def text_name(value, locale):
    result=localized_text(value,locale)
    return result[:250] if result else None


def metadata(doc, ident, locale):
    if not isinstance(doc,dict) or doc.get("id")!=ident:
        raise TransportError("Unexpected item metadata identity")
    def field(key):
        value=doc.get(key)
        return text_name(value.get("name"),locale) if isinstance(value,dict) else None
    preview=doc.get("preview_item") or {}
    if not isinstance(preview,dict):
        preview={}
    binding=preview.get("binding")
    binding=text_name(binding.get("name"),locale) if isinstance(binding,dict) else None
    level=doc.get("level")
    return {"name":text_name(doc.get("name"),locale),"category":field("item_class"),"subclass":field("item_subclass"),
            "quality":field("quality"),"level":level if type(level) is int and 0<=level<=10000 else None,
            "binding":binding,"tooltip":tooltip_metadata(doc,locale)}


def refresh_market_metadata(s,blizzard,limit=24):
    if not s.blizzard_id or not s.blizzard_secret:
        return "Blizzard-Zugangsdaten fehlen"
    with connect(s) as c:
        pending=c.execute("""SELECT i.item_id FROM market_items i
          LEFT JOIN full_market_state f ON f.market=%s
          LEFT JOIN full_market_item_history h ON h.observation_id=f.observation_id AND h.item_id=i.item_id
          WHERE i.last_attempt IS NULL OR i.last_attempt<now()-CASE WHEN i.status='ok' THEN interval '7 days' ELSE interval '1 day' END
          ORDER BY (i.last_attempt IS NOT NULL),coalesce(h.units,0) DESC,i.item_id LIMIT %s""",(MARKET,limit)).fetchall()
    done=0
    start=time.monotonic()
    for row in pending:
        if time.monotonic()-start>25:
            break
        ident=row["item_id"]
        docs={}
        for locale in ("de_DE","en_GB"):
            try:
                doc,_=blizzard.get(f"/data/wow/item/{ident}",namespace="static",locale=locale)
                docs[locale]=metadata(doc,ident,locale)
            except TransportError as exc:
                if str(exc)!="Upstream HTTP 404":
                    raise
        preferred=docs.get(s.item_locale) or docs.get("en_GB") or docs.get("de_DE") or {}
        icon=None
        if docs:
            try:
                media,_=blizzard.get(f"/data/wow/media/item/{ident}",namespace="static",locale=s.item_locale)
                if isinstance(media,dict) and media.get("id")==ident and isinstance(media.get("assets"),list):
                    icon=next((url for a in media["assets"] if isinstance(a,dict) and a.get("key")=="icon" and (url:=safe_icon_url(a.get("value")))),None)
            except TransportError as exc:
                if str(exc)!="Upstream HTTP 404":
                    raise
        values=(docs.get("de_DE",{}).get("name"),docs.get("en_GB",{}).get("name"),preferred.get("category"),preferred.get("subclass"),
                preferred.get("quality"),preferred.get("level"),preferred.get("binding"),icon,
                Jsonb(preferred["tooltip"]) if preferred.get("tooltip") else None)
        with connect(s) as c:
            c.execute("""UPDATE market_items SET name_de=coalesce(%s,name_de),name_en=coalesce(%s,name_en),
              category=coalesce(%s,category),subclass=coalesce(%s,subclass),quality=coalesce(%s,quality),
              item_level=coalesce(%s,item_level),binding=coalesce(%s,binding),icon_url=coalesce(%s,icon_url),
              tooltip=coalesce(%s,tooltip),last_attempt=now(),last_success=CASE WHEN %s='ok' THEN now() ELSE last_success END,status=%s
              WHERE item_id=%s""",(*values,"ok" if docs else "missing","ok" if docs else "missing",ident))
        done+=1
    return f"Metadaten: {done} direkte Blizzard-IDs geprüft"
