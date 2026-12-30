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


    def test_quarantined_recipe_not_used_even_with_partial_fields(self):
        root=recipe(1,10,1,[(2,2)])
        alternative=recipe(2,2,1,[(3,1)])
        alternative["mechanics_issue"]=True
        def book(item):
            return {3:[{"route":"commodity","quantity":100,"buyout_total":100,"unit_price":1}]}.get(item,[])
        self.assertFalse(plan_recipe(root,1,book,{2:[alternative]})["complete"])
        root["mechanics_issue"]=True
        self.assertFalse(plan_recipe(root,1,lambda _: [{"route":"commodity","quantity":10,"unit_price":2}],{})["complete"])
