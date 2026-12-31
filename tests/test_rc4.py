import unittest
from unittest.mock import patch
from auctionhouse.local_assets import download,image_type,PLACEHOLDER
from auctionhouse.http import TransportError,allowed_upstream
from auctionhouse.craft_opportunities import quote
from auctionhouse.recipe_blizzard import capture
from test_recipe_blizzard import Client

class RC4Tests(unittest.TestCase):
    def test_icon_fetch_validates_exact_source_and_bytes(self):
        self.assertEqual(image_type(PLACEHOLDER,{"Content-Type":"image/png"}),"image/png")
        with self.assertRaises(TransportError):
            image_type(b"<script>alert(1)</script>",{"Content-Type":"image/png"})
        self.assertFalse(allowed_upstream("https://wow.zamimg.com/js/tooltips.js"))
        self.assertFalse(allowed_upstream("https://render.worldofwarcraft.com/file.svg"))
        with patch("auctionhouse.local_assets.request",return_value=(PLACEHOLDER,{"Content-Type":"image/png"})) as fetch:
            body,mime,digest=download(1,"https://render.worldofwarcraft.com/eu/icons/56/icon.png")
            self.assertEqual(body,PLACEHOLDER)
            self.assertEqual(mime,"image/png")
            self.assertEqual(len(digest),64)
            self.assertEqual(fetch.call_count,1)
            with self.assertRaises(TransportError):
                download(1,"https://evil.invalid/icon.png")
    def test_media_only_item_and_invalid_identity(self):
        from auctionhouse.market_runtime import fetch_item_metadata
        from unittest.mock import Mock
        client=Mock()
        icon="https://render.worldofwarcraft.com/eu/icons/56/icon.png"
        for media,expected,status in [
            ({"id":123,"assets":[{"key":"icon","value":icon}]},icon,"media_ok"),
            ({"id":124,"assets":[{"key":"icon","value":icon}]},None,"media_identity"),
            ({"id":123,"assets":[{"key":"icon","value":"https://evil.invalid/icon.png"}]},None,"media_url_rejected"),
        ]:
            client.get.reset_mock()
            client.get.side_effect=[TransportError("Upstream HTTP 404"),TransportError("Upstream HTTP 404"),(media,{})]
            docs,preferred,found,result=fetch_item_metadata(client,123,"de_DE")
            self.assertEqual((docs,preferred,found,result),({}, {}, expected,status))
            self.assertEqual(client.get.call_count,3)
            client.get.assert_called_with("/data/wow/media/item/123",namespace="static",locale="de_DE")
        client.get.side_effect=[TransportError("Upstream HTTP 404"),TransportError("Upstream HTTP 429",retry_after=60)]
        with self.assertRaises(TransportError):
            fetch_item_metadata(client,123,"de_DE")

    def test_local_asset_falls_back_to_verified_same_item(self):
        from auctionhouse.local_assets import download_item_asset,forever_icon_url
        ident=13444
        primary="https://render.worldofwarcraft.com/eu/icons/56/icon.png"
        fallback=forever_icon_url(ident)
        self.assertTrue(fallback)
        with patch("auctionhouse.local_assets.download",side_effect=[TransportError("Upstream connection failed"),(PLACEHOLDER,"image/png","digest")]) as get:
            self.assertEqual(download_item_asset(ident,primary),(fallback,PLACEHOLDER,"image/png","digest"))
            self.assertEqual([x.args for x in get.call_args_list],[(ident,primary),(ident,fallback)])
        with patch("auctionhouse.local_assets.download",side_effect=TransportError("Upstream HTTP 404")):
            self.assertIsNone(download_item_asset(ident,primary))

    @patch("auctionhouse.recipe_blizzard.time.sleep")
    def test_parallel_recipe_result_and_missing_fields(self,_):
        result=capture(Client(),approved=True,allow_partial=True,workers=3,interval=0.15)
        self.assertEqual(result["request_count"],6)
        self.assertEqual(result["records"][0]["blizzard_recipe_id"],345)
        self.assertIn("outputs",result["records"][1]["missing_fields"])
    @patch("auctionhouse.recipe_blizzard.time.sleep")
    def test_bounded_second_locale_repairs_exact_recipe_name(self,_):
        client=Client()
        client.docs["/data/wow/recipe/999999"]["name"]="Other"
        initial=client.get
        def get(path,*,namespace,locale):
            doc,headers=initial(path,namespace=namespace,locale=locale)
            if path.endswith("/recipe/345"):
                doc["name"]=None if locale=="de_DE" else "Verified English"
            return doc,headers
        client.get=get
        report=capture(client,approved=True,locale="de_DE",allow_partial=True,workers=2,
                       fallback_budget=1,interval=0.15)
        self.assertEqual(report["request_count"],7)
        self.assertEqual(report["records"][0]["name"],"Verified English")
        self.assertEqual(report["records"][0]["name_locale"],"en_GB")
    def test_profit_net_yield_fee_and_unknown(self):
        r={"outputs":{"crafted_item":1},"crafted_quantity":{"minimum":2,"maximum":4},
           "reagents":[{"item_id":2,"quantity":3}]}
        result=quote(r,{1:(100,15)},{(2,3):125},500,current=True)
        self.assertEqual((result["cost"],result["unit_cost"],result["net"],result["profit"]),(125,63,190,65))
        self.assertEqual(result["roi"],52)
        self.assertIsNone(quote(r,{1:(100,15)},{(2,3):125},500,current=False)["profit"])
        self.assertIsNone(quote(r,{1:(100,15)},{},500,current=True)["profit"])
        self.assertEqual(quote({**r,"crafted_quantity":None},{1:(100,15)},{(2,3):125},500,current=True)["status"],"unknown")


class ImportRetryTests(unittest.TestCase):
    @patch("auctionhouse.blizzard.time.sleep")
    def test_only_static_connection_errors_retry(self,sleep):
        from auctionhouse.blizzard import Blizzard
        from auctionhouse.config import load
        from unittest.mock import Mock
        client=Blizzard(load())
        client._get_once=Mock(side_effect=[TransportError("Upstream connection failed"),({"id":1},{})])
        self.assertEqual(client.get("/data/wow/item/1",namespace="static")[0],{"id":1})
        self.assertEqual(client._get_once.call_count,2)
        sleep.assert_called_once_with(1)
        for error in (TransportError("Upstream HTTP 429",retry_after=60),TransportError("Upstream HTTP 401")):
            client._get_once=Mock(side_effect=error)
            with self.assertRaises(TransportError):
                client.get("/data/wow/item/1",namespace="static")
            self.assertEqual(client._get_once.call_count,1)
        client._get_once=Mock(side_effect=TransportError("Upstream connection failed"))
        with self.assertRaises(TransportError): client.get("/data/wow/example")
        self.assertEqual(client._get_once.call_count,1)
