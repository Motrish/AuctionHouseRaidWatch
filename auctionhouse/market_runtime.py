"""Full market reader and bounded official Blizzard item metadata worker."""
import time
from concurrent.futures import ThreadPoolExecutor,as_completed
from collections import Counter
from .db import connect, save_snapshot
from .full_capture import MARKET
from .full_job import run_full_job
from .full_store import latest_full_market
from .http import TransportError
from .diagnostics import event, fault
from .item_visuals import localized_text, safe_icon_url, tooltip_metadata
from .statistics import Offer
from psycopg.types.json import Jsonb


def capture_runtime(s, blizzard, catalog):
    with connect(s) as c:
        paused=c.execute("""SELECT EXISTS(SELECT 1 FROM runtime_diagnostics WHERE market=%s
           AND reason='rate_limited' AND recorded_at+retry_after_seconds*interval '1 second'>now()) AS paused""",(s.market,)).fetchone()["paused"]
    if paused:
        return "Blizzard: Retry-After aktiv"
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
    if not isinstance(doc,dict) or type(doc.get("id")) is not int or doc["id"]!=ident:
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


def fetch_item_metadata(blizzard, ident, locale, known_icon=None):
    """Fetch identity and media independently, always in the official namespace.

    Two item 404s do not establish that the independently addressed media ID
    is missing. A media result alone never establishes item mechanics/name.
    Transport failures remain errors rather than negative cache entries.
    """
    docs={}
    for language in ("de_DE","en_GB"):
        try:
            doc,_=blizzard.get(f"/data/wow/item/{ident}",namespace="static",locale=language)
            docs[language]=metadata(doc,ident,language)
        except TransportError as exc:
            if str(exc)!="Upstream HTTP 404":
                raise
    preferred=docs.get(locale) or docs.get("en_GB") or docs.get("de_DE") or {}
    icon=None
    media_status="media_not_requested"
    if docs or not safe_icon_url(known_icon):
        try:
            media,_=blizzard.get(f"/data/wow/media/item/{ident}",namespace="static",locale=locale)
            if not isinstance(media,dict) or type(media.get("id")) is not int or media["id"]!=ident:
                media_status="media_identity"
            elif not isinstance(media.get("assets"),list):
                media_status="media_shape"
            else:
                candidates=[a for a in media["assets"] if isinstance(a,dict) and a.get("key")=="icon"]
                icon=next((url for a in candidates if (url:=safe_icon_url(a.get("value")))),None)
                media_status="media_ok" if icon else "media_url_rejected" if candidates else "media_no_icon"
        except TransportError as exc:
            if str(exc)!="Upstream HTTP 404":
                raise
            media_status="media_404"
    return docs,preferred,icon,media_status


def refresh_market_metadata(s,blizzard,limit=None):
    limit=limit or s.metadata_batch
    if not s.blizzard_id or not s.blizzard_secret:
        return "Blizzard-Zugangsdaten fehlen"
    with connect(s) as c:
        paused=c.execute("""SELECT EXISTS(SELECT 1 FROM runtime_diagnostics WHERE market=%s
          AND component IN ('metadata','recipes','market') AND reason='rate_limited' AND recorded_at+retry_after_seconds*interval '1 second'>now()) AS paused""",(s.market,)).fetchone()["paused"]
        if paused:
            return "Blizzard-Metadaten: Retry-After aktiv"
        # Reuse only independently verified Blizzard names/icons from the old
        # collector, never guessed or third-party metadata. The new queue still
        # refreshes full metadata and both languages.
        c.execute("""UPDATE market_items i SET name_de=n.name FROM item_metadata n WHERE i.name_de IS NULL
          AND n.item_id=i.item_id AND n.region=%s AND n.locale='de_DE' AND n.status='ok' AND n.name IS NOT NULL""",(s.region,))
        c.execute("""UPDATE market_items i SET name_en=n.name FROM item_metadata n WHERE i.name_en IS NULL
          AND n.item_id=i.item_id AND n.region=%s AND n.locale='en_GB' AND n.status='ok' AND n.name IS NOT NULL""",(s.region,))
        c.execute("""UPDATE market_items i SET icon_url=v.icon_url FROM item_visual_metadata v
          WHERE i.icon_url IS NULL AND v.item_id=i.item_id AND v.region=%s AND v.locale=%s AND v.icon_url IS NOT NULL""",(s.region,s.item_locale))
        pending=c.execute("""SELECT i.item_id,i.icon_url FROM market_items i
          LEFT JOIN full_market_state f ON f.market=%s
          LEFT JOIN full_market_item_history h ON h.observation_id=f.observation_id AND h.item_id=i.item_id
          WHERE i.last_attempt IS NULL OR (i.status='ok' AND coalesce(i.tooltip->>'version','')<>'2') OR i.last_attempt<now()-CASE WHEN i.status='ok' AND i.icon_url IS NOT NULL THEN interval '7 days' WHEN i.status='ok' THEN interval '6 hours' ELSE interval '1 day' END
          ORDER BY (i.last_attempt IS NOT NULL AND i.status<>'ok'),(i.last_attempt IS NOT NULL AND coalesce(i.tooltip->>'version','')='2'),coalesce(h.units,0) DESC,i.item_id LIMIT %s""",(MARKET,limit)).fetchall()
    start=time.monotonic()
    def one(row):
        ident=row["item_id"]
        docs,preferred,icon,media_status=fetch_item_metadata(blizzard,ident,s.item_locale,row.get("icon_url"))
        values=(docs.get("de_DE",{}).get("name"),docs.get("en_GB",{}).get("name"),preferred.get("category"),preferred.get("subclass"),
                preferred.get("quality"),preferred.get("level"),preferred.get("binding"),icon,
                Jsonb(preferred["tooltip"]) if preferred.get("tooltip") else None)
        with connect(s) as c:
            c.execute("""UPDATE market_items SET name_de=coalesce(%s,name_de),name_en=coalesce(%s,name_en),
              category=coalesce(%s,category),subclass=coalesce(%s,subclass),quality=coalesce(%s,quality),
              item_level=coalesce(%s,item_level),binding=coalesce(%s,binding),icon_url=coalesce(%s,icon_url),
              tooltip=coalesce(%s,tooltip),last_attempt=now(),last_success=CASE WHEN %s='ok' THEN now() ELSE last_success END,status=%s
              WHERE item_id=%s""",(*values,"ok" if docs else "missing","ok" if docs else "missing",ident))
        return media_status
    counts=Counter()
    try:
        # Bounded batches avoid queueing thousands of requests after a fault.
        # Save successful items individually, wait for in-flight work only.
        with ThreadPoolExecutor(max_workers=s.metadata_workers) as pool:
            for offset in range(0,len(pending),s.metadata_workers):
                if time.monotonic()-start>45:
                    break
                futures=[pool.submit(one,row) for row in pending[offset:offset+s.metadata_workers]]
                failure=None
                for future in as_completed(futures):
                    try:
                        counts[future.result()]+=1
                    except TransportError as exc:
                        # Preserve successful work even when a sibling fails.
                        if failure is None or str(exc)=="Upstream HTTP 429": failure=exc
                if failure: raise failure
    except TransportError as exc:
        reason,http,retry=fault(exc)
        with connect(s) as c:
            event(c,s.market,"metadata","refresh","error",reason=reason,http_status=http,
                  retry_after_seconds=max(300,retry) if http==429 else retry,count=sum(counts.values()))
        raise
    finally:
        with connect(s) as c:
            for reason,count in counts.items():
                event(c,s.market,"metadata","refresh","ok" if reason=="media_ok" else "progress",reason=reason,count=count)
    return f"Metadaten: {sum(counts.values())} direkte Blizzard-IDs geprüft, {counts['media_ok']} Icon-URLs aufgelöst"
