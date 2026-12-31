from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from auctionhouse.http import TransportError
from auctionhouse.recipe_blizzard import capture, recipe_record


class Client:
    def __init__(self):
        self.s = SimpleNamespace(region="eu")
        # Synthetic contract fixtures; not real Forever recipe data.
        self.docs = {
            "/data/wow/profession/index": {"professions": [{"id": 1}, {"id": 2}]},
            "/data/wow/profession/1": {"id": 1, "name": "Fixture", "skill_tiers": [{"id": 9}]},
            "/data/wow/profession/2": {"id": 2, "skill_tiers": []},
            "/data/wow/profession/1/skill-tier/9": {"id": 9, "categories": [
                {"name": "One", "recipes": [{"id": 345}, {"id": 999999}]},
                {"name": "Two", "recipes": [{"id": 345}]}]},
            "/data/wow/recipe/345": {"id": 345, "name": "Fixture recipe",
                "crafted_item": {"id": 9, "key": {"href": "https://example.invalid"}},
                "crafted_quantity": {"value": 2},
                "reagents": [{"reagent": {"id": 8}, "quantity": 3}]},
            "/data/wow/recipe/999999": {"id": 999999, "spell": {"id": 123}},
        }
        self.calls = []

    def get(self, path, *, namespace, locale):
        self.calls.append((path, namespace, locale))
        doc = self.docs[path]
        if isinstance(doc, Exception):
            raise doc
        return deepcopy(doc), {}


class BlizzardCaptureTests(unittest.TestCase):
    @patch("auctionhouse.recipe_blizzard.time.sleep")
    def test_enumerates_all_ids_once_with_no_third_party_or_inferred_spell(self, sleep):
        client = Client()
        result = capture(client, approved=True, locale="de_DE")
        self.assertEqual(result["source"], "blizzard_api")
        self.assertEqual(result["namespace"], "static-forever-eu")
        self.assertEqual(result["request_count"], 6)
        self.assertEqual(len(result["records"]), 2)
        row, missing = result["records"]
        self.assertEqual(row["blizzard_recipe_id"], 345)
        self.assertIsNone(row["spell_id"])
        self.assertEqual(row["crafted_quantity"], {"minimum": 2, "maximum": 2})
        self.assertEqual(row["outputs"], {"crafted_item": 9})
        self.assertEqual(len(row["memberships"]), 2)
        self.assertEqual(missing["spell_id"], 123)
        self.assertIsNone(missing["reagents"])
        self.assertIsNone(missing["crafted_quantity"])
        self.assertFalse(result["publication_authorized"])
        self.assertFalse(result["game_completeness_verified"])
        self.assertIsNone(result["build"])
        self.assertTrue(all(ns == "static" and loc == "de_DE" for _, ns, loc in client.calls))
        self.assertEqual(sleep.call_count, 5)
        self.assertEqual(result["content_sha256"], capture(Client(), approved=True, locale="de_DE")["content_sha256"])

    @patch("auctionhouse.recipe_blizzard.time.sleep")
    def test_budget_and_scope_fail_closed(self, _):
        for kwargs in ({"approved": False}, {"approved": True, "locale": "en_US"},
                       {"approved": True, "request_budget": 0}, {"approved": True, "interval": 0}):
            client = Client()
            with self.assertRaises((PermissionError, ValueError)):
                capture(client, **kwargs)
            self.assertEqual(client.calls, [])
        client = Client()
        with self.assertRaises(ValueError):
            capture(client, approved=True, request_budget=5)
        self.assertEqual(len(client.calls), 4)
        client = Client()
        client.s.region = "us"
        with self.assertRaises(ValueError):
            capture(client, approved=True)
        self.assertFalse(client.calls)

    @patch("auctionhouse.recipe_blizzard.time.sleep")
    def test_unavailable_rate_limited_or_partial_never_returns_export(self, _):
        for code in (401, 404, 429, 503):
            client = Client()
            client.docs["/data/wow/recipe/345"] = TransportError(f"Upstream HTTP {code}")
            with self.assertRaisesRegex(TransportError, str(code)):
                capture(client, approved=True)
            self.assertEqual(len(client.calls), 5)

    @patch("auctionhouse.recipe_blizzard.time.sleep")
    def test_empty_paginated_duplicate_or_wrong_identity_fails(self, _):
        for path, replacement in (
            ("/data/wow/profession/index", {"professions": []}),
            ("/data/wow/profession/index", {"professions": [{"id": 1}, {"id": 1}]}),
            ("/data/wow/profession/index", {"professions": [{"id": 1}], "_links": {"next": {"href": "https://example.invalid"}}}),
            ("/data/wow/profession/1", {"id": 2, "skill_tiers": []}),
            ("/data/wow/profession/1/skill-tier/9", {"id": 9, "categories": []}),
            ("/data/wow/recipe/345", {"id": 346}),
        ):
            client = Client()
            client.docs[path] = replacement
            with self.subTest(path=path, replacement=replacement), self.assertRaises(ValueError):
                capture(client, approved=True)

    def test_unknown_mechanics_and_faction_outputs_not_guessed(self):
        row = recipe_record({"id": 12, "reagents": [], "alliance_crafted_item": {"id": 3},
                             "horde_crafted_item": {"id": 4},
                             "crafted_quantity": {"minimum": 1, "maximum": 3}}, 12, "en_GB")
        self.assertEqual(row["reagents"], [])
        self.assertEqual(row["outputs"], {"alliance_crafted_item": 3, "horde_crafted_item": 4})
        self.assertEqual(row["crafted_quantity"], {"minimum": 1, "maximum": 3})
        self.assertIsNone(recipe_record({"id": 12, "crafted_quantity": {"average": 2}}, 12, "en_GB")["crafted_quantity"])
        for bad in ({"id": 12, "crafted_quantity": {"minimum": 3, "maximum": 1}},
                    {"id": 12, "reagents": [{"reagent": {"id": 1}, "quantity": True}]}):
            with self.assertRaises(ValueError):
                recipe_record(bad, 12, "en_GB")

    @patch("auctionhouse.recipe_blizzard.time.sleep")
    def test_explicit_flat_profession_and_unknown_mechanics(self,_):
        client=Client()
        client.docs["/data/wow/profession/1"]={"id":1,"recipes":[{"id":345},{"id":999999}]}
        client.docs["/data/wow/profession/2"]={"id":2}
        client.docs["/data/wow/recipe/345"]["crafted_quantity"]={"value":2.0}
        client.docs["/data/wow/recipe/999999"]["reagents"]=[{"reagent":{"id":8},"quantity":False}]
        result=capture(client,approved=True,allow_partial=True)
        self.assertEqual(result["incomplete_professions"],[2])
        self.assertEqual(result["unknown_mechanics"],[999999])
        self.assertEqual(result["records"][0]["crafted_quantity"]["minimum"],2)
        self.assertIsNone(result["records"][0]["memberships"][0]["skill_tier_id"])
        self.assertIsNone(result["records"][1]["reagents"])
        self.assertEqual(result["records"][1]["mechanics_issue_reasons"],["invalid_reagents"])
        self.assertEqual(result["records"][1]["outputs"],recipe_record(client.docs["/data/wow/recipe/999999"] | {"reagents":None},999999,"en_GB")["outputs"])

    @patch("auctionhouse.recipe_blizzard.time.sleep")
    def test_partial_indexed_404_stays_unknown_and_budget_counts_attempt(self,_):
        c=Client()
        c.docs["/data/wow/recipe/345"]=TransportError("Upstream HTTP 404")
        result=capture(c,approved=True,allow_partial=True)
        self.assertEqual(result["request_count"],6)
        self.assertEqual(result["unknown_mechanics"],[345])
        self.assertTrue(result["records"][0]["mechanics_issue"])
        self.assertEqual(result["records"][0]["mechanics_issue_reasons"],["resource_404"])
        self.assertIsNone(result["records"][0]["reagents"])
        self.assertEqual(result["records"][0]["outputs"],{})
        self.assertEqual(len(result["records"]),2)
        c.docs["/data/wow/recipe/345"]=TransportError("Upstream HTTP 429",retry_after=60)
        with self.assertRaises(TransportError):
            capture(c,approved=True,allow_partial=True)

    @patch("auctionhouse.recipe_blizzard.time.sleep")
    def test_runtime_transient_500_retries_with_same_budget(self, sleep):
        client=Client()
        original=client.get
        def flaky(path, **kwargs):
            if path.endswith("/345") and not any(p==path for p,_,_ in client.calls):
                client.calls.append((path,kwargs["namespace"],kwargs["locale"]))
                raise TransportError("Upstream HTTP 500", retry_after=5)
            return original(path,**kwargs)
        client.get=flaky
        result=capture(client,approved=True,allow_partial=True)
        self.assertEqual(result["request_count"],7)
        self.assertEqual(len(result["records"]),2)
        sleep.assert_any_call(5)
        for error,attempts in [(TransportError("Upstream HTTP 500"),3),
                               (TransportError("Upstream HTTP 503",retry_after=60),1),
                               (TransportError("Upstream HTTP 429",retry_after=60),1)]:
            client=Client()
            client.docs["/data/wow/recipe/345"]=error
            with self.assertRaises(TransportError):
                capture(client,approved=True,allow_partial=True)
            self.assertEqual(sum(p.endswith("/345") for p,_,_ in client.calls),attempts)

    @patch("auctionhouse.recipe_blizzard.time.sleep")
    def test_incomplete_nonmalformed_recipe_repairs_only_missing_fields(self, _):
        client=Client()
        original=client.get
        def second_locale(path, **kwargs):
            doc,headers=original(path,**kwargs)
            if path.endswith("/345"):
                doc.pop("crafted_quantity")
                if kwargs["locale"]=="en_GB":
                    doc["crafted_quantity"]={"value":2}
                    doc["cooldown"]={"seconds":3600}
            return doc,headers
        client.get=second_locale
        report=capture(client,approved=True,locale="de_DE",allow_partial=True,fallback_budget=2)
        row=report["records"][0]
        self.assertEqual(row["crafted_quantity"],{"minimum":2,"maximum":2})
        self.assertEqual(row["reagents"],[{"item_id":8,"quantity":3}])
        self.assertNotIn("missing_fields",row)
        self.assertTrue(row["cooldown_limited"])
