import unittest
from copy import deepcopy
from auctionhouse.recipe_client_export import convert_profit
from auctionhouse.recipe_import import reconcile


def sample(spell=900000001):
    return {'spell':spell,'name':'Synthetic craft','profession':'Engineering',
            'makes':{'item':900010001,'count':2},'reagents':[{'item':900010003,'count':3}],
            'recipe_items':[{'item':900010002,'learn_skill':200}],
            'sources':['trainer_inferred'],'skill':{'learn':30},'issues':[],
            'zockify':{'sources':['drop'],'where':['synthetic third party text']}}


def convert(rows, **kwargs):
    return convert_profit({'build':'1.60.1.12345','recipes':rows},
                          captured_at='2026-12-29T10:00:00Z',authorization_ref='synthetic only',**kwargs)


class ClientExport(unittest.TestCase):
    def test_partial_client_mechanics_and_no_inferred_source(self):
        manifest=convert([sample()]); self.assertFalse(manifest['complete'])
        self.assertIn('+hotfix-unverified:',manifest['build'])
        self.assertEqual(manifest['inventory'],[{'profession_id':202,'spell_ids':[900000001]}])
        r=manifest['records'][0]
        self.assertEqual(r['recipe_item_ids'],[900010002]); self.assertNotIn('learn_sources',r)
        self.assertNotIn('skill',r); self.assertNotIn('zockify',r)
        report=reconcile([manifest]); self.assertEqual(report['counts'],{'discovered':1,'validated':0,'quarantined':1})
        self.assertEqual(report['quarantined'][0]['candidate_fields']['outputs'][0]['max_quantity'],2)
        self.assertFalse(report['complete_candidate'])

    def test_exact_duplicates_dedup_and_multi_profession_remains_visible(self):
        first=sample(); multi=sample(900000002); other=deepcopy(multi); other['profession']='Leatherworking'
        manifest=convert([first,deepcopy(first),multi,other]); self.assertEqual(manifest['adapter_summary'],{'input_rows':4,'duplicate_rows':2,'excluded_distinct':1})
        self.assertEqual(len(manifest['records']),1); self.assertEqual(manifest['excluded'][0]['profession_ids'],[165,202])
        report=reconcile([manifest]); self.assertEqual(report['counts']['discovered'],2)
        self.assertEqual(report['quarantined'][1]['exclusions']['forever_client']['reason'],'conflicting_or_multi_profession_spell')

    def test_unknown_effect_and_source_issues_retained(self):
        row=sample(); row['makes']=None; row['issues']=['unnamed_reagent']
        report=reconcile([convert([row])]); entry=report['quarantined'][0]
        self.assertIsNone(entry['candidate_fields']['outputs'])
        self.assertEqual(entry['source_issues']['forever_client'],['output_effect_unverified','unnamed_reagent'])

    def test_adapter_summary_tampering_rejected(self):
        manifest=convert([sample()]); manifest['adapter_summary']['input_rows']=999
        with self.assertRaises(ValueError): reconcile([manifest])

    def test_exact_build_and_new_profession_fail_closed(self):
        self.assertEqual(convert([sample()],build_key='1.60.1.12345+verified-hotfix')['build'],'1.60.1.12345+verified-hotfix')
        with self.assertRaises(ValueError): convert([sample()],build_key='1.60.1.99999+other')
        row=sample(); row['profession']='Invalid'
        with self.assertRaises(ValueError): convert([row])
