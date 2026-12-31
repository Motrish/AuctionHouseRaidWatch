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
