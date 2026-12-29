import unittest
from types import SimpleNamespace
from unittest.mock import patch
from auctionhouse.http import TransportError
from auctionhouse.recipe_api_probe import probe


class Client:
    def __init__(self):
        self.s=SimpleNamespace(region='eu')
        self.calls=[]
        self.data={
            '/data/wow/profession/index':{'professions':[{'id':171}]},
            '/data/wow/profession/171':{'id':171,'skill_tiers':[{'id':9001}]},
            '/data/wow/profession/171/skill-tier/9001':{'id':9001,'categories':[{'recipes':[{'id':9002,'key':{'href':'https://example.invalid'}}]}]},
            '/data/wow/recipe/9002':{'id':9002,'name':'fixture','reagents':[], 'crafted_quantity':{'value':1}},
        }
    def get(self,path,**kwargs):
        self.calls.append((path,kwargs))
        value=self.data[path]
        if isinstance(value,Exception): raise value
        return value,{}


class RecipeProbe(unittest.TestCase):
    def test_explicit_gate_and_scope(self):
        c=Client()
        with self.assertRaises(PermissionError): probe(c)
        c.s.region='us'
        with self.assertRaises(ValueError): probe(c,approved=True)
        self.assertEqual(c.calls,[])
    def test_bounded_sample_keeps_recipe_id_distinct(self):
        c=Client(); report=probe(c,approved=True)
        self.assertEqual(report['status'],'sample_available'); self.assertEqual(len(c.calls),4)
        self.assertEqual(report['selected_recipe_id'],9002)
        self.assertTrue(report['recipe_field_presence']['reagents']); self.assertFalse(report['recipe_field_presence']['spell'])
        self.assertFalse(report['full_inventory']); self.assertFalse(report['publication_authorized'])
        self.assertTrue(all(kwargs=={'namespace':'static','locale':'en_GB'} for _,kwargs in c.calls))
    def test_404_429_and_schema_mismatch_fail_without_following_links(self):
        for failure in (TransportError('Upstream HTTP 404'),TransportError('Upstream HTTP 429',retry_after=60),{'not_the_expected_index':[]}):
            c=Client(); c.data['/data/wow/profession/index']=failure
            report=probe(c,approved=True)
            self.assertNotEqual(report['status'],'sample_available'); self.assertEqual(len(c.calls),1)
            if isinstance(failure,TransportError): self.assertEqual(report['retry_after_seconds'],failure.retry_after)
        c=Client(); self.assertEqual(probe(c,approved=True,recipe_id=9999)['status'],'schema_or_scope_unverified'); self.assertEqual(len(c.calls),3)
    def test_cli_no_settings_or_test_credentials_by_default(self):
        from auctionhouse.recipe_api_probe import main
        from io import StringIO
        for args in ([],['--execute-test-probe']):
            with patch('sys.argv',['probe',*args]),patch.dict('os.environ',{'BLIZZARD_CLIENT_ID':'not-read','BLIZZARD_CLIENT_SECRET':'not-read'},clear=True),patch('sys.stderr',new_callable=StringIO),patch('auctionhouse.recipe_api_probe.Blizzard',side_effect=AssertionError('unexpected client')):
                with self.assertRaises(SystemExit): main()
