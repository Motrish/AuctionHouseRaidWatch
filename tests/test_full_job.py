import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from email.utils import format_datetime
from threading import Event
from unittest.mock import Mock, patch
from auctionhouse.config import load
from auctionhouse.full_job import run_full_job, job_state, backoff_minutes
from auctionhouse.http import TransportError, retry_after_seconds
from test_full_capture import AT, capture

class FullJobUnitTests(unittest.TestCase):
    def test_explicit_gate_no_database_or_transport(self):
        with patch("auctionhouse.full_job.psycopg.connect",side_effect=AssertionError("not allowed")):
            self.assertEqual(run_full_job(None,None).status,"disabled")
            self.assertEqual(run_full_job(None,None,approved="true").status,"disabled")

    def test_rate_limit_and_retry_after(self):
        self.assertEqual(backoff_minutes(15,1,True),30)
        self.assertEqual(backoff_minutes(15,2,True),60)
        self.assertEqual(backoff_minutes(15,20,True),360)
        self.assertEqual(backoff_minutes(15,1),15)
        self.assertEqual(backoff_minutes(1440,3,True),1440)
        self.assertEqual(retry_after_seconds({"Retry-After":"120"}),120)
        self.assertEqual(retry_after_seconds({"Retry-After":format_datetime(AT+timedelta(seconds=150),usegmt=True)},AT),150)
        for h in [{},{"Retry-After":"-10"},{"Retry-After":"NaN"},{"Retry-After":"Tue, 29 Dec 2026 12:00:00"}]:
            self.assertEqual(retry_after_seconds(h,AT),0)

@unittest.skipUnless(os.getenv("RAIDWATCH_TEST_DATABASE_URL"),"Separate PostgreSQL test DB not configured")
class FullJobIntegration(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        from uuid import uuid4
        from auctionhouse.db import initialize
        self.dsn=os.environ["RAIDWATCH_TEST_DATABASE_URL"]
        self.schema="full_job_"+uuid4().hex
        with psycopg.connect(self.dsn,autocommit=True) as c:
            c.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.cleanup_schema)
        self.s=replace(load(),database_url=make_conninfo(self.dsn,options="-c search_path="+self.schema),poll_minutes=15)
        self.blizzard=Mock(s=self.s)
        initialize(self.s)

    def cleanup_schema(self):
        import psycopg
        from psycopg import sql
        with psycopg.connect(self.dsn,autocommit=True) as c:
            c.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))

    def run_at(self,at,fetch):
        return run_full_job(self.s,self.blizzard,approved=True,clock=lambda:at,fetch=fetch)

    def test_persistent_rate_backoff_restart_and_reset(self):
        from auctionhouse.db import connect
        bad=Mock(side_effect=TransportError("Upstream HTTP 429",retry_after=3600))
        first=self.run_at(AT,bad)
        self.assertEqual(first.status,"rate_limited")
        self.assertEqual(first.next_attempt,AT+timedelta(hours=1))
        self.assertEqual(self.run_at(AT+timedelta(minutes=30),bad).status,"not_due")
        self.assertEqual(bad.call_count,1)
        later=first.next_attempt
        second=self.run_at(later,Mock(side_effect=TransportError("Upstream HTTP 503")))
        self.assertEqual(second.status,"upstream_error")
        self.assertEqual(second.next_attempt,later+timedelta(minutes=30))
        final=second.next_attempt
        good=self.run_at(final,Mock(return_value=capture(final,final,final)))
        self.assertEqual(good.status,"stored")
        self.assertEqual(good.next_attempt,final+timedelta(minutes=15))
        with connect(self.s) as c:
            state=job_state(c)
            self.assertEqual(state["last_success"],final)
            self.assertEqual(state["failures"],0)
            self.assertEqual(state["status"],"ok")
            self.assertEqual(c.execute("SELECT count(*) n FROM full_market_observations").fetchone()["n"],1)

    def test_concurrent_job_and_crash_lease(self):
        from auctionhouse.db import connect
        started=Event(); release=Event()
        def waiting(_):
            started.set()
            if not release.wait(5):
                raise RuntimeError("test timed out")
            return capture(AT,AT,AT)
        with ThreadPoolExecutor(max_workers=2) as pool:
            future=pool.submit(self.run_at,AT,waiting)
            try:
                self.assertTrue(started.wait(5))
                self.assertEqual(self.run_at(AT,Mock(side_effect=AssertionError("must not fetch"))).status,"busy")
            finally:
                release.set()
            self.assertEqual(future.result(timeout=5).status,"stored")
        later=AT+timedelta(minutes=15)
        # Unexpected process exception simulates exit before completion; release
        # of its session lock and persisted lease protect a new process.
        with self.assertRaises(RuntimeError):
            self.run_at(later,Mock(side_effect=RuntimeError("crash fixture")))
        self.assertEqual(self.run_at(later,Mock(side_effect=AssertionError("not due"))).status,"not_due")
        lease=later+timedelta(minutes=15)
        good=self.run_at(lease,Mock(return_value=capture(lease,lease,lease)))
        self.assertEqual(good.status,"unchanged")
        with connect(self.s) as c:
            self.assertEqual(job_state(c)["failures"],0)
            self.assertEqual(job_state(c)["last_success"],lease)
            self.assertEqual(c.execute("SELECT count(*) n FROM full_market_observations").fetchone()["n"],1)

    def test_partial_or_stale_response_keeps_last_valid_snapshot(self):
        from auctionhouse.db import connect
        from auctionhouse.full_store import latest_full_market
        stored=self.run_at(AT,Mock(return_value=capture(AT,AT,AT)))
        later=AT+timedelta(minutes=15)
        fail=self.run_at(later,Mock(side_effect=TransportError("Upstream HTTP 503")))
        self.assertEqual(fail.status,"upstream_error")
        due=fail.next_attempt
        stale=self.run_at(due,Mock(return_value=capture(AT-timedelta(minutes=1),AT,due)))
        self.assertEqual(stale.status,"stale_source")
        with connect(self.s) as c:
            self.assertEqual(job_state(c)["last_success"],AT)
            self.assertEqual(job_state(c)["failures"],2)
            self.assertEqual(latest_full_market(c)["observation_id"],stored.observation_id)
            self.assertEqual(c.execute("SELECT count(*) n FROM full_market_offers").fetchone()["n"],2)
            self.assertEqual(c.execute("SELECT count(*) n FROM full_market_observations").fetchone()["n"],1)
