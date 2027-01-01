"""Single worker per market, persistent scheduling and bounded background AI calls."""
import logging
import time
from datetime import timedelta
import psycopg
from .config import load
from .catalog import load_catalog
from .db import (connect,initialize,save_snapshot,due,record_task,overview,latest,analysis_exists,store_analysis,now,timing_profile)
from .blizzard import Blizzard
from .market_runtime import capture_runtime, refresh_market_metadata
from .recipe_visuals import refresh_recipe_visuals
from .ai import market_report, require_provider_ready
from .full_market_ai import generate as full_market_report
from .news import forum_posts,hotfix_post,reconcile_news,tracked_forum_topics
from .events import process_news,process_checks
from .http import TransportError
from .item_visuals import CATEGORY_REPRESENTATIVES
from psycopg.types.json import Jsonb

log=logging.getLogger("auctionhouse.worker")

def capture(s,blizzard,catalog):
    offers,source_at=blizzard.fetch(catalog)
    sid=save_snapshot(s,offers,catalog,source_at)
    return f"New snapshot {sid}" if sid else "No new market observation (unchanged or older source)"

def features(row):
    return {k:row.get(k) for k in ("item_id","name","market","reference","delta","samples","units","minimum","cheap_units","p10","p90","signal","craft_cost","craft_saving","craft_status")}

def report(s,catalog):
    if s.full_market_enabled:
        return full_market_report(s)
    if not s.ai_enabled:
        return "KI deaktiviert: "+s.ai_issue
    with connect(s) as c:
        shot,rows=overview(c,s,catalog)
        if not shot:
            return "Waiting for market data"
        if shot["observed_at"]<now()-timedelta(hours=2) or (shot["source_at"] and shot["source_at"]<now()-timedelta(hours=2)):
            return "Market data stale; no new recommendations"
        if analysis_exists(c,s,"market","all",shot["id"]):
            return "Current snapshot already interpreted"
    candidates=sorted(rows,key=lambda r:(r["signal"]=="buy",-(r["delta"] or 0)),reverse=True)[:60]
    payload=market_report(s,[features(r) for r in candidates],"market")
    with connect(s) as c:
        store_analysis(c,s,"market","all",shot["id"],payload)
    return "Stored validated market analysis"

def item_jobs(s,catalog):
    if not s.ai_enabled:
        return "KI deaktiviert: "+s.ai_issue
    with connect(s) as c:
        shot,rows=overview(c,s,catalog)
        if not shot:
            return "Waiting for market data"
        # Stale and wrong-provider queued jobs cannot consume API calls.
        c.execute("""UPDATE item_jobs SET state='expired' WHERE market=%s AND state='pending'
          AND (snapshot_id<>%s OR provider<>%s OR model<>%s OR created_at<now()-interval '2 hours')""",
          (s.market,shot["id"],s.provider,s.model))
        if shot["observed_at"]<now()-timedelta(hours=2) or (shot["source_at"] and shot["source_at"]<now()-timedelta(hours=2)):
            return "Market data stale"
        jobs=c.execute("""SELECT * FROM item_jobs WHERE market=%s AND snapshot_id=%s AND provider=%s AND model=%s
             AND state='pending' AND next_attempt<=now() ORDER BY created_at LIMIT 3""",(s.market,shot["id"],s.provider,s.model)).fetchall()
    lookup={r["item_id"]:r for r in rows}
    for job in jobs:
        require_provider_ready(s)
        i=job["item_id"]
        with connect(s) as c:
            c.execute("""UPDATE item_jobs SET attempts=attempts+1,next_attempt=now()+interval '10 minutes',
                  state=CASE WHEN attempts>=2 THEN 'failed' ELSE state END WHERE market=%s AND item_id=%s AND snapshot_id=%s AND provider=%s AND model=%s""",
                      (s.market,i,shot["id"],s.provider,s.model))
        if i not in lookup:
            continue
        with connect(s) as c:
            timing=timing_profile(c,s,i)
        payload=market_report(s,[{**features(lookup[i]),"cheapest_historical_local_windows":timing}],"item")
        with connect(s) as c:
            store_analysis(c,s,"item",str(i),shot["id"],payload)
            c.execute("UPDATE item_jobs SET state='done' WHERE market=%s AND item_id=%s AND snapshot_id=%s AND provider=%s AND model=%s",
                      (s.market,i,shot["id"],s.provider,s.model))
    return f"Processed {len(jobs)} item requests"

def refresh_item_names(s,blizzard,catalog):
    if not s.blizzard_id or not s.blizzard_secret:
        return "Itemnamen: Blizzard-Zugangsdaten fehlen"
    with connect(s) as c:
        rows=c.execute("SELECT * FROM item_metadata WHERE region=%s AND locale=%s",(s.region,s.item_locale)).fetchall()
    checked={r["item_id"]:r for r in rows}
    cutoff=now()
    pending=[i for i in catalog if i not in checked or checked[i]["last_attempt"]<=cutoff-timedelta(days=7 if checked[i]["status"]=="ok" else 1)]
    found=missing=0
    for i in pending[:8]:
        name=blizzard.item_name(i,s.item_locale)
        status="ok" if name else "missing"
        with connect(s) as c:
            c.execute("""INSERT INTO item_metadata(region,locale,item_id,name,last_attempt,last_success,status)
                VALUES(%s,%s,%s,%s,now(),CASE WHEN %s='ok' THEN now() END,%s)
                ON CONFLICT(region,locale,item_id) DO UPDATE SET
                name=COALESCE(excluded.name,item_metadata.name),last_attempt=now(),
                last_success=COALESCE(excluded.last_success,item_metadata.last_success),status=excluded.status""",
                (s.region,s.item_locale,i,name,status,status))
        if name:
            found+=1
        else:
            missing+=1
    return f"Itemnamen: {found} aktualisiert, {missing} ohne API-Übersetzung, {max(0,len(pending)-8)} ausstehend"

def refresh_item_visuals(s,blizzard,catalog):
    if not s.blizzard_id or not s.blizzard_secret:
        return "Item-Icons: Blizzard-Zugangsdaten fehlen"
    with connect(s) as c:
        rows=c.execute("SELECT item_id,icon_url,tooltip,last_attempt FROM item_visual_metadata WHERE region=%s AND locale=%s",(s.region,s.item_locale)).fetchall()
    checked={r["item_id"]:r for r in rows}
    cutoff=now()
    pending=[i for i in catalog if i not in checked or checked[i]["last_attempt"]<=cutoff-timedelta(days=7 if checked[i]["icon_url"] and checked[i]["tooltip"] else 1)]
    representatives=set(CATEGORY_REPRESENTATIVES.values())
    pending.sort(key=lambda i:(i in checked,i not in representatives))
    start=time.monotonic()
    found=missing=failed=0
    for i in pending[:12]:
        if time.monotonic()-start>20: break
        try:
            icon,tooltip=blizzard.item_visual(i,s.item_locale)
        except TransportError as exc:
            # Authentication, rate limit and service-wide failures should not fan out.
            if str(exc).startswith(("Upstream HTTP 401","Upstream HTTP 403","Upstream HTTP 429","Upstream HTTP 5","Upstream connection")):
                raise
            failed+=1
            icon=tooltip=None
        with connect(s) as c:
            c.execute("""INSERT INTO item_visual_metadata(region,locale,item_id,icon_url,tooltip,last_attempt)
                VALUES(%s,%s,%s,%s,%s,now()) ON CONFLICT(region,locale,item_id) DO UPDATE SET
                icon_url=COALESCE(excluded.icon_url,item_visual_metadata.icon_url),
                tooltip=COALESCE(excluded.tooltip,item_visual_metadata.tooltip),last_attempt=now()""",
                (s.region,s.item_locale,i,icon,Jsonb(tooltip) if tooltip else None))
        if icon: found+=1
        else: missing+=1
    summary=f"Item-Icons: {found} aktualisiert, {missing} ohne Icon, {len(pending)-found-missing} ausstehend"
    if failed: raise TransportError(summary+f", {failed} fehlerhafte API-Antworten")
    return summary

def collect_news(s):
    if not s.news_enabled:
        return "News disabled"
    errors=[]
    details=[]
    count=0
    fields=("source_key","revision","topic","title","url","published_at","body")
    with connect(s) as c:
        tracked=tracked_forum_topics(c)
    for source_name,fn in (("forum_posts",lambda:forum_posts(tracked)),("hotfix_post",hotfix_post)):
        try:
            records=fn()
            if not isinstance(records,list) or any(
                not isinstance(n,dict) or any(k not in n for k in fields) for n in records
            ):
                raise ValueError("Invalid news collector result")
            inserted=0
            with connect(s) as c:
                for n in records:
                    created=n.get("source_created_at")
                    updated=n.get("source_updated_at")
                    result=c.execute("""INSERT INTO news(source_key,revision,topic,title,url,published_at,observed_at,body,source_created_at,source_updated_at)
                       VALUES(%s,%s,%s,%s,%s,%s,now(),%s,%s,%s) ON CONFLICT DO NOTHING""",
                       (*[n[k] for k in fields],created,updated))
                    inserted+=result.rowcount
                    if not result.rowcount and (created or updated):
                        # Enrich date metadata on previously imported revisions;
                        # never rewrite original event anchors or raw observation history.
                        c.execute("""UPDATE news SET source_created_at=coalesce(%s,source_created_at),
                           source_updated_at=greatest(%s,source_updated_at)
                           WHERE source_key=%s AND revision=%s AND
                           (source_created_at IS DISTINCT FROM coalesce(%s,source_created_at)
                            OR source_updated_at IS DISTINCT FROM greatest(%s,source_updated_at))""",
                           (created,updated,n["source_key"],n["revision"],created,updated))
            # Only count records after the source transaction committed successfully.
            count+=inserted
            details.append(f"{source_name}: {len(records)} observed, {inserted} new")
            if source_name=="forum_posts":
                if not records:
                    errors.append("forum_posts: no verified staff posts in bounded scan")
                if getattr(records,"failed",0):
                    errors.append(f"forum_posts: {records.failed} topic fetch failures")
        except (TransportError,ValueError,TypeError,KeyError) as exc:
            errors.append(f"{source_name}: {type(exc).__name__}")
    with connect(s) as c:
        reconcile_news(c)
    summary=f"Stored {count} new revisions" + (" ("+"; ".join(details)+")" if details else "")
    if errors:
        raise TransportError(summary+"; partial source failure: "+", ".join(errors))
    return summary

def supervised(s,name,interval,callback,*,force=False):
    if not force and not due(s,name,interval):
        return
    try:
        detail=callback() or "Completed"
        status="ok"
        if name in {"capture","market_ai","news"}:
            log.info("%s: %s",name,detail)
    except Exception as exc:
        # Never log exception bodies from API requests or database drivers.
        detail=str(exc) if isinstance(exc,TransportError) else type(exc).__name__
        status="error"
        log.warning("%s: %s",name,detail)
    with connect(s) as c:
        record_task(c,s,name,status,detail)

def run():
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    s=load()
    initialize(s)
    catalog=load_catalog()
    blizzard=Blizzard(s)
    first_full_attempt=True
    # Session-level advisory lock: one scheduler for a market; no duplicate AI jobs.
    while True:
        try:
            with connect(s) as lock:
                acquired=lock.execute("SELECT pg_try_advisory_lock(hashtext(%s)) AS locked",("worker:"+s.market,)).fetchone()["locked"]
                lock.commit()
                if not acquired:
                    time.sleep(20)
                    continue
                while True:
                    lock.execute("SELECT 1")
                    lock.commit()
                    if s.full_market_enabled and s.blizzard_id and s.blizzard_secret:
                        supervised(s,"capture",s.poll_minutes,lambda:capture_runtime(s,blizzard,catalog),force=first_full_attempt)
                        first_full_attempt=False
                        supervised(s,"market_metadata",1,lambda:refresh_market_metadata(s,blizzard))
                        if s.recipes_enabled:
                            supervised(s,"recipe_visuals",2,lambda:refresh_recipe_visuals(s,blizzard))
                    else:
                        supervised(s,"capture",s.poll_minutes,lambda:capture(s,blizzard,catalog))
                    supervised(s,"market_ai",s.ai_minutes,lambda:report(s,catalog))
                    supervised(s,"news",s.news_minutes,lambda:collect_news(s))
                    supervised(s,"event_classification",5,lambda:process_news(s,catalog))
                    supervised(s,"event_checks",5,lambda:process_checks(s))
                    supervised(s,"item_ai",1,lambda:item_jobs(s,catalog))
                    if not s.full_market_enabled:
                        supervised(s,"item_names",15,lambda:refresh_item_names(s,blizzard,catalog))
                        supervised(s,"item_visuals",5,lambda:refresh_item_visuals(s,blizzard,catalog))
                    time.sleep(10)
        except psycopg.Error:
            log.warning("Database unavailable; retry in 20 seconds")
            time.sleep(20)

if __name__=="__main__":
    run()
