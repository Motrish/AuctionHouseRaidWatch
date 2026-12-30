import os
import unittest
from unittest.mock import Mock, patch
from auctionhouse.acquisition import item_sources, recipe_source, wowhead_item
from auctionhouse.recipe_read import by_item, item_relationships, calculation_item_ids


class AcquisitionTests(unittest.TestCase):
    def test_nested_calculation_items_include_intermediates_and_surplus(self):
        result={"tree":{"item_id":1,"children":[{"item_id":2,"children":[{"item_id":3,"children":[]}]}]},
                "purchases":[{"item_id":3}],"surplus":{4:1}}
        self.assertEqual(calculation_item_ids(result),{1,2,3,4})
        self.assertEqual(calculation_item_ids({"complete":False}),set())

    def test_exact_forever_links_and_conservative_recipe_identity(self):
        self.assertEqual(wowhead_item(20725),"https://www.wowhead.com/forever/de/item=20725")
        self.assertIsNone(wowhead_item("20725"))
        self.assertTrue(item_sources(20725))
        self.assertEqual(item_sources(987654321),[])
        storm={"blizzard_recipe_id":54829,"name":"Sturmschnitzer","outputs":{"crafted_item":250617}}
        result=recipe_source(storm)
        self.assertEqual(result["link"],"https://www.wowhead.com/forever/de/spell=1252366")
        self.assertEqual(result["learning_item"],251469)
        self.assertIn("Meilosh",result["sources"][0]["detail"])
        self.assertIsNone(recipe_source({**storm,"outputs":{"crafted_item":3}})["learning_item"])
        wrong=recipe_source({**storm,"spell_id":17})
        self.assertEqual(wrong["link"],"https://www.wowhead.com/forever/de/spell=17")
        self.assertIsNone(wrong["learning_item"])
        unknown=recipe_source({"blizzard_recipe_id":54829,"name":"Unbekannt & mehr"})
        self.assertFalse(unknown["exact_spell"])
        self.assertIn("search?q=Unbekannt+%26+mehr",unknown["link"])
        self.assertNotIn("54829",unknown["link"])

    def test_separate_produced_and_reagent_relationships(self):
        conn=Mock()
        rows=[
            {"recipe_id":1,"definition":{"name":"Output","reagents":None},"output_ids":[20725],"profession_ids":[1]},
            {"recipe_id":2,"definition":{"name":"Used","reagents":[{"item_id":20725,"quantity":3}]},"output_ids":[8],"profession_ids":[1]},
            {"recipe_id":3,"definition":{"name":"Both","reagents":[{"item_id":20725,"quantity":2}]},"output_ids":[20725],"profession_ids":[1]},
            {"recipe_id":4,"definition":{"name":"Unknown","reagents":None},"output_ids":[],"profession_ids":[1]},
            {"recipe_id":5,"definition":{"name":"Service","reagents":[{"item_id":20725,"quantity":4}]},"output_ids":[],"profession_ids":[1]},
        ]
        conn.execute.return_value.fetchall.return_value=rows
        self.assertEqual([r["recipe_id"] for r in by_item(conn,7,20725)],[1,2,3,5])
        self.assertEqual(conn.execute.call_args.args[1],(7,20725))
        with patch("auctionhouse.recipe_read.names",return_value={8:{"name_de":"Ergebnis"}}):
            result=item_relationships(conn,{"id":7,"inventory":[{"profession_id":1,"name":"Beruf"}]},20725)
        self.assertEqual([r["recipe_id"] for r in result["produced"]],[1,3])
        self.assertEqual([(r["recipe_id"],r["quantity"]) for r in result["reagents"]],[(2,3),(3,2),(5,4)])
        self.assertEqual(result["reagents"][0]["professions"],["Beruf"])
        self.assertEqual(item_relationships(conn,None,20725)["reagents"],[])


@unittest.skipUnless(os.getenv("RAIDWATCH_TEST_DATABASE_URL"),"Separate PostgreSQL test DB not configured")
class AcquisitionIntegration(unittest.TestCase):
    def test_current_revision_relationships_and_item_page(self):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import make_conninfo
        from psycopg.types.json import Jsonb
        from dataclasses import replace
        from uuid import uuid4
        from auctionhouse.config import load
        from auctionhouse.db import connect, initialize
        from auctionhouse.app import create_app
        dsn=os.environ["RAIDWATCH_TEST_DATABASE_URL"]
        schema="acquisition_"+uuid4().hex
        with psycopg.connect(dsn,autocommit=True) as c:
            c.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        def cleanup():
            with psycopg.connect(dsn,autocommit=True) as c:
                c.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
        self.addCleanup(cleanup)
        s=replace(load(),database_url=make_conninfo(dsn,options="-c search_path="+schema))
        initialize(s)
        with connect(s) as c:
            c.execute("INSERT INTO market_items(item_id,name_de) VALUES(20725,'Nexuskristall'),(8,'Ergebnis')")
            def add_run(digest):
                return c.execute("""INSERT INTO blizzard_recipe_runs(digest,captured_at,locale,inventory,recipe_count,requests)
                    VALUES(%s,now(),'de_DE',%s,3,3) RETURNING id""",(digest,Jsonb([{"profession_id":1,"name":"Testberuf"}]))).fetchone()["id"]
            old=add_run("a"*64)
            current=add_run("b"*64)
            def insert(run,ident,label,reagents,outputs):
                d={"name":label,"reagents":reagents}
                items=sorted(set(outputs)|{r["item_id"] for r in reagents or []})
                c.execute("""INSERT INTO blizzard_recipe_records(run_id,recipe_id,definition,digest,profession_ids,item_ids,output_ids)
                    VALUES(%s,%s,%s,%s,%s,%s,%s)""",(run,ident,Jsonb(d),"c"*64,[1],items,outputs))
            insert(old,10,"Veraltetes Rezept",[{"item_id":20725,"quantity":9}],[8])
            insert(current,11,"Herstellungsrezept",None,[20725])
            insert(current,12,"Verwendungsrezept",[{"item_id":20725,"quantity":5}],[8])
            insert(current,13,"Gleichzeitig",[{"item_id":20725,"quantity":2}],[20725])
            c.execute("""INSERT INTO blizzard_recipe_state(singleton,run_id,status,detail) VALUES(true,%s,'ok','fixture')
                ON CONFLICT(singleton) DO UPDATE SET run_id=excluded.run_id,status=excluded.status""",(current,))
        page=create_app(s).test_client().get("/items/20725")
        self.assertEqual(page.status_code,200)
        html=page.get_data(as_text=True)
        self.assertIn("Reagenz für (2)",html)
        self.assertIn("Herstellungsrezept",html)
        self.assertIn("Verwendungsrezept",html)
        self.assertIn("Testberuf",html)
        self.assertIn("Entzaubern",html)
        self.assertIn("https://www.wowhead.com/forever/de/item=20725",html)
        self.assertNotIn("Veraltetes Rezept",html)
        self.assertIn("frame-src 'none'",page.headers["Content-Security-Policy"])
