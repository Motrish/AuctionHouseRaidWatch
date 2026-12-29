"""Synthetic recipe exports only: IDs do not assert real Forever recipes."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from auctionhouse.recipe_import import read_manifest, reconcile, normalize_manifest, SOURCES


def recipe(spell=900000001, profession=9001):
    return {'spell_id':spell,'profession_id':profession,'name':'Synthetic recipe',
            'reagents':[{'item_id':900010002,'quantity':2},{'item_id':900010001,'quantity':3}],
            'outputs':[{'item_id':900010003,'min_quantity':1,'max_quantity':3}],
            'learn_sources':[{'type':'quest','id':900010004}], 'skill':275,'binding':'bop'}


def manifest(source, records=None, *, build='fixture-build-hotfix-1', complete=True):
    records = deepcopy([recipe()] if records is None else records)
    groups = {}
    for r in records:
        groups.setdefault(r['profession_id'],[]).append(r['spell_id'])
    return {'schema_version':1,'source':source,'dataset':'forever','build':build,'locale':'en_US',
            'captured_at':'2026-12-29T10:00:00+00:00','authorization_ref':'synthetic test only',
            'complete':complete,'records':records,
            'inventory':[{'profession_id':k,'spell_ids':v} for k,v in groups.items()]}


def bundle(records=None):
    return [manifest(source,records) for source in SOURCES]


class RecipeImport(unittest.TestCase):
    def test_new_ids_without_legacy_allowlist_and_order_independent_recipe_hash(self):
        docs=bundle([recipe(),recipe(900000002,9002)])
        baseline=reconcile(docs)
        self.assertEqual(baseline['counts'],{'discovered':2,'validated':2,'quarantined':0})
        self.assertTrue(baseline['complete_candidate'])
        self.assertFalse(baseline['authorization_verified'])
        self.assertTrue(all(r['api_core_verified'] for r in baseline['recipes']))
        for doc in docs:
            doc['records'].reverse()
            for row in doc['records']:
                row['reagents'].reverse()
        again=reconcile(docs)
        self.assertEqual([r['digest'] for r in baseline['recipes']],[r['digest'] for r in again['recipes']])
        self.assertEqual(baseline['recipes'][0]['recipe']['outputs'][0]['max_quantity'],3)

    def test_missing_source_and_api_evidence_are_not_complete(self):
        docs=bundle()
        report=reconcile(docs[:2]); self.assertFalse(report['complete_candidate'])
        self.assertEqual(report['coverage']['blizzard_api']['status'],'missing')
        self.assertFalse(report['recipes'][0]['api_core_verified'])
        report=reconcile(docs[:1]); self.assertEqual(report['counts']['quarantined'],1)
        self.assertEqual(report['recipes'],[])
        docs[2]['records'][0].pop('reagents')
        self.assertFalse(reconcile(docs)['complete_candidate'])

    def test_conflict_quarantine_and_revision_digest(self):
        docs=bundle(); old=reconcile(docs)['recipes'][0]['digest']
        docs[1]['records'][0]['reagents'][0]['quantity']=5
        report=reconcile(docs); self.assertEqual(report['recipes'],[])
        self.assertIn('reagents',report['quarantined'][0]['conflicts'])
        for doc in docs: doc['records'][0]['reagents'][0]['quantity']=5
        self.assertNotEqual(old,reconcile(docs)['recipes'][0]['digest'])

    def test_non_item_effect_and_unknown_output_are_distinct(self):
        nonitem=recipe(); nonitem['outputs']=[]; nonitem['non_item_result']={'effect_id':900010008}
        report=reconcile(bundle([nonitem])); self.assertTrue(report['complete_candidate'])
        self.assertEqual(report['recipes'][0]['recipe']['outputs'],[])
        del nonitem['non_item_result']; self.assertEqual(reconcile(bundle([nonitem]))['counts']['quarantined'],1)

    def test_differing_inventory_and_partial_exports(self):
        docs=bundle(); docs[2]=manifest('blizzard_api',[recipe(),recipe(900000009)])
        report=reconcile(docs)
        self.assertEqual(report['coverage']['wowhead_forever']['missing_spell_ids'],[900000009])
        self.assertFalse(report['complete_candidate'])
        docs=bundle(); docs[1]['complete']=False
        self.assertFalse(reconcile(docs)['complete_candidate'])

    def test_wrong_dataset_build_duplicate_inventory_and_invalid_quantities_rejected(self):
        for mutation in ('dataset','build','duplicate','inventory','quantity','bool','time','locale'):
            with self.subTest(mutation=mutation):
                docs=bundle(); first=docs[0]
                if mutation=='dataset': first['dataset']='retail'
                elif mutation=='build': first['build']='unmatched'
                elif mutation=='duplicate': first['records'].append(deepcopy(first['records'][0]))
                elif mutation=='inventory': first['inventory'][0]['spell_ids'].append(777777)
                elif mutation=='quantity': first['records'][0]['reagents'][0]['quantity']=0
                elif mutation=='bool': first['records'][0]['reagents'][0]['quantity']=True
                elif mutation=='time': first['captured_at']='2026-12-29T10:00:00'
                elif mutation=='locale': first['locale']='de_DE'
                with self.assertRaises(ValueError): reconcile(docs)
        with self.assertRaises(ValueError): reconcile([docs[1],docs[1]])

    def test_no_database_or_network_for_offline_cli(self):
        from auctionhouse.cli import main
        from io import StringIO
        with TemporaryDirectory() as tmp:
            paths=[]
            for n, doc in enumerate(bundle()):
                path=Path(tmp)/f'{n}.json'; path.write_text(json.dumps(doc)); paths.append(str(path))
            with patch('sys.argv',['cli','recipe-audit',*paths]), patch('auctionhouse.cli.load',side_effect=AssertionError('unexpected settings')), patch('auctionhouse.cli.connect',side_effect=AssertionError('unexpected DB')), patch('sys.stdout',new_callable=StringIO) as stdout:
                main(); self.assertEqual(json.loads(stdout.getvalue())['counts']['validated'],1)
            path=Path(tmp)/'duplicate.json'; path.write_text('{"a":1,"a":2}')
            with self.assertRaises(ValueError): read_manifest(path)

    def test_no_labelled_empty_complete_export(self):
        with self.assertRaises(ValueError): normalize_manifest(manifest('forever_client',[]))

    def test_explicit_no_reagents_is_not_unknown(self):
        entry=recipe(); entry['reagents']=[]
        self.assertTrue(reconcile(bundle([entry]))['complete_candidate'])
        entry['reagents']=None
        self.assertEqual(reconcile(bundle([entry]))['counts']['quarantined'],1)
