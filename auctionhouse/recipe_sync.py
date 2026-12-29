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
    old={r["recipe_id"]:r["digest"] for r in c.execute(
        "SELECT recipe_id,digest FROM blizzard_recipe_records WHERE run_id=%s",(old_id,))}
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
    missing=len(old.keys()-seen)
    added=len(seen-old.keys())
    changed=sum(x[0] in old and old[x[0]]!=x[2] for x in records)
    if found:
        run_id=found["id"]
    else:
        run_id=c.execute("""INSERT INTO blizzard_recipe_runs(digest,captured_at,locale,inventory,recipe_count,requests)
          VALUES(%s,%s,%s,%s,%s,%s) RETURNING id""",(report["content_sha256"],report["finished_at"],report["locale"],
          Jsonb(report["inventory"]),len(records),report["request_count"])).fetchone()["id"]
        with c.cursor() as cur:
            cur.executemany("""INSERT INTO blizzard_recipe_records(run_id,recipe_id,definition,digest,profession_ids,item_ids,output_ids)
                VALUES(%s,%s,%s,%s,%s,%s,%s)""",[(run_id,*r) for r in records])
            cur.executemany("INSERT INTO market_items(item_id) VALUES(%s) ON CONFLICT DO NOTHING",[(i,) for i in item_ids])
    # Never delete earlier runs, including records absent from a later inventory.
    c.execute("""UPDATE blizzard_recipe_state SET run_id=%s,last_success=now(),daily_slot=%s,
        weekly_slot=CASE WHEN %s='full' THEN %s ELSE weekly_slot END,next_attempt=%s,
        status='ok',detail='Direct Blizzard API inventory; game-wide completeness not verified',
        added=%s,changed=%s,missing=%s,failures=0 WHERE singleton""",
        (run_id,plan["daily_slot"],plan["kind"],plan["weekly_slot"],plan["next_daily"],added,changed,missing))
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
            if old and old["next_attempt"]>current:
                return "not_due"
            plan=plan_discovery(current,last_daily_slot=old["daily_slot"] if old else None,
                                 last_full_slot=old["weekly_slot"] if old else None)
            if not plan["kind"]:
                c.execute("UPDATE blizzard_recipe_state SET next_attempt=%s WHERE singleton",(plan["next_daily"],))
                return "not_due"
            c.execute("""INSERT INTO blizzard_recipe_state(singleton,last_started,next_attempt,status,detail)
              VALUES(true,now(),%s,'running','Direct Blizzard inventory scan') ON CONFLICT(singleton) DO UPDATE SET
              last_started=now(),next_attempt=excluded.next_attempt,status='running',detail=excluded.detail""",
              (current+timedelta(hours=1),))
        try:
            # Always scan the official inventory; no undocumented incremental endpoint.
            report=fetch(client,approved=True,locale=s.item_locale,request_budget=s.recipe_request_budget,interval=0.35)
            with c.transaction():
                publish(c,report,plan)
            return "ok"
        except (TransportError,ValueError,TypeError,KeyError,psycopg.Error) as exc:
            detail=str(exc) if isinstance(exc,TransportError) else "API schema or database rejected"
            retry=max(3600,exc.retry_after if isinstance(exc,TransportError) else 0)
            with c.transaction():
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
