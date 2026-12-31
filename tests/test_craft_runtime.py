import unittest
from auctionhouse.craft_runtime import plan_recipe

def recipe(rid,item,amount,reagents):
    return {"blizzard_recipe_id":rid,"outputs":{"crafted_item":item},
            "crafted_quantity":{"minimum":amount,"maximum":amount},
            "reagents":[{"item_id":i,"quantity":q} for i,q in reagents]}

class RuntimeCraftTests(unittest.TestCase):
    def test_exact_stacks_shared_stock_and_recursive_choice(self):
        root=recipe(1,10,1,[(2,2),(3,1)])
        alternative=recipe(2,3,1,[(2,2)])
        def book(item):
            return {2:[{"route":"auction","quantity":5,"buyout_total":100,"unit_price":None}],
                    3:[{"route":"commodity","quantity":1,"buyout_total":200,"unit_price":200}]}.get(item,[])
        result=plan_recipe(root,1,book,{3:[alternative]},price=300,is_fresh=True)
        self.assertTrue(result["complete"])
        self.assertEqual(result["cost"],100)
        self.assertEqual(result["surplus"][2],1)
        self.assertEqual(result["profit"],185)
        missing=plan_recipe(root,3,book,{3:[alternative]},price=300,is_fresh=True)
        self.assertFalse(missing["complete"])


    def test_76_transmutations_use_ah_prices_not_free_cooldowns(self):
        root=recipe(1,10,1,[(2,76)])
        transmute={**recipe(2,2,1,[(3,1)]),"name":"Transmutieren: Test"}
        def book(item):
            return {2:[{"route":"commodity","quantity":100,"unit_price":100,"buyout_total":10000}],
                    3:[{"route":"commodity","quantity":100,"unit_price":1,"buyout_total":100}]}.get(item,[])
        result=plan_recipe(root,1,book,{2:[transmute]},price=10000,is_fresh=True)
        self.assertTrue(result["complete"])
        self.assertEqual(result["cost"],7600)
        self.assertEqual(result["purchases"],[{"item_id":2,"quantity":76,"cost":7600}])
        self.assertEqual(result["tree"]["children"][0]["method"],"buy")
        self.assertFalse(plan_recipe(root,1,lambda i:book(i) if i!=2 else [],{2:[transmute]})["complete"])
        self.assertFalse(plan_recipe(transmute,76,book,{})["complete"])
        single=plan_recipe(transmute,1,book,{},price=100,is_fresh=True)
        self.assertTrue(single["complete"])
        self.assertTrue(single["cooldown_restricted"])
        self.assertIsNone(single["profit"])
        self.assertEqual(single["conditional_profit"],94)

    def test_explicit_cooldown_and_transmutation_category(self):
        from auctionhouse.craft_constraints import restricted,with_visual_cooldown
        from auctionhouse.craft_opportunities import quote
        row={**recipe(1,10,1,[(2,1)]),"memberships":[{"category":"Transmutation"}]}
        self.assertTrue(restricted(row))
        self.assertTrue(restricted(with_visual_cooldown(recipe(2,10,1,[(2,1)]),["24 Stunden Abklingzeit"])))
        self.assertFalse(restricted(with_visual_cooldown(recipe(2,10,1,[(2,1)]),["Benutzen: Gegenstand aktivieren (1 Stunde Abklingzeit)"])))
        result=quote(row,{10:(100,1)},{(2,1):10},500,current=True)
        self.assertEqual(result["cost"],10)
        self.assertEqual(result["status"],"cooldown")
        self.assertIsNone(result["profit"])
        self.assertEqual(result["conditional_profit"],85)

    def test_quarantined_recipe_not_used_even_with_partial_fields(self):
        root=recipe(1,10,1,[(2,2)])
        alternative=recipe(2,2,1,[(3,1)])
        alternative["mechanics_issue"]=True
        def book(item):
            return {3:[{"route":"commodity","quantity":100,"buyout_total":100,"unit_price":1}]}.get(item,[])
        self.assertFalse(plan_recipe(root,1,book,{2:[alternative]})["complete"])
        root["mechanics_issue"]=True
        self.assertFalse(plan_recipe(root,1,lambda _: [{"route":"commodity","quantity":10,"unit_price":2}],{})["complete"])

    def test_vendor_and_ah_mixed_costs_and_stock(self):
        from auctionhouse.vendor_prices import vendor_offer, purchase_quote, lowest_purchase
        vendor=vendor_offer(14341)
        self.assertIsNotNone(vendor)
        unit=vendor["copper"]
        self.assertIsNone(vendor_offer(251469))  # gated learning item
        self.assertEqual(lowest_purchase(vendor,1,False)["source"],"Händler")
        self.assertEqual(lowest_purchase(vendor,1,True)["source"],"AH")
        rows=[{"route":"auction","quantity":100,"buyout_total":unit*20,"unit_price":None},
              {"route":"commodity","quantity":2,"unit_price":unit//2,"buyout_total":unit}]
        result=plan_recipe(recipe(1,10,1,[(14341,4)]),1,lambda _:rows,{},vendor_lookup=vendor_offer)
        self.assertTrue(result["complete"])
        self.assertEqual(result["cost"],2*(unit//2)+2*unit)
        self.assertEqual([p["quantity"] for p in result["purchases"]],[2,2])
        self.assertEqual(result["purchases"][1]["source"],"vendor")
        self.assertEqual(rows[1]["quantity"],2)
        self.assertEqual(purchase_quote([],4,vendor)["cost"],4*unit)
        self.assertIsNone(purchase_quote([],4))
        self.assertEqual(purchase_quote([{"route":"auction","quantity":5,"buyout_total":unit,"unit_price":None}],2,vendor)["surplus"],3)

    def test_ah_only_selects_cheaper_whole_stacks_and_mixed_commodities(self):
        from auctionhouse.vendor_prices import purchase_quote
        rows=[{"route":"auction","quantity":20,"buyout_total":100},
              {"route":"auction","quantity":2,"buyout_total":18},
              {"route":"commodity","quantity":1,"unit_price":12,"buyout_total":12}]
        self.assertEqual(purchase_quote(rows,1)["cost"],12)
        self.assertEqual(purchase_quote(rows,2)["cost"],18)
        result=purchase_quote(rows,3)
        self.assertEqual((result["cost"],result["ah_quantity"],result["surplus"]),(30,3,0))
        self.assertEqual(result["takes"],[(1,2),(2,1)])
        self.assertIsNone(purchase_quote(rows,24))
        plan=plan_recipe(recipe(7,10,1,[(2,3)]),1,lambda _:rows,{},vendor_lookup=None)
        self.assertEqual(plan["cost"],30)

    def test_vendor_bundle_exact_mixed_quote_and_surplus(self):
        from auctionhouse.vendor_prices import vendor_offer, purchase_quote, vendor_sources, vendor_coverage
        vendor=vendor_offer(3372)
        self.assertEqual((vendor["bundle"],vendor["copper"]),(5,180))
        self.assertEqual(purchase_quote([],2,vendor)["vendor_quantity"],5)
        self.assertEqual(purchase_quote([],2,vendor)["surplus"],3)
        rows=[{"route":"commodity","quantity":20,"unit_price":70,"buyout_total":1400}]
        q=purchase_quote(rows,6,vendor)
        self.assertEqual((q["cost"],q["ah_quantity"],q["vendor_quantity"]),(250,1,5))
        self.assertEqual(q["takes"],[(0,1)])
        # Exact within the bounded book: the first cheapest-per-unit stack can
        # be more expensive than the later stack for the required quantity.
        rows=[{"route":"auction","quantity":5,"buyout_total":100},
              {"route":"auction","quantity":3,"buyout_total":90}]
        self.assertEqual(purchase_quote(rows,3,vendor)["cost"],90)
        result=plan_recipe(recipe(1,10,1,[(3372,2),(3372,3)]),1,lambda _:[],{},vendor_lookup=vendor_offer)
        self.assertEqual(result["cost"],180)
        self.assertEqual(result["purchases"][0]["quantity"],5)
        self.assertFalse(result["surplus"])
        self.assertIsNone(vendor_offer(3371))
        self.assertEqual(vendor_sources(3371)[0]["stock"],"unknown")
        self.assertIsNone(vendor_offer(251469))
        self.assertGreater(vendor_coverage()["known"],vendor_coverage()["priced"])
        # Large quantities still buy full vendor packs, never fractional ones.
        self.assertEqual(purchase_quote([],257,vendor)["cost"],52*180)
