"""Persistent full-market scheduling, not activated by the legacy worker.

Only an explicitly approved caller may attempt a capture. Session lock prevents
duplicate concurrent requests; a committed running marker survives a crash.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import psycopg
from psycopg.rows import dict_row
from .full_capture import MARKET, check_scope, fetch_full_market
from .full_store import persist
from .http import TransportError
from .diagnostics import event, fault

UTC=timezone.utc

@dataclass(frozen=True)
class JobOutcome:
    status: str
    observation_id: int | None = None
    next_attempt: datetime | None = None

def backoff_minutes(poll_minutes, failures, rate_limited=False):
    base=max(poll_minutes,30 if rate_limited else 5)
    return max(poll_minutes,min(360,base*2**min(max(0,failures-1),5)))

def job_state(c):
    return c.execute("SELECT * FROM full_market_job WHERE market=%s",(MARKET,)).fetchone()

def _next_failure(c, current, previous_failures, poll_minutes, reason, retry_after=0):
    failures=min(previous_failures+1, 1000000)
    delay=max(timedelta(minutes=backoff_minutes(poll_minutes,failures,reason=="rate_limited")),
              timedelta(seconds=retry_after))
    due=current+delay
    c.execute("""UPDATE full_market_job SET last_completed=%s,status=%s,
        failures=%s,next_attempt=%s,detail=%s WHERE market=%s""",
        (current,"error",failures,due,reason,MARKET))
    return JobOutcome(reason,next_attempt=due)

def run_full_job(settings, blizzard, *, approved=False, clock=lambda:datetime.now(UTC), fetch=fetch_full_market):
    # No production activation is implied by installing the code or migrating DB.
    # Do not even connect to the DB unless a separately approved caller opts in.
    if approved is not True:
        return JobOutcome("disabled")
    check_scope(settings)
    check_scope(blizzard.s)
    # Session-level lock holds across network calls, without an open transaction.
    # If process/connection dies PostgreSQL releases it automatically.
    with psycopg.connect(settings.database_url,row_factory=dict_row,autocommit=True,connect_timeout=5) as c:
        locked=c.execute("SELECT pg_try_advisory_lock(hashtext(%s)) AS locked",
                         ("full-job:"+MARKET,)).fetchone()["locked"]
        if not locked:
            return JobOutcome("busy")
        # Connection context closes session and releases lock (including exceptions).
        current=clock()
        with c.transaction():
            old=job_state(c)
            if old and old["next_attempt"]>current:
                return JobOutcome("not_due",next_attempt=old["next_attempt"])
            previous_failures=old["failures"] if old else 0
            if old and old["status"]=="running":
                previous_failures=min(previous_failures+1,1000000)
            # Delay restart after abrupt termination; session lock prevents concurrent
            # fetches even if real execution outlasts this conservative lease.
            crash_recovery=current+timedelta(minutes=max(10,settings.poll_minutes))
            c.execute("""INSERT INTO full_market_job(market,last_started,status,next_attempt,failures,detail)
                VALUES(%s,%s,'running',%s,%s,'capture_started')
                ON CONFLICT(market) DO UPDATE SET last_started=excluded.last_started,status='running',
                   next_attempt=excluded.next_attempt,failures=excluded.failures,detail='capture_started'""",
                (MARKET,current,crash_recovery,previous_failures))
        def observe(phase,status,exc,count):
            reason,http,retry=fault(exc) if exc else (None,None,None)
            event(c,MARKET,"market",phase,status,reason=reason,http_status=http,count=count,retry_after_seconds=retry)
        event(c,MARKET,"market","capture","start")
        try:
            result=fetch(blizzard,observer=observe) if fetch is fetch_full_market else fetch(blizzard)
            with c.transaction():
                stored=persist(c,result)
                finished=clock()
                if stored.status=="older":
                    event(c,MARKET,"market","publish","error",reason="stale_source")
                    return _next_failure(c,finished,previous_failures,settings.poll_minutes,"stale_source")
                due=finished+timedelta(minutes=settings.poll_minutes)
                c.execute("""UPDATE full_market_job SET last_completed=%s,last_success=%s,status='ok',
                    failures=0,next_attempt=%s,detail=%s WHERE market=%s""",
                    (finished,finished,due,stored.status,MARKET))
                event(c,MARKET,"market","publish","ok",reason=stored.status,count=len(result.offers),elapsed_ms=max(0,int((finished-current).total_seconds()*1000)))
                return JobOutcome(stored.status,stored.observation_id,due)
        except TransportError as exc:
            # Only known categories, not exception bodies, tokens or upstream URLs.
            reason="rate_limited" if str(exc)=="Upstream HTTP 429" else "upstream_error"
            with c.transaction():
                kind,http,retry=fault(exc)
                event(c,MARKET,"market","capture","error",reason=kind,http_status=http,retry_after_seconds=max(300,retry) if http==429 else retry,elapsed_ms=max(0,int((clock()-current).total_seconds()*1000)))
                return _next_failure(c,clock(),previous_failures,settings.poll_minutes,reason,
                                     exc.retry_after if reason=="rate_limited" else 0)
        except (ValueError,psycopg.Error) as exc:
            # Persist rolled back before marking the error. A broken connection can
            # also prevent this write; the committed running lease then protects a restart.
            with c.transaction():
                kind,http,retry=fault(exc)
                event(c,MARKET,"market","publish","error",reason=kind,http_status=http,retry_after_seconds=retry)
                return _next_failure(c,clock(),previous_failures,settings.poll_minutes,"capture_rejected")
