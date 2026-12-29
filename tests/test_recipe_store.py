import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from uuid import uuid4
from unittest.mock import patch
from auctionhouse.recipe_store import stage_recipe_bundle, staged_run
from auctionhouse.config import load
from test_recipe_import import bundle, recipe


class StageGate(unittest.TestCase):
    def test_default_off_and_invalid_bundle_never_connect(self):
        with patch('auctionhouse.recipe_store.connect',side_effect=AssertionError('unexpected DB')):
            with self.assertRaises(PermissionError): stage_recipe_bundle(None,bundle())
            with self.assertRaises(ValueError): stage_recipe_bundle(None,[],approved=True)


@unittest.skipUnless(os.getenv('RAIDWATCH_TEST_DATABASE_URL'),'Separate PostgreSQL test DB not configured')
class RecipeStageIntegration(unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        from auctionhouse.db import initialize
        self.dsn=os.environ['RAIDWATCH_TEST_DATABASE_URL']
        self.schema='recipe_stage_'+uuid4().hex
        with psycopg.connect(self.dsn,autocommit=True) as conn:
            conn.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(self.schema)))
        self.addCleanup(self.cleanup_schema)
        self.s=replace(load(),database_url=make_conninfo(self.dsn,options='-c search_path='+self.schema))
        initialize(self.s)

    def cleanup_schema(self):
        import psycopg
        from psycopg import sql
        with psycopg.connect(self.dsn,autocommit=True) as conn:
            conn.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(self.schema)))

    def test_insert_idempotent_revision_and_quarantine_preserve_history(self):
        from auctionhouse.db import connect
        source=bundle([recipe(),recipe(900000002,9002)])
        first=stage_recipe_bundle(self.s,source,approved=True)
        self.assertEqual((first.status,first.validated,first.quarantined),('staged',2,0))
        self.assertTrue(first.complete_candidate)
        duplicate=stage_recipe_bundle(self.s,source,approved=True)
        self.assertEqual((duplicate.status,duplicate.run_id),('unchanged',first.run_id))
        # Same recipe content, new capture metadata: new run reuses both revisions.
        for doc in source: doc['captured_at']='2026-12-29T11:00:00+00:00'
        second=stage_recipe_bundle(self.s,source,approved=True)
        self.assertNotEqual(second.run_id,first.run_id)
        with connect(self.s) as c:
            baseline=staged_run(c,first.run_id)
            self.assertFalse(baseline['published']); self.assertFalse(baseline['authorization_verified'])
            self.assertEqual(baseline['entries'],staged_run(c,second.run_id)['entries'])
            self.assertEqual(c.execute('SELECT count(*) n FROM recipe_revisions').fetchone()['n'],2)
            self.assertEqual(c.execute('SELECT count(*) n FROM recipe_reagents').fetchone()['n'],4)
            self.assertEqual(c.execute('SELECT count(*) n FROM recipe_outputs').fetchone()['n'],2)
            self.assertEqual(c.execute('SELECT count(*) n FROM recipe_learn_sources').fetchone()['n'],2)
        source[1]['records'][0]['reagents'][0]['quantity']=7
        conflict=stage_recipe_bundle(self.s,source,approved=True)
        self.assertEqual((conflict.validated,conflict.quarantined),(1,1))
        with connect(self.s) as c:
            bad=staged_run(c,conflict.run_id)['entries'][0]
            self.assertEqual(bad['status'],'quarantined'); self.assertIn('reagents',bad['evidence']['conflicts'])
            self.assertEqual(staged_run(c,first.run_id),baseline)
        for doc in source: doc['records'][0]['reagents'][0]['quantity']=7
        changed=stage_recipe_bundle(self.s,source,approved=True)
        with connect(self.s) as c:
            self.assertNotEqual(staged_run(c,changed.run_id)['entries'][0]['content_hash'],baseline['entries'][0]['content_hash'])
            self.assertEqual(c.execute('SELECT count(*) n FROM recipe_revisions').fetchone()['n'],3)
            self.assertEqual(c.execute('SELECT count(*) n FROM recipe_quotes').fetchone()['n'],0)

    def test_parallel_stage_and_transaction_rollback(self):
        import psycopg
        from auctionhouse.db import connect
        source=bundle()
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes=list(pool.map(lambda _:stage_recipe_bundle(self.s,source,approved=True),range(2)))
        self.assertEqual({o.status for o in outcomes},{'staged','unchanged'})
        self.assertEqual(outcomes[0].run_id,outcomes[1].run_id)
        with connect(self.s) as c:
            c.execute('ALTER TABLE recipe_reagents ADD CONSTRAINT fixture_limit CHECK(quantity<=3)')
        for doc in source: doc['records'][0]['reagents'][0]['quantity']=9
        with self.assertRaises(psycopg.Error): stage_recipe_bundle(self.s,source,approved=True)
        with connect(self.s) as c:
            self.assertEqual(c.execute('SELECT count(*) n FROM recipe_import_runs').fetchone()['n'],1)
            self.assertEqual(c.execute('SELECT count(*) n FROM recipe_revisions').fetchone()['n'],1)
            self.assertEqual(c.execute('SELECT count(*) n FROM recipe_import_entries').fetchone()['n'],1)

    def test_nonitem_and_partial_run_never_overwrite_earlier_evidence(self):
        from auctionhouse.db import connect
        item=recipe(); item['outputs']=[]; item['non_item_result']={'effect_id':900010008}
        docs=bundle([item]); one=stage_recipe_bundle(self.s,docs,approved=True)
        two=stage_recipe_bundle(self.s,docs[:1],approved=True)
        self.assertFalse(two.complete_candidate); self.assertEqual(two.quarantined,1)
        with connect(self.s) as c:
            self.assertEqual(c.execute('SELECT count(*) n FROM recipe_outputs').fetchone()['n'],0)
            self.assertEqual(staged_run(c,one.run_id)['entries'][0]['definition']['non_item_result'],{'effect_id':900010008})
            self.assertEqual(staged_run(c,two.run_id)['entries'][0]['status'],'quarantined')
            self.assertIsNone(staged_run(c,999999999))
