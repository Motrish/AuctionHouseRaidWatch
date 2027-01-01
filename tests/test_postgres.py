"""Integration suite. Uses an explicitly designated disposable PostgreSQL database."""
import os
import unittest
from dataclasses import replace
from datetime import timedelta
from uuid import uuid4
from unittest.mock import patch
from auctionhouse.config import load
from auctionhouse.catalog import load_catalog, load_archived_catalog
from auctionhouse.statistics import Offer
from auctionhouse.db import initialize,connect,save_snapshot,overview,history,latest,enqueue,spend,now,localized_catalog
from auctionhouse.app import create_app
from auctionhouse.events import checkpoint_plan,process_checks,process_news
from auctionhouse.worker import collect_news,refresh_item_names,refresh_item_visuals
from auctionhouse.http import TransportError
from psycopg.types.json import Jsonb

@unittest.skipUnless(os.getenv("RAIDWATCH_TEST_DATABASE_URL"),"Separate PostgreSQL test DB not configured")
class Integration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s=replace(load(),database_url=os.environ["RAIDWATCH_TEST_DATABASE_URL"],region="test-"+uuid4().hex)
        cls.catalog=load_catalog()
        initialize(cls.s)
        initialize(cls.s)
    def test_end_to_end(self):
        s=self.s
        item=13444
        app=create_app(s)
        client=app.test_client()
        self.assertEqual(client.get("/healthz").status_code,200)
        for route in ["/","/items","/items/13444","/news","/system","/api/v1/items","/api/v1/items/13444/history?days=7"]:
            response=client.get(route)
            self.assertEqual(response.status_code,200,route)
        self.assertNotIn(b"BLIZZARD_CLIENT_SECRET",client.get("/").data)
        self.assertEqual(client.post("/api/v1/items/13444/analysis",json={}).status_code,403)
        t=now()
        baseline=t-timedelta(hours=10)
        for n in range(6):
            offer=[Offer(item,100+n,100,100000,"commodity")]
            self.assertIsNotNone(save_snapshot(s,offer,self.catalog,baseline+timedelta(minutes=30*n),baseline+timedelta(minutes=30*n)))
        active=[Offer(item,222,2,1000,"commodity"),Offer(item,223,100,100000,"commodity")]
        sid=save_snapshot(s,active,self.catalog,t-timedelta(minutes=40),t-timedelta(minutes=40))
        self.assertIsNotNone(sid)
        self.assertIsNone(save_snapshot(s,active,self.catalog,t-timedelta(minutes=20),t-timedelta(minutes=20)))
        self.assertIsNone(save_snapshot(s,[Offer(item,66,100,10,"commodity")],self.catalog,baseline,t))
        with connect(s) as c:
            shot,rows=overview(c,s,self.catalog)
            r=next(r for r in rows if r["item_id"]==item)
            self.assertEqual(r["market"],100000)
            self.assertEqual(r["minimum"],1000)
            self.assertEqual(r["signal"],"normal")
            self.assertGreaterEqual(len(history(c,s,item,7)),6)
            self.assertEqual(shot["id"],sid)
            key="test:"+uuid4().hex
            ann=t-timedelta(hours=4)
            effective=t-timedelta(hours=2)
            c.execute("INSERT INTO news(source_key,revision,topic,title,url,published_at,observed_at,body) VALUES(%s,'r','t','Test','https://worldofwarcraft.blizzard.com/',%s,now(),'Test')",(key,ann))
            event=c.execute("""INSERT INTO events(market,source_key,revision,topic,event_type,announced_at,effective_at,effective_confirmed,prediction,provider,model)
                VALUES(%s,%s,'r','t','raid',%s,%s,true,%s,'test','test') RETURNING id""",(s.market,key,ann,effective,Jsonb({"summary":"Test","similar_events":0,"items":[{"item_id":item,"direction":"flat","percent":0,"reason":"Test"}]}))).fetchone()
            for stage,at in checkpoint_plan(ann,effective,True).items():
                c.execute("INSERT INTO event_checks(event_id,stage,due_at) VALUES(%s,%s,%s)",(event["id"],stage,at))
        process_checks(s)
        with connect(s) as c:
            checks=c.execute("SELECT * FROM event_checks WHERE event_id=%s",(event["id"],)).fetchall()
            self.assertGreater(sum(c["completed_at"] is not None for c in checks),0)
            self.assertIsNone(next(c for c in checks if c["stage"]=="effective_7d")["completed_at"])
        for route in ["/","/items","/items/13444","/news",f"/events/{event['id']}"]:
            self.assertEqual(client.get(route).status_code,200,route)
        response=client.get("/api/v1/items/13444/history?days=7")
        self.assertGreater(len(response.json["points"]),0)
        self.assertEqual(client.get("/items/999999999").status_code,404)
        self.assertEqual(client.get("/api/v1/items/13444/history?days=999").status_code,400)
        self.assertIn("default-src 'self'",client.get("/").headers["Content-Security-Policy"])
        ai_settings=replace(s,provider="openai",model="test",ai_key="not-real",operator_token="test-operator-token-"*3)
        ai_client=create_app(ai_settings).test_client()
        for _ in range(2):
            self.assertEqual(ai_client.post("/api/v1/items/13444/analysis",json={},headers={"Origin":s.public_origin,"Authorization":"Bearer "+ai_settings.operator_token}).status_code,202)
        with connect(s) as c:
            self.assertEqual(c.execute("SELECT count(*) AS n FROM item_jobs WHERE market=%s",(s.market,)).fetchone()["n"],1)


    def test_recipe_quotes_on_upgrade_and_ui(self):
        s=replace(self.s,region="recipes-"+uuid4().hex)
        moment=now()
        offers=[Offer(13444,1,10,50000,"commodity"),Offer(13463,2,3,1000,"commodity"),
                Offer(13467,3,2,2000,"commodity"),Offer(8925,4,1,500,"commodity")]
        # Upgrade from a snapshot with the same offers but no new recipe quotes.
        old={i:{k:v for k,v in entry.items() if k!="recipes"} for i,entry in self.catalog.items()}
        old_id=save_snapshot(s,offers,old,moment,moment)
        archived=load_archived_catalog()
        new_id=save_snapshot(s,offers,archived,moment,moment+timedelta(seconds=1))
        self.assertNotEqual(old_id,new_id)
        self.assertIsNone(save_snapshot(s,offers,archived,moment,moment+timedelta(seconds=2)))
        # Historical quote remains reproducible; the live app must not present it.
        with connect(s) as c:
            shot, rows=overview(c,s,archived)
            self.assertEqual(shot["id"],new_id)
            self.assertEqual(next(r for r in rows if r["item_id"]==13444)["craft_cost"],7500)
        with patch("auctionhouse.app.load_catalog", return_value=archived):
            history_client=create_app(s).test_client()
        historical=next(r for r in history_client.get("/api/v1/items").json["items"] if r["item_id"]==13444)
        self.assertEqual(historical["craft_cost"],7500)
        self.assertEqual(historical["craft_saving"],42500)
        client=create_app(s).test_client()
        row=next(r for r in client.get("/api/v1/items").json["items"] if r["item_id"]==13444)
        self.assertIsNone(row["craft_cost"])
        self.assertIsNone(row["craft_saving"])
        self.assertFalse(row.get("recipes"))
        for route in ["/","/items?item=13444","/items/13444"]:
            response=client.get(route)
            self.assertEqual(response.status_code,200)
            self.assertNotIn(b"0g 75s 00c",response.data)
            self.assertIn(b"0g 75s 00c",history_client.get(route).data)
        self.assertNotIn(b"4g 25s 00c",client.get("/items?item=13444").data)
        self.assertIn(b"4g 25s 00c",history_client.get("/items?item=13444").data)

    def test_repeated_bluepost_does_not_create_new_event(self):
        s=replace(self.s,region="news-"+uuid4().hex,provider="openai",model="test",ai_key="fake")
        key="test:"+uuid4().hex
        line="Major Mana Potion now restores additional mana during raids and this official change is documented "+key
        t=now()
        with connect(s) as c:
            # Mark unrelated pre-existing fixtures as reviewed for this isolated market.
            c.execute("INSERT INTO news_reviews(market,source_key,revision,payload) SELECT %s,source_key,revision,%s FROM news",(s.market,Jsonb({"relevant":False})))
            for suffix,body,offset in [("hotfix",line,-2),("forum",line,-1)]:
                c.execute("INSERT INTO news(source_key,revision,topic,title,url,published_at,observed_at,body) VALUES(%s,'r',%s,%s,%s,%s,%s,%s)",
                          (key+suffix,key+suffix,suffix,"https://worldofwarcraft.blizzard.com/"+suffix,t+timedelta(minutes=offset),t+timedelta(minutes=offset),body))
        classification={"relevant":True,"event_type":"consumable","items":[13444],"evidence":line}
        prediction={"summary":"Test","items":[{"item_id":13444,"direction":"unknown","percent":None,"reason":"Test"}]}
        with patch("auctionhouse.events.ask",side_effect=[classification,prediction]) as ai:
            process_news(s,self.catalog)
            process_news(s,self.catalog)
            self.assertEqual(ai.call_count,2)
        with connect(s) as c:
            self.assertEqual(c.execute("SELECT count(*) AS n FROM events WHERE market=%s",(s.market,)).fetchone()["n"],1)
            review=c.execute("SELECT payload FROM news_reviews WHERE market=%s AND source_key=%s",(s.market,key+"forum")).fetchone()
            self.assertTrue(review["payload"]["duplicate"])
        self.assertIn(b"Identischer erfasster Text",create_app(s).test_client().get("/news").data)

    def test_hotfix_ingestion_and_deduplication(self):
        s=replace(self.s,news_enabled=True)
        unique=uuid4().hex
        html=f"<p>Here you will find a list of hotfixes.</p><h2>Hotfixes</h2><p>Test raid update {unique}</p>".encode()
        with patch("auctionhouse.worker.forum_posts",return_value=[]), patch("auctionhouse.news.request",return_value=(html,{})):
            with self.assertRaisesRegex(TransportError,"Stored 1 new revisions.*no verified staff posts"):
                collect_news(s)
            with self.assertRaisesRegex(TransportError,"Stored 0 new revisions.*no verified staff posts"):
                collect_news(s)
        with connect(s) as c:
            stored=c.execute("SELECT source_key,body FROM news WHERE body LIKE %s",("%"+unique+"%",)).fetchall()
            self.assertEqual(len(stored),1)
            self.assertEqual(stored[0]["source_key"],"blizzard:24315281")

    def test_partial_news_failure_does_not_discard_success(self):
        s=replace(self.s,news_enabled=True)
        unique=uuid4().hex
        html=f"<p>Here you will find a list of hotfixes.</p><p>{unique}</p>".encode()
        with patch("auctionhouse.worker.forum_posts",side_effect=TransportError("Upstream HTTP 503")), patch("auctionhouse.news.request",return_value=(html,{})):
            with self.assertRaisesRegex(TransportError,"Stored 1 new revisions"):
                collect_news(s)
        with connect(s) as c:
            self.assertEqual(c.execute("SELECT count(*) AS n FROM news WHERE body LIKE %s",("%"+unique+"%",)).fetchone()["n"],1)

    def test_localized_item_cache_and_search(self):
        s=replace(self.s,region="translation-"+uuid4().hex,item_locale="de_DE",blizzard_id="fake",blizzard_secret="fake")
        subset={13444:self.catalog[13444],13443:self.catalog[13443]}
        from unittest.mock import Mock
        upstream=Mock()
        upstream.item_name.side_effect=lambda item,locale: "Verifizierter Testtrank" if item==13444 else None
        detail=refresh_item_names(s,upstream,subset)
        self.assertIn("1 aktualisiert, 1 ohne API",detail)
        with connect(s) as c:
            loc=localized_catalog(c,s,subset)
            self.assertEqual(loc[13444]["name"],"Verifizierter Testtrank")
            self.assertEqual(loc[13444]["name_source"],"Blizzard-API")
            self.assertEqual(loc[13443]["name"],"Überragender Manatrank")
            self.assertEqual(loc[13444]["name_en"],"Major Mana Potion")
        app=create_app(s)
        client=app.test_client()
        self.assertIn(b"Verifizierter Testtrank",client.get("/items?q=Major+Mana+Potion").data)
        self.assertIn(b"Verifizierter Testtrank",client.get("/items?q=Verifizierter+Testtrank").data)
        self.assertIn("Tränke".encode(),client.get("/items?category=Potions").data)
        self.assertIn("Blizzard-API".encode(),client.get("/items/13444").data)
        with connect(s) as c:
            en=localized_catalog(c,replace(s,item_locale="en_GB"),subset)
            self.assertEqual(en[13444]["name"],"Major Mana Potion")
        status=client.get("/system")
        self.assertEqual(status.status_code,200)
        self.assertNotIn(b"fake",status.data)

    def test_visual_cache_additive_refresh_and_fallback(self):
        from unittest.mock import Mock
        from auctionhouse.item_visuals import forever_icon_url
        s=replace(self.s,region="visual-"+uuid4().hex,item_locale="de_DE",blizzard_id="fake",blizzard_secret="fake")
        subset={13444:self.catalog[13444],13443:self.catalog[13443]}
        icon="https://render.worldofwarcraft.com/eu/icons/56/inv_potion_76.jpg"
        upstream=Mock()
        upstream.item_visual.side_effect=lambda i,l:(icon,{"quality":"Gewöhnlich","lines":["Testbeschreibung"]}) if i==13444 else (None,None)
        self.assertIn("1 aktualisiert, 1 ohne Icon",refresh_item_visuals(s,upstream,subset))
        with connect(s) as c:
            loc=localized_catalog(c,s,subset)
            self.assertEqual(loc[13444]["icon_url"],forever_icon_url(13444))
            self.assertEqual(loc[13444]["icon_fallback_url"],icon)
            self.assertEqual(loc[13444]["tooltip"]["lines"],["Testbeschreibung"])
            self.assertEqual(loc[13443]["icon_url"],forever_icon_url(13443))
            self.assertIsNone(loc[13443]["icon_fallback_url"])
            self.assertEqual(localized_catalog(c,replace(s,item_locale="en_GB"),subset)[13444]["icon_url"],forever_icon_url(13444))
            c.execute("UPDATE item_visual_metadata SET last_attempt=now()-interval '10 days' WHERE region=%s",(s.region,))
        upstream.item_visual.side_effect=None;upstream.item_visual.return_value=(None,None)
        refresh_item_visuals(s,upstream,subset)
        initialize(s)
        with connect(s) as c:
            self.assertEqual(localized_catalog(c,s,subset)[13444]["icon_url"],forever_icon_url(13444))
            self.assertEqual(localized_catalog(c,s,subset)[13444]["icon_fallback_url"],icon)
        client=create_app(s).test_client()
        page=client.get("/items?category=Potions&item=13444")
        self.assertNotIn(icon.encode(),page.data)
        self.assertIn(b'/assets/items/13444',page.data)
        from auctionhouse.local_assets import PLACEHOLDER
        from hashlib import sha256
        with connect(s) as c:
            c.execute("INSERT INTO market_items(item_id) VALUES(13444) ON CONFLICT DO NOTHING")
            c.execute("""INSERT INTO local_item_assets(item_id,source_url,body,mime,digest)
                VALUES(13444,%s,%s,'image/png',%s) ON CONFLICT(item_id) DO UPDATE SET
                body=excluded.body,mime=excluded.mime,digest=excluded.digest""",(icon,PLACEHOLDER,sha256(PLACEHOLDER).hexdigest()))
        with patch("auctionhouse.local_assets.request",side_effect=AssertionError("HTTP route must never fetch")):
            cached=client.get("/assets/items/13444")
            self.assertEqual(cached.data,PLACEHOLDER)
            self.assertEqual(cached.headers["Cache-Control"],"public, max-age=86400")
            self.assertEqual(client.get("/assets/items/13444",headers={"If-None-Match":cached.headers["ETag"]}).status_code,304)
        self.assertIn(b"Testbeschreibung",client.get("/items/13444").data)

    def test_system_ai_configuration_error_is_explicit(self):
        s=replace(self.s,provider="nvidia",model="test-model",ai_key="")
        r=create_app(s).test_client().get("/system")
        self.assertEqual(r.status_code,200)
        self.assertIn(b"NVIDIA_API_KEY fehlt oder ist leer",r.data)
