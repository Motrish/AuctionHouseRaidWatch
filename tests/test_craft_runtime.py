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
