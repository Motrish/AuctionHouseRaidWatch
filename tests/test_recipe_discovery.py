from datetime import datetime, timezone
import unittest
from auctionhouse.recipe_discovery import compare_runs, plan_discovery


def at(value): return datetime.fromisoformat(value.replace('Z','+00:00'))


class DiscoverySchedule(unittest.TestCase):
    def test_daily_berlin_catchup_and_no_duplicate(self):
        now=at('2026-12-29T10:00:00Z')
        result=plan_discovery(now,last_daily_slot=at('2026-12-28T02:00:00Z'),last_full_slot=at('2026-12-27T02:00:00Z'),last_build='same',observed_build='same')
        self.assertEqual((result['kind'],result['daily_slot'],result['next_daily']),('delta',at('2026-12-29T02:00:00Z'),at('2026-12-30T02:00:00Z')))
        again=plan_discovery(now,last_daily_slot=result['daily_slot'],last_full_slot=result['weekly_slot'],last_build='same',observed_build='same')
        self.assertIsNone(again['kind'])
    def test_weekly_backlog_and_build_trigger(self):
        now=at('2026-12-29T10:00:00Z'); daily=at('2026-12-29T02:00:00Z')
        missed=plan_discovery(now,last_daily_slot=daily,last_full_slot=at('2026-12-20T02:00:00Z'),last_build='a',observed_build='a')
        self.assertEqual(missed['kind'],'full'); self.assertEqual(missed['weekly_slot'],at('2026-12-27T02:00:00Z'))
        changed=plan_discovery(now,last_daily_slot=daily,last_full_slot=missed['weekly_slot'],last_build='a',observed_build='b')
        self.assertEqual((changed['kind'],changed['reason']),('delta','build_changed'))
    def test_dst_spring_and_fall_keep_local_0300(self):
        spring=plan_discovery(at('2026-03-29T01:15:00Z'))
        self.assertEqual(spring['daily_slot'],at('2026-03-29T01:00:00Z')); self.assertEqual(spring['kind'],'full')
        before=plan_discovery(at('2026-03-29T00:55:00Z'))
        self.assertEqual(before['daily_slot'],at('2026-03-28T02:00:00Z'))
        fall=plan_discovery(at('2026-10-25T02:15:00Z'))
        self.assertEqual(fall['daily_slot'],at('2026-10-25T02:00:00Z'))
    def test_invalid_or_future_time_rejected(self):
        with self.assertRaises(ValueError): plan_discovery(datetime(2026,1,1))
        with self.assertRaises(ValueError): plan_discovery(at('2026-12-29T10:00:00Z'),last_daily_slot=at('2027-01-01T00:00:00Z'))
        with self.assertRaises(ValueError): plan_discovery(at('2026-12-29T10:00:00Z'),weekly_day=7)


class RecipeDelta(unittest.TestCase):
    def test_new_change_resolution_quarantine_and_absence_distinct(self):
        def fixture(run,build,complete,items):
            return {'run':{'id':run,'build':build,'complete_candidate':complete},'entries':[{'spell_id':k,'status':s,'content_hash':h} for k,s,h in items]}
        old=fixture(1,'old',True,[(1,'validated','a'),(2,'validated','b'),(3,'quarantined',None),(4,'validated','d'),(5,'validated','e')])
        new=fixture(2,'new',False,[(1,'validated','a'),(2,'validated','changed'),(3,'validated','c'),(4,'quarantined',None),(6,'validated','f')])
        result=compare_runs(old,new)
        self.assertEqual([result[k] for k in ('added','changed','unchanged','resolved','quarantined','missing')],[[6],[2],[1],[3],[4],[5]])
        self.assertTrue(result['build_changed']); self.assertFalse(result['complete_candidate']); self.assertEqual(result['archived'],[])
        new['run']['complete_candidate']=True
        self.assertEqual(compare_runs(old,new)['archive_candidates_require_independent_review'],[5])
        self.assertEqual(compare_runs(old,new)['archived'],[])

    def test_cli_diff_uses_readonly_transaction(self):
        from contextlib import contextmanager
        from io import StringIO
        import json
        from unittest.mock import patch, Mock
        from auctionhouse.cli import main
        row={'run':{'id':2,'build':'b','complete_candidate':False},'entries':[]}
        conn=Mock()
        @contextmanager
        def connection(_): yield conn
        with patch('sys.argv',['cli','recipe-diff','2']),patch('auctionhouse.cli.load',return_value=None),patch('auctionhouse.cli.connect',connection),patch('auctionhouse.recipe_store.staged_run',return_value=row),patch('sys.stdout',new_callable=StringIO) as stdout:
            main(); report=json.loads(stdout.getvalue())
        conn.execute.assert_called_once_with('SET TRANSACTION READ ONLY'); self.assertEqual(report['current_run_id'],2)
        self.assertEqual(report['archived'],[])
