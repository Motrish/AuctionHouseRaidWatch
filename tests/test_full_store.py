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

    def test_direct_purchase_quotes_choose_smaller_auction_stack(self):
        from auctionhouse.full_capture import make_capture
        from test_full_capture import actual,commodity,headers
        from auctionhouse.db import connect
        from auctionhouse.market_read import snapshot
        from auctionhouse.craft_opportunities import direct_purchase_costs
        regular=actual()
        regular["auctions"].append({"id":3,"item":{"id":20725},"quantity":1,"buyout":50})
        save_full_market(self.s,make_capture(regular,headers(),AT+timedelta(minutes=1),
            commodity(),headers(),AT+timedelta(minutes=1)))
        with connect(self.s) as c:
            costs,vendor=direct_purchase_costs(c,snapshot(c,self.s),[(20725,1),(20725,2),(20725,3),(20725,5)],None)
        self.assertEqual(costs,{(20725,1):50,(20725,2):101,(20725,3):101})
        self.assertEqual(vendor,set())

    def test_direct_recipe_schedule_publication_and_restart_recovery(self):
        from unittest.mock import Mock
        from auctionhouse.app import create_app
        from auctionhouse.db import connect,now
        from auctionhouse.http import TransportError
        from auctionhouse.recipe_sync import sync_once,state,digest
        s=replace(self.s,blizzard_id="fixture",blizzard_secret="fixture")
        def fixture(quantity,extra=False):
            records=[{"blizzard_recipe_id":98765,"spell_id":None,"name":"Fixture recipe",
                "memberships":[{"profession_id":1,"skill_tier_id":2,"category":"Fixture"}],
                "outputs":{"crafted_item":20725},"crafted_quantity":{"minimum":1,"maximum":1},
                "reagents":[{"item_id":999999,"quantity":quantity}]}]
            if extra:
                records.append({**records[0],"blizzard_recipe_id":98766})
            inventory=[{"profession_id":1,"name":"Fixture","inventory_status":"enumerated",
                        "tiers":[{"skill_tier_id":2,"categories":[{"name":"Fixture","recipe_ids":[r["blizzard_recipe_id"] for r in records]}]}]}]
            return {"source":"blizzard_api","namespace":"static-forever-eu","inventory_enumerated":True,
                "locale":"en_GB","records":records,"inventory":inventory,
                "finished_at":now().isoformat(),"request_count":4,"content_sha256":digest(records)}
        one=fixture(2)
        fetch=Mock(return_value=one)
        self.assertEqual(sync_once(s,None,fetch=fetch),"ok")
        with connect(s) as c:
            first=state(c)["run_id"]
            self.assertEqual(c.execute("SELECT count(*) n FROM blizzard_recipe_runs").fetchone()["n"],1)
            c.execute("SELECT pg_advisory_lock(31874013)")
            self.assertEqual(sync_once(s,None,fetch=fetch),"busy")
            c.execute("SELECT pg_advisory_unlock(31874013)")
        self.assertEqual(sync_once(s,None,fetch=fetch),"not_due")
        self.assertEqual(fetch.call_count,1)
        # Repeated input after a confirmed abandoned run reuses the catalog.
        with connect(s) as c:
            c.execute("""UPDATE blizzard_recipe_state SET status='running',last_started=now()-interval '10 minutes',
                next_attempt=now()+interval '50 minutes'""")
        self.assertEqual(sync_once(s,None,fetch=fetch),"ok")
        with connect(s) as c:
            self.assertEqual(state(c)["run_id"],first)
            self.assertEqual(c.execute("SELECT count(*) n FROM blizzard_recipe_runs").fetchone()["n"],1)
            c.execute("UPDATE blizzard_recipe_state SET next_attempt=now()-interval '1 minute'")
        fetch.return_value=fixture(3,True)
        self.assertEqual(sync_once(s,None,fetch=fetch),"ok")
        data=create_app(s).test_client().get("/system/recipe-coverage").json
        self.assertEqual((data["indexed_ids"],data["published_ids"]),(2,2))
        self.assertEqual(data["last_publication"]["added_ids"],[98766])
        self.assertEqual(data["last_publication"]["changed_ids"],[98765])
        self.assertFalse(data["game_completeness_verified"])
        self.assertIsNone(data["build"])
        second=data["run_id"]
        with connect(s) as c:
            c.execute("UPDATE blizzard_recipe_state SET next_attempt=now()-interval '1 minute'")
        fetch.side_effect=TransportError("Upstream HTTP 429",retry_after=7200)
        self.assertEqual(sync_once(s,None,fetch=fetch),"error")
        self.assertEqual(sync_once(s,None,fetch=fetch),"not_due")
        with connect(s) as c:
            self.assertEqual(state(c)["run_id"],second)
            self.assertGreater(state(c)["next_attempt"],now()+timedelta(hours=1))
            self.assertEqual(c.execute("SELECT count(*) n FROM blizzard_recipe_publications").fetchone()["n"],3)

    def test_full_market_ai_uses_new_ids_and_one_report_per_observation(self):
        from unittest.mock import patch
        from auctionhouse.full_capture import make_capture
        from test_full_capture import actual,commodity,headers
        from auctionhouse.db import connect
        from auctionhouse.full_market_ai import generate,latest_report
        # Repeated captures within an hour must not inflate samples.
        for offset,minute,price in ((-4,0,100),(-3,0,110),(-2,0,120),(-1,0,130),(-1,10,140),(0,0,70)):
            at=AT+timedelta(days=offset,minutes=minute)
            goods=commodity(price)
            goods["auctions"][0]["quantity"]=15
            save_full_market(self.s,make_capture(actual(),headers(at),at+timedelta(minutes=1),
                goods,headers(at),at+timedelta(minutes=1)))
        s=replace(self.s,provider="nvidia",model="fixture-only",ai_key="fixture")
        with (patch("auctionhouse.market_read.now",return_value=AT+timedelta(minutes=2)),
              patch("auctionhouse.full_market_ai.market_report",return_value={"summary":"Fixture","items":[{"item_id":999999,"advice":"buy","reason":"Fixture reason"}]}) as model):
            self.assertIn("Stored",generate(s))
            self.assertIn("already interpreted",generate(s))
            self.assertEqual(model.call_count,1)
            rows=model.call_args.args[1]
            self.assertEqual([r["item_id"] for r in rows],[999999])
            self.assertEqual(rows[0]["signal"],"buy")
            self.assertEqual(rows[0]["samples"],4)
            self.assertEqual(rows[0]["reference"],110)
        with connect(s) as c:
            report=latest_report(c,s)
            self.assertEqual((report["selected_count"],report["eligible_count"]),(1,1))
            self.assertEqual(report["payload"]["reference_sampling"],"hourly-latest-utc")
            self.assertEqual(report["payload"]["selection_policy"],"active-market-v1")
            self.assertEqual((report["payload"]["common_count"],report["payload"]["focus_pool"]),(1,1))
            self.assertEqual(c.execute("SELECT count(*) n FROM analyses").fetchone()["n"],0)
        self.assertIn("KI deaktiviert",generate(replace(s,ai_key="")))
        from auctionhouse.app import create_app
        client=create_app(s).test_client()
        self.assertIn("1 von 1 geeigneten Items ausgewertet",client.get("/").get_data(as_text=True))
        self.assertIn("Fixture reason",client.get("/").get_data(as_text=True))
        self.assertIn("Fokus: 1 häufig angebotene Items",client.get("/").get_data(as_text=True))
        system=client.get("/system").get_data(as_text=True)
        self.assertIn("Letzter Vollmarktbericht",system)
        self.assertIn("Angebotsaktivität: 1 häufige Handelswaren",system)

    def test_ai_focus_on_repeated_offer_activity_not_thin_price_outliers(self):
        from auctionhouse.full_capture import make_capture
        from test_full_capture import actual,headers
        from auctionhouse.db import connect
        from auctionhouse.market_read import snapshot
        from auctionhouse.full_market_ai import candidates
        # 205 eligible IDs: the biggest price spike is deliberately thin.
        # Another actively offered item has a significant price deviation.
        common_ids=list(range(100000,100030))
        middle_ids=list(range(200000,200174))
        rare_id=300000
        recent_only=300001
        for offset in (-4,-3,-2,-1,0):
            at=AT+timedelta(days=offset)
            auctions=[]
            for ident in common_ids+middle_ids+[rare_id]+([recent_only] if offset==0 else []):
                common=ident in common_ids
                qty=1000+ident-100000 if common else (30+ident-200000 if ident in middle_ids else 10)
                price=100+offset
                if offset==0:
                    if ident==common_ids[0]:
                        price=35
                    if ident==rare_id:
                        price=100000
                        qty=100000  # even a transient stock spike is not historical activity
                    if ident==recent_only:
                        qty=100000
                for _ in range(3 if common else 1):
                    auctions.append({"id":len(auctions)+2,"item":{"id":ident},"quantity":qty,"unit_price":price})
            result=save_full_market(self.s,make_capture(actual(),headers(at),at+timedelta(minutes=1),
                {"id":111,"auctions":auctions},headers(at),at+timedelta(minutes=1)))
            self.assertEqual(result.status,"stored")
        with connect(self.s) as c:
            rows,eligible=candidates(c,self.s,snapshot(c,self.s))
        self.assertEqual((len(rows),eligible),(30,205))
        self.assertEqual([r["activity_rank"] for r in rows[:20]],list(range(1,21)))
        self.assertTrue(all(r["item_id"] in common_ids and r["selection"]=="common" for r in rows[:20]))
        self.assertEqual((rows[20]["item_id"],rows[20]["selection"],rows[20]["signal"]),
                         (common_ids[0],"opportunity","buy"))
        self.assertTrue(all(r["selection"]=="common" for r in rows[21:]))
        self.assertTrue(all(r["activity_rank"]<=200 for r in rows))
        self.assertNotIn(rare_id,{r["item_id"] for r in rows})
        self.assertNotIn(recent_only,{r["item_id"] for r in rows})
        self.assertEqual(rows[0]["typical_listings"],3)
        self.assertEqual(rows[0]["samples"],4)
        self.assertEqual(rows[0]["observed_hours"],4)

    def test_watchlist_bounded_historical_comparisons(self):
        from auctionhouse.app import create_app
        for offset,price in ((-8,90),(-6,120),(-3,150),(-1,180),(0,210)):
            at=AT+timedelta(days=offset)
            save_full_market(self.s,capture(at,at,at+timedelta(minutes=1),regular=price))
        data=create_app(self.s).test_client().get("/api/v2/watchlist?ids=20725").json["items"][0]
        self.assertEqual(data["market"],70)
        self.assertEqual(data["previous24"],60)
        self.assertEqual(data["previous7"],30)
        self.assertEqual(data["trend24"],16.67)
        self.assertEqual(data["trend7"],133.33)
        self.assertEqual(data["samples"],3)
        self.assertEqual(data["signal"],"insufficient")

    def test_live_read_portal_and_direct_recipe_revision(self):
        from auctionhouse.app import create_app
        from auctionhouse.db import connect,now
        from auctionhouse.recipe_sync import publish,digest
        from auctionhouse.recipe_discovery import plan_discovery
        save_full_market(self.s,capture())
        definition={"blizzard_recipe_id":98765,"spell_id":None,"name":"Fixture recipe",
                    "memberships":[{"profession_id":1,"skill_tier_id":2,"category":"Fixture"}],
                    "outputs":{"crafted_item":20725},"crafted_quantity":{"minimum":1,"maximum":1},
                    "reagents":[{"item_id":999999,"quantity":2}]}
        report={"source":"blizzard_api","namespace":"static-forever-eu","inventory_enumerated":True,
                "locale":"en_GB","records":[definition],"inventory":[{"profession_id":1,"name":"Fixture","tiers":[]}],
                "finished_at":now().isoformat(),"request_count":4,"content_sha256":digest(definition)}
        with connect(self.s) as c:
            c.execute("INSERT INTO blizzard_recipe_state(singleton,status,detail) VALUES(true,'running','fixture')")
            run=publish(c,report,plan_discovery(now()))
            from psycopg.types.json import Jsonb
            c.execute("UPDATE market_items SET name_de='Fixture Item',category='Material',subclass='Kristalle',item_level=60,quality='Rare',tooltip=%s WHERE item_id=20725",
                      (Jsonb({"lines":["Fixture output description"]}),))
            c.execute("UPDATE market_items SET tooltip=%s WHERE item_id=999999",(Jsonb({"lines":["Fixture reagent description"]}),))
        client=create_app(self.s).test_client()
        for path in ("/","/items","/items?q=20725","/items/20725","/professions","/crafting?status=all","/recipes/98765","/watchlist","/system"):
            response=client.get(path)
            self.assertEqual(response.status_code,200,path)
        for path,description in (("/professions","Fixture output description"),
                                 ("/crafting?status=all","Fixture output description"),
                                 ("/recipes/98765","Fixture reagent description"),
                                 ("/items/999999","Fixture output description")):
            html=client.get(path).get_data(as_text=True)
            self.assertIn("data-item-tooltip",html,path)
            self.assertIn(description,html,path)
        self.assertIn("Materialkosten / Craft",client.get("/professions").get_data(as_text=True))
        watch_response=client.get("/api/v2/watchlist?ids=20725").json
        watch=watch_response["items"][0]
        self.assertIsNotNone(watch_response["source_at"])
        self.assertIsNone(watch["trend24"])
        self.assertIsNone(watch["trend7"])
        self.assertEqual(watch["signal"],"insufficient")
        self.assertEqual(watch["tooltip"]["lines"],["Fixture output description"])
        self.assertEqual(watch["quality"],"Rare")
        # SQL ranking exercises exact stack/commodity accounting on PostgreSQL.
        from auctionhouse.craft_opportunities import opportunities,direct_purchase_costs
        from auctionhouse.market_read import snapshot
        from auctionhouse.recipe_read import current
        with connect(self.s) as c:
            _,recipe_run=current(c)
            rows,total,*_=opportunities(c,recipe_run,snapshot(c,self.s),{"status":"all"},500)
            self.assertEqual(total,1)
            self.assertEqual(rows[0]["cost"],100)
            self.assertEqual(rows[0]["price"],34)
            self.assertEqual(rows[0]["unit_cost"],100)
            vendor=lambda i: {"copper":30} if i==999999 else None
            vendor_rows,*_=opportunities(c,recipe_run,snapshot(c,self.s),{"status":"all"},500,vendor_lookup=vendor)
            self.assertEqual(vendor_rows[0]["cost"],60)
            self.assertEqual(vendor_rows[0]["vendor_materials"],1)
            bundle=lambda i: {"copper":70,"bundle":5,"vendor":"Fixture merchant","location":"Fixture",
                               "source":"https://www.wowhead.com/forever/item=999999"} if i==999999 else None
            bundle_rows,*_=opportunities(c,recipe_run,snapshot(c,self.s),{"status":"all"},500,vendor_lookup=bundle)
            self.assertEqual(bundle_rows[0]["cost"],70)
            self.assertEqual(bundle_rows[0]["vendor_materials"],1)
            costs,merchant=direct_purchase_costs(c,snapshot(c,self.s),[(999999,2)],bundle)
            self.assertEqual(costs[(999999,2)],70)
            self.assertEqual(merchant,{(999999,2)})
            from auctionhouse.craft_runtime import calculate
            result=calculate(c,snapshot(c,self.s),definition,recipe_run["id"],1,"buy",500,vendor_lookup=bundle)
            self.assertEqual(result["cost"],70)
            self.assertEqual(result["purchases"][0]["quantity"],5)
            self.assertEqual(result["surplus"][999999],3)


        market=client.get("/api/v2/items?q=20725").json
        self.assertEqual(market["total"],1)
        self.assertEqual(market["items"][0]["minimum"],34)
        for query,expected in (("category=Material&subclass=Kristalle",1),("category=Material&subclass=Wrong",0),
                               ("min_level=60&max_level=60",1),("min_level=61",0),
                               ("availability=buyable",1),("availability=not_buyable",0),
                               ("max_price=0",0),("min_price=34&max_price=34",1)):
            self.assertEqual(client.get("/api/v2/items?q=20725&"+query).json["total"],expected)
        self.assertEqual(client.get("/api/v2/items?min_price=100&max_price=50").status_code,400)
        self.assertEqual(client.get("/api/v2/items?min_level=70&max_level=60").status_code,400)
        html=client.get("/items?category=Material&subclass=Kristalle").get_data(as_text=True)
        self.assertIn('class="browse-tree"',html)
        self.assertIn("Kristalle",html)
        self.assertIn("/items/20725?category=Material",html)
        html=client.get("/items/20725?category=Material&subclass=Kristalle").get_data(as_text=True)
        self.assertIn('class="panel market-item-header"',html)
        self.assertIn("/items?category=Material",html)
        self.assertIn("Zurück zu Ergebnissen",html)
        for query,expected in (("output=item",1),("output=no_item",0),("source=unknown",1),("mechanics=1",0),
                               ("source=Drop",0),("category=Fixture&profession=1",1),
                               ("category=Wrong",0)):
            self.assertEqual(client.get("/api/v2/recipes?"+query).json["total"],expected)
        self.assertEqual(client.get("/api/v2/items/20725").json["offers"][0]["buyout_total"],101)
        recipe=client.get("/api/v2/recipes/98765?quantity=1").json
        self.assertEqual(recipe["calculation"]["recipe_run_id"],run)
        self.assertEqual(recipe["calculation"]["cost"],100)
        self.assertEqual(client.get("/api/v2/watchlist?ids=20725").json["items"][0]["minimum"],34)
