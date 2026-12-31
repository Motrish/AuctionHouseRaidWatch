"""Periodic direct Blizzard capture, immutable catalog revisions and atomic pointer."""
import hashlib
import json
import logging
import time
from datetime import timedelta
import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from .blizzard import Blizzard
from .config import load
from .db import initialize, now
from .diagnostics import event, fault
from .http import TransportError
from .recipe_blizzard import capture
from .recipe_discovery import plan_discovery

log=logging.getLogger(__name__)


def state(c):
    return c.execute("SELECT * FROM blizzard_recipe_state WHERE singleton").fetchone()


def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def publish(c, report, plan):
    # This function is called only with an in-process successful direct API capture,
    # never from uploads or the older third-party staging pipeline.
    if (report["source"]!="blizzard_api" or report["namespace"]!="static-forever-eu"
            or report["inventory_enumerated"] is not True or not report["records"]):
        raise ValueError("Invalid direct catalog")
    prior=state(c)
    old_id=prior["run_id"] if prior else None
    old_rows={r["recipe_id"]:r for r in c.execute(
        "SELECT recipe_id,digest,definition FROM blizzard_recipe_records WHERE run_id=%s",(old_id,))}
    old={rid:r["digest"] for rid,r in old_rows.items()}
    found=c.execute("SELECT id FROM blizzard_recipe_runs WHERE digest=%s",(report["content_sha256"],)).fetchone()
    records=[]
    seen=set()
    item_ids=set()
    for r in report["records"]:
        rid=r["blizzard_recipe_id"]
        if rid in seen:
            raise ValueError("Duplicate direct recipe ID")
        seen.add(rid)
        outputs=sorted(set(r["outputs"].values()))
        items=sorted(set(outputs)|{m["item_id"] for m in r["reagents"] or []})
        professions=sorted({m["profession_id"] for m in r["memberships"]})
        if not professions:
            raise ValueError("Missing profession membership")
        records.append((rid,Jsonb(r),digest(r),professions,items,outputs))
        item_ids.update(items)
    missing_ids=sorted(old.keys()-seen)
    added_ids=sorted(seen-old.keys())
    changed_ids=sorted(x[0] for x in records if x[0] in old and old[x[0]]!=x[2])
    missing,added,changed=len(missing_ids),len(added_ids),len(changed_ids)
    if found:
        run_id=found["id"]
    else:
        run_id=c.execute("""INSERT INTO blizzard_recipe_runs(digest,captured_at,locale,inventory,recipe_count,requests)
          VALUES(%s,%s,%s,%s,%s,%s) RETURNING id""",(report["content_sha256"],report["finished_at"],report["locale"],
          Jsonb(report["inventory"]),len(records),report["request_count"])).fetchone()["id"]
        with c.cursor() as cur:
            cur.executemany("""INSERT INTO blizzard_recipe_records(run_id,recipe_id,definition,digest,profession_ids,item_ids,output_ids)
                VALUES(%s,%s,%s,%s,%s,%s,%s)""",[(run_id,*r) for r in records])
            cur.executemany("INSERT INTO market_items(item_id) VALUES(%s) ON CONFLICT DO NOTHING",[(i,) for i in sorted(item_ids)])
    # A partial response may populate an empty initial catalog or add information,
    # but must never replace a previously published inventory with missing IDs.
    partial=bool(report.get("incomplete_professions"))
    if partial and missing and old_id:
        raise ValueError("Missing profession inventory")
    if any(rid in old_rows and not old_rows[rid]["definition"].get("mechanics_issue")
           for rid in report.get("unknown_mechanics",[])):
        raise ValueError("Recipe mechanics unknown")
    detail=(f"Partial Blizzard inventory: {len(report.get('incomplete_professions',[]))} unsupported professions; "
            f"{len(report.get('unknown_mechanics',[]))} recipes with unknown mechanics"
            if partial or report.get("unknown_mechanics") else "Direct Blizzard API inventory; game-wide completeness not verified")
    # Names embedded in verified Blizzard item references fill gaps even if
    # the separate item resource is unavailable. Never overwrite known names.
    update_names=("UPDATE market_items SET name_de=coalesce(name_de,%s) WHERE item_id=%s" if report["locale"]=="de_DE"
                  else "UPDATE market_items SET name_en=coalesce(name_en,%s) WHERE item_id=%s")
    names={}
    for record in report["records"]:
        for key,label in record.get("item_names",{}).items():
            if int(key) in item_ids: names[int(key)]=label
    if names:
        with c.cursor() as cur:
            cur.executemany(update_names,
                            [(label,ident) for ident,label in names.items()])
    # Audit each completed comparison, even if its immutable catalog is reused.
    c.execute("""INSERT INTO blizzard_recipe_publications
        (previous_run_id,run_id,schedule_kind,request_count,added_ids,changed_ids,missing_ids,
         incomplete_professions,unknown_mechanics) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (old_id,run_id,plan["kind"] or "delta",report["request_count"],added_ids,changed_ids,missing_ids,
         sorted(report.get("incomplete_professions",[])),sorted(report.get("unknown_mechanics",[]))))
    # Never delete earlier runs, including records absent from a later inventory.
    c.execute("""UPDATE blizzard_recipe_state SET run_id=%s,last_success=now(),daily_slot=%s,
        weekly_slot=CASE WHEN %s='full' THEN %s ELSE weekly_slot END,next_attempt=%s,
        status='ok',detail=%s,
        added=%s,changed=%s,missing=%s,failures=0 WHERE singleton""",
        (run_id,plan["daily_slot"],plan["kind"],plan["weekly_slot"],plan["next_daily"],detail,added,changed,missing))
    return run_id


def sync_once(s, client, *, fetch=capture):
    if not s.recipes_enabled or not s.blizzard_id or not s.blizzard_secret:
        return "disabled"
    with psycopg.connect(s.database_url,row_factory=dict_row,autocommit=True,connect_timeout=5) as c:
        if not c.execute("SELECT pg_try_advisory_lock(31874013) AS locked").fetchone()["locked"]:
            return "busy"
        current=now()
        with c.transaction():
            old=state(c)
            paused=c.execute("""SELECT max(recorded_at+retry_after_seconds*interval '1 second') AS until
                FROM runtime_diagnostics WHERE market=%s AND reason='rate_limited'
                AND recorded_at+retry_after_seconds*interval '1 second'>now()""",(s.market,)).fetchone()["until"]
            if paused: return "not_due"
            if old and old["next_attempt"]>current:
                # The session lock above proves no other importer is active.
                # A crash can leave a running marker/one-hour lease behind;
                # wait five minutes from its start before safe recovery.
                if (old["status"]!="running" or not old["last_started"]
                        or old["last_started"]>current-timedelta(minutes=5)):
                    return "not_due"
            plan=plan_discovery(current,last_daily_slot=old["daily_slot"] if old else None,
                                 last_full_slot=old["weekly_slot"] if old else None)
            if not plan["kind"]:
                plan["kind"]="delta"  # additional bounded periodic reconciliation
            c.execute("""INSERT INTO blizzard_recipe_state(singleton,last_started,next_attempt,status,detail)
              VALUES(true,now(),%s,'running','Direct Blizzard inventory scan') ON CONFLICT(singleton) DO UPDATE SET
              last_started=now(),next_attempt=excluded.next_attempt,status='running',detail=excluded.detail""",
              (current+timedelta(hours=1),))
        def observe(phase,status,exc,count):
            reason,http,retry=fault(exc) if exc else (None,None,None)
            event(c,s.market,"recipes",phase,status,reason=reason,http_status=http,count=count,retry_after_seconds=retry)
        event(c,s.market,"recipes","inventory","start")
        try:
            # Always scan the official inventory; no undocumented incremental endpoint.
            report=fetch(client,approved=True,locale=s.item_locale,request_budget=s.recipe_request_budget,interval=1/s.recipe_rps if fetch is capture else 0.35,**({"observer":observe,"allow_partial":True,"workers":s.recipe_workers,"fallback_budget":200} if fetch is capture else {}))
            with c.transaction():
                plan["next_daily"]=min(plan["next_daily"],now()+timedelta(hours=s.recipe_refresh_hours))
                publish(c,report,plan)
                event(c,s.market,"recipes","publish","ok",reason="partial_inventory" if report.get("incomplete_professions") or report.get("unknown_mechanics") else "inventory_complete",count=len(report["records"]),elapsed_ms=max(0,int((now()-current).total_seconds()*1000)))
            return "ok"
        except (TransportError,ValueError,TypeError,KeyError,psycopg.Error) as exc:
            kind,http,_=fault(exc)
            detail=kind+(f" (HTTP {http})" if http else "")
            # A network interruption can happen even before the first index
            # fetch. Retry sooner, backing off on consecutive failures; never
            # accelerate rate limits, authentication errors or schema rejects.
            delay=min(3600,300*2**min(old["failures"] if old else 0,4)) if kind=="connection" or http in (500,502,503,504) else 3600
            retry=max(delay,exc.retry_after if isinstance(exc,TransportError) else 0)
            with c.transaction():
                kind,http,_=fault(exc)
                event(c,s.market,"recipes","inventory","error",reason=kind,http_status=http,retry_after_seconds=retry,elapsed_ms=max(0,int((now()-current).total_seconds()*1000)))
                c.execute("""UPDATE blizzard_recipe_state SET status='error',detail=%s,failures=failures+1,
                    next_attempt=%s WHERE singleton""",(detail,now()+timedelta(seconds=retry)))
            return "error"


def run():
    logging.basicConfig(level=logging.INFO)
    s=load()
    client=Blizzard(s)
    initialized=False
    while True:
        try:
            if not initialized:
                initialize(s)
                initialized=True
            status=sync_once(s,client)
            if status not in {"not_due","busy","disabled"}:
                log.info("Direct recipe synchronization: %s",status)
        except psycopg.Error:
            initialized=False
            log.warning("Recipe database unavailable")
        time.sleep(60)


if __name__=="__main__":
    run()
