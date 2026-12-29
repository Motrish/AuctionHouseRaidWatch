import os
import unittest
from dataclasses import replace
from datetime import timedelta
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from auctionhouse.full_store import latest_full_market, save_full_market, summarize
from auctionhouse.config import load
from test_full_capture import AT, capture

class FullStoreUnitTests(unittest.TestCase):
    def test_summaries_keep_exact_variants_and_buyable_counts(self):
        rows=list(summarize(capture().offers))
        self.assertEqual([(r[0],r[3],r[4],r[5],r[8]) for r in rows],[(20725,1,1,3,34),(999999,1,1,4,50)])

@unittest.skipUnless(os.getenv("RAIDWATCH_TEST_DATABASE_URL"),"Separate PostgreSQL test DB not configured")
class FullStoreIntegration(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        from auctionhouse.db import initialize
        self.dsn=os.environ["RAIDWATCH_TEST_DATABASE_URL"]
        self.schema="full_store_"+uuid4().hex
        with psycopg.connect(self.dsn,autocommit=True) as c:
            c.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.cleanup_schema)
        self.s=replace(load(),database_url=make_conninfo(self.dsn,options="-c search_path="+self.schema))
        initialize(self.s)

    def cleanup_schema(self):
        import psycopg
        from psycopg import sql
        with psycopg.connect(self.dsn,autocommit=True) as c:
            c.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))

    def test_persistence_restart_and_raw_retention(self):
        from auctionhouse.db import connect
        one=save_full_market(self.s,capture())
        self.assertEqual(one.status,"stored")
        later=AT+timedelta(minutes=15)
        fetched=later+timedelta(minutes=1)
        same=save_full_market(self.s,capture(later,later,fetched))
        self.assertEqual((same.status,same.observation_id),("unchanged",one.observation_id))
        # Neither an older route nor a conflicting equal-timestamp response creates an observation.
        self.assertEqual(save_full_market(self.s,capture(AT,later,fetched,regular=200)).status,"older")
        with self.assertRaisesRegex(ValueError,"same route source timestamp"):
            save_full_market(self.s,capture(later,later,fetched,regular=200))
        with connect(self.s) as c:
            self.assertEqual(latest_full_market(c)["regular_source_at"],later)
            self.assertEqual(c.execute("SELECT count(*) n FROM full_market_observations").fetchone()["n"],1)
            raw=c.execute("SELECT buyout_total,unit_price FROM full_market_offers WHERE item_id=20725").fetchone()
            self.assertEqual(raw,{"buyout_total":101,"unit_price":None})
        newer=later+timedelta(minutes=15)
        two=save_full_market(self.s,capture(newer,later,newer+timedelta(minutes=1),regular=200))
        self.assertEqual(two.status,"stored")
        with connect(self.s) as c:
            self.assertEqual(latest_full_market(c)["observation_id"],two.observation_id)
            self.assertEqual(c.execute("SELECT count(*) n FROM full_market_variant_history").fetchone()["n"],4)
            self.assertEqual(c.execute("SELECT count(*) n FROM full_market_offers").fetchone()["n"],2)
            self.assertEqual(c.execute("SELECT count(*) n FROM snapshots").fetchone()["n"],0)
            self.assertEqual(c.execute("SELECT DISTINCT observation_id FROM full_market_offers").fetchone()["observation_id"],two.observation_id)

    def test_parallel_duplicate_and_transaction_rollback(self):
        import psycopg
        from auctionhouse.db import connect
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes=list(pool.map(lambda _:save_full_market(self.s,capture()),range(2)))
        self.assertEqual({o.status for o in outcomes},{"stored","unchanged"})
        one=outcomes[0].observation_id
        self.assertEqual(outcomes[1].observation_id,one)
        newer=AT+timedelta(minutes=15)
        # Duplicate route/id violates raw primary key after aggregate insertion;
        # atomic rollback must preserve the previous complete depth.
        bad=capture(newer,newer,newer+timedelta(minutes=1),regular=222)
        bad=replace(bad,offers=bad.offers+(bad.offers[0],))
        with self.assertRaises(psycopg.Error):
            save_full_market(self.s,bad)
        with connect(self.s) as c:
            self.assertEqual(latest_full_market(c)["observation_id"],one)
            self.assertEqual(c.execute("SELECT count(*) n FROM full_market_observations").fetchone()["n"],1)
            self.assertEqual(c.execute("SELECT count(*) n FROM full_market_offers").fetchone()["n"],2)
