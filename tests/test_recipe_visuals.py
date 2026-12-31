import unittest
from unittest.mock import Mock,patch
from auctionhouse.item_visuals import tooltip_metadata,forever_icon_url
from auctionhouse.recipe_visuals import card, resolve_visual, recipe_media_id, example_item_lines, ENCHANT_ICON
from auctionhouse.http import TransportError

class RecipeVisualTests(unittest.TestCase):
    def test_rich_item_metadata_only_confirmed_fields(self):
        doc={"id":1,"level":60,"sell_price":40000,"preview_item":{
            "binding":{"name":"Wird beim Anlegen gebunden"},"inventory_type":{"name":"Schmuck"},
            "armor":{"display":{"display_string":"40 Rüstung"}},
            "weapon":{"damage":{"display_string":"10–20 Schaden"},"attack_speed":{"display_string":"Tempo 2,00"},"dps":{"display_string":"7,5 Schaden pro Sekunde"}},
            "stats":[{"display":{"display_string":"+9 Willenskraft"}}],
            "requirements":{"level":{"display_string":"Benötigt Stufe 50"},"skill":{"profession":{"name":"Ingenieurskunst"},"level":300}},
            "spells":[{"description":"Benutzen: Beispiel"}],"recipe":{"item":{"item":{"id":16022}}}}}
        meta=tooltip_metadata(doc,"de_DE")
        for line in ("Gegenstandsstufe 60","Wird beim Anlegen gebunden","Schmuck","40 Rüstung","10–20 Schaden","+9 Willenskraft","Benötigt Stufe 50","Benötigt Ingenieurskunst (300)","Benutzen: Beispiel","Verkaufspreis: 4g 00s 00c"):
            self.assertIn(line,meta["lines"])
        self.assertEqual(meta["teaches_item_id"],16022)
        self.assertEqual(tooltip_metadata({"id":1,"preview_item":{"stats":"bad"}},"de_DE")["lines"],[])

    def test_exact_example_and_generic_enchant(self):
        definition={"name":"Armschiene - Überragende Willenskraft","spell_id":None,"outputs":{},"memberships":[{"profession_id":333}],"reagents":[{"item_id":11176,"quantity":7}]}
        result=card(123,definition,{11176:{"name_de":"Traumstaub"}})
        self.assertEqual(result["id"],123); self.assertEqual(result["kind"],"recipe")
        self.assertIn("Armschienen dauerhaft mit +9 Willenskraft verzaubern.",result["lines"])
        self.assertIn("Reagenzien: 7 × Traumstaub",result["lines"])
        self.assertEqual(result["icon"],"/static/recipe-enchant.png")
        different=card(124,{**definition,"name":"Andere Verzauberung"},{})
        self.assertFalse(any("+9" in x for x in different["lines"]))
        self.assertEqual(card(125,{"name":"Arkanitdrachling","outputs":{"crafted_item":16022},"reagents":None},{})["icon"],"/assets/items/16054")
        self.assertIn("inv_scroll_06.jpg",forever_icon_url(16054))
        self.assertTrue(any("Betreiberbeispiel" in l for l in example_item_lines(16054,[])))

    def test_recipe_quality_keeps_source_identity(self):
        definition={"name":"Arkanitdrachling","outputs":{"crafted_item":16022},"reagents":[]}
        names={16054:{"quality":"Selten"},16022:{"tooltip":{"quality":"Episch"}}}
        recipe=card(123,definition,names)
        self.assertEqual((recipe["quality"],recipe["quality_source"]),("Selten","Rezeptgegenstand"))
        crafting=card(123,definition,names,prefer_output_quality=True)
        self.assertEqual((crafting["quality"],crafting["quality_source"]),("Episch","Ergebnisitem"))
        self.assertEqual(crafting["icon"],recipe["icon"])
        self.assertEqual(crafting["lines"],recipe["lines"])
        self.assertEqual(card(123,definition,{16022:names[16022]})["quality"],"Episch")
        service=card(124,{"name":"Andere Verzauberung","outputs":{},"reagents":[]},{})
        self.assertIsNone(service["quality"])
        self.assertIsNone(service["quality_source"])

    def test_verified_media_and_spell_namespaces(self):
        media={"id":321,"key":{"href":"https://eu.api.blizzard.com/data/wow/media/recipe/321?namespace=static-forever-eu"}}
        self.assertEqual(recipe_media_id({"media":media}),321)
        self.assertIsNone(recipe_media_id({"media":{**media,"key":{"href":"https://evil.example/data/wow/media/recipe/321"}}}))
        client=Mock()
        icon="https://render.worldofwarcraft.com/eu/icons/56/example.jpg"
        client.get.side_effect=[({"id":123,"media":media,"spell":{"id":20009}},{}),({"id":321,"assets":[{"key":"icon","value":icon}]},{}),({"id":20009,"description":"Zaubertext"}, {})]
        data=b"\xff\xd8\xffx\xff\xd9"
        with patch("auctionhouse.recipe_visuals.request",return_value=(data,{"Content-Type":"image/jpeg"})):
            result=resolve_visual(client,{"spell_id":20009},123,"de_DE")
        self.assertEqual(result[0],["Zaubertext"]);self.assertEqual(result[2],data)
        self.assertEqual([x.args[0] for x in client.get.call_args_list],["/data/wow/recipe/123","/data/wow/media/recipe/321","/data/wow/spell/20009"])
        client.get.side_effect=[({"id":999},{})]
        with self.assertRaises(TransportError): resolve_visual(client,{},123,"de_DE")


    def test_existing_learning_preview_is_the_single_result_card(self):
        definition={"name":"Sturmschnitzer","outputs":{"crafted_item":250617},
                    "crafted_quantity":{"minimum":1,"maximum":1},
                    "reagents":[{"item_id":1,"quantity":20},{"item_id":2,"quantity":10}]}
        learning=251469
        names={
            learning:{"name_de":"Pläne: Sturmschnitzer","quality":"Selten","tooltip":{
                "teaches_item_id":250617,"lines":["Gegenstandsstufe 60","Lehrt Euch die Herstellung.",
                    "Ergebnis: Sturmschnitzer","Zweihändig","155 – 233 Schaden","+15 Stärke",
                    "Verkaufspreis: 7g 45s 98c","Legionitbarren (20), Azerothiumbarren (10)"]}},
            250617:{"name_de":"Sturmschnitzer","quality":"Selten","tooltip":{"lines":[
                "Gegenstandsstufe 63","Zweihändig","155 – 233 Schaden","+15 Stärke","Verkaufspreis: 7g 45s 98c"]}},
            1:{"name_de":"Legionitbarren"},2:{"name_de":"Azerothiumbarren"}}
        result=card(54829,definition,names,learning_override=learning,prefer_output_quality=True)
        self.assertEqual(result["lines"][:result["result_after"]],[
            "Rezeptgegenstand: Pläne: Sturmschnitzer","Gegenstandsstufe 60","Lehrt Euch die Herstellung."])
        self.assertEqual(result["result_item"]["id"],250617)
        self.assertEqual(result["result_item"]["quality_class"],"quality-rare")
        self.assertIn("Gegenstandsstufe 63",result["result_item"]["lines"])
        self.assertEqual(result["result_item"]["lines"].count("+15 Stärke"),1)
        self.assertNotIn("+15 Stärke",result["lines"])
        self.assertNotIn("Legionitbarren (20), Azerothiumbarren (10)",result["result_item"]["lines"])
        self.assertEqual(sum(l.startswith("Reagenzien:") for l in result["lines"]),1)
        self.assertFalse(any(l.startswith("Ergebnis:") for l in result["lines"]))

    def test_new_structured_preview_preserves_header_and_output_independently(self):
        doc={"id":251469,"level":60,"preview_item":{
            "description":"Lerngegenstand.",
            "recipe":{"item":{"item":{"id":250617},"name":"Sturmschnitzer",
                              "level":{"display_string":"Gegenstandsstufe 60"},
                              "description":"Vorschau."},
                      "reagents_display_string":"Material (2)"}}}
        meta=tooltip_metadata(doc,"de_DE")
        self.assertIn("Gegenstandsstufe 60",meta["recipe_header_lines"])
        self.assertIn("Gegenstandsstufe 60",meta["recipe_preview"]["lines"])
        result=card(54829,{"name":"Sturmschnitzer","outputs":{"crafted_item":250617},"reagents":[]},
                    {251469:{"tooltip":meta},250617:{"name_de":"Sturmschnitzer","tooltip":{"lines":["Direktdetails"]}}},
                    learning_override=251469)
        self.assertIn("Vorschau.",result["result_item"]["lines"])
        self.assertNotIn("Direktdetails",result["result_item"]["lines"])
        self.assertNotIn("Vorschau.",result["lines"])
