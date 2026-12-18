import json
import unittest
from dataclasses import replace
from unittest.mock import patch
from auctionhouse.config import load
from auctionhouse.catalog import load_catalog,present_catalog
from auctionhouse.blizzard import Blizzard
from auctionhouse.http import TransportError
from auctionhouse.ai import ask
from auctionhouse.presentation import display_task

class LocalizationTests(unittest.TestCase):
    def test_all_catalog_items_have_german_display_names(self):
        c=load_catalog()
        self.assertTrue(all(v.get("name_de") for v in c.values()))
        de=present_catalog(c,"de_DE")
        self.assertEqual(de[13444]["name"],"Erheblicher Manatrank")
        self.assertEqual(de[13444]["category_label"],"Tränke")
        self.assertEqual(de[13444]["name_en"],"Major Mana Potion")
        self.assertIn("nicht API-verifiziert",de[13444]["name_source"])
        en=present_catalog(c,"en_GB")
        self.assertEqual(en[13444]["name"],"Major Mana Potion")
        verified=present_catalog(c,"de_DE",{13444:"API-Name"})
        self.assertEqual(verified[13444]["name"],"API-Name")
        self.assertEqual(verified[13444]["name_source"],"Blizzard-API")
    def test_item_metadata_uses_static_locale_and_validates_id(self):
        b=Blizzard(load())
        with patch.object(b,"get",return_value=({"id":13444,"name":"Erheblicher Manatrank"},{})) as get:
            self.assertEqual(b.item_name(13444,"de_DE"),"Erheblicher Manatrank")
            get.assert_called_once_with("/data/wow/item/13444",namespace="static",locale="de_DE")
        with patch.object(b,"get",side_effect=TransportError("Upstream HTTP 404")):
            self.assertIsNone(b.item_name(13444,"de_DE"))
        with patch.object(b,"get",return_value=({"id":13443,"name":"Wrong"},{})):
            with self.assertRaises(TransportError): b.item_name(13444,"de_DE")
    def test_ai_missing_key_reported_without_exposing_credentials(self):
        s=replace(load(),provider="nvidia",model="test-model",ai_key="")
        self.assertFalse(s.ai_enabled)
        self.assertIn("NVIDIA_API_KEY",s.ai_issue)
        s=replace(s,ai_key="not-real-key")
        self.assertTrue(s.ai_enabled)
        self.assertIsNone(s.ai_issue)
        self.assertNotIn("not-real-key",repr(s))
    def test_provider_contract_mocked_not_live(self):
        for provider in ("nvidia","google","openai"):
            s=replace(load(),provider=provider,model="test-model",ai_key="mock-key")
            with patch("auctionhouse.ai.spend",return_value=True),patch("auctionhouse.ai.json_request",return_value=({"choices":[{"message":{"content":'{"ok":true}'}}]},{})) as transport:
                self.assertEqual(ask(s,"Test",{}),{"ok":True})
                p=transport.call_args.kwargs
                self.assertEqual(json.loads(p["data"])["model"],"test-model")
                self.assertEqual(p["headers"]["Authorization"],"Bearer mock-key")
        disabled=replace(s,ai_key="")
        with patch("auctionhouse.ai.json_request") as transport:
            with self.assertRaises(TransportError): ask(disabled,"Test",{})
            transport.assert_not_called()
    def test_disabled_task_not_green(self):
        row={"name":"market_ai","status":"ok","detail":"AI disabled"}
        result=display_task(row,False)
        self.assertEqual(result["display_status"],"Deaktiviert")
        self.assertEqual(result["display_class"],"insufficient")
