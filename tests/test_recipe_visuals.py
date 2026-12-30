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
