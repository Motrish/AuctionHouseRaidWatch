import copy
import unittest
from auctionhouse.full_market import normalize_full_market, full_market_fingerprint
from auctionhouse.catalog import load_catalog

def auction(id=1, item=20725, quantity=3, buyout=101, **kwargs):
    return {"id":id,"item":{"id":item},"quantity":quantity,"buyout":buyout,**kwargs}
def commodity(id=1, item=20725, quantity=4, unit_price=300, **kwargs):
    return {"id":id,"item":{"id":item},"quantity":quantity,"unit_price":unit_price,**kwargs}
def doc(*records):
    return {"auctions":list(records)}

class FullMarketNormalizationTests(unittest.TestCase):
    def test_unknown_items_variants_exact_stacks_and_bid_only(self):
        self.assertNotIn(20725,load_catalog())
        a=auction()
        b=auction(id=2,item=999999,quantity=2,buyout=91)
        b["item"].update(bonus_lists=[7,3],modifiers=[{"type":9,"value":10}],context=4)
        c=auction(id=3,item=999999,buyout=0,bid=25)
        offers=normalize_full_market(doc(a,b,c),doc(commodity()))
        self.assertEqual(len(offers),4)
        self.assertEqual({o.item_id for o in offers},{20725,999999})
        self.assertEqual(offers[0].buyout_total,101)
        self.assertEqual(offers[0].effective_unit_price,34)
        self.assertIsNone(offers[0].unit_price)
        self.assertTrue(offers[2].bid_only)
        self.assertIsNone(offers[2].effective_unit_price)
        self.assertEqual(offers[2].bid_total,25)
        self.assertEqual(offers[3].buyout_total,1200)
        self.assertEqual(offers[3].unit_price,300)
        self.assertNotEqual(offers[1].variant,offers[2].variant)
        self.assertEqual(full_market_fingerprint(offers),full_market_fingerprint(offers[::-1]))

    def test_variant_order_and_exact_amount_in_fingerprint(self):
        a=auction()
        a["item"].update(bonus_lists=[3,7],modifiers=[{"type":2,"value":4},{"type":1,"value":7}])
        b=copy.deepcopy(a)
        b["item"]["bonus_lists"].reverse()
        b["item"]["modifiers"].reverse()
        def fp(r): return full_market_fingerprint(normalize_full_market(doc(r),doc()))
        self.assertEqual(fp(a),fp(b))
        b["buyout"]=102  # both round to 34 copper per unit, but distinct exact totals
        self.assertNotEqual(fp(a),fp(b))
        b["buyout"]=101
        b["item"]["modifiers"][0]["value"]=8
        self.assertNotEqual(fp(a),fp(b))

    def test_incomplete_or_corrupt_responses_are_not_zero(self):
        for regular, commodities in [(doc(),{}),(None,doc()),(doc(auction(quantity=0)),doc()),
                                    (doc(auction(item=True)),doc()),(doc(auction(buyout=0)),doc()),
                                    (doc(),doc(commodity(unit_price=0))),(doc(),doc(commodity(quantity=10**15))),
                                    (doc(auction(id=2),auction(id=2)),doc()),
                                    (doc(auction(quantity=3,buyout=300)),doc(commodity(quantity=3,unit_price=100))),
                                    (doc(auction(item={"wrong":"shape"})),doc())]:
            with self.subTest(regular=regular,commodities=commodities),self.assertRaises(ValueError):
                normalize_full_market(regular,commodities)
        self.assertEqual(normalize_full_market(doc(),doc()),[])

    def test_equal_prices_with_distinct_ids_not_deduplicated(self):
        offers=normalize_full_market(doc(auction(id=1),auction(id=2)),doc(commodity(id=1,item=999999)))
        self.assertEqual(len(offers),3)
        self.assertEqual(sum(o.quantity for o in offers),10)

    def test_unknown_variant_fields_preserved_and_invalid_modifiers_rejected(self):
        a=auction();a["item"]["future_attribute"]={"ordered":[1,2],"value":3}
        b=copy.deepcopy(a);b["item"]["future_attribute"]["ordered"].reverse()
        x=normalize_full_market(doc(a),doc())[0]
        y=normalize_full_market(doc(b),doc())[0]
        self.assertNotEqual(x.variant,y.variant)
        for attributes in ({"bonus_lists":[True]},{"modifiers":[{"type":1}]},
                           {"new":float("nan")},{"new":"x"*9000}):
            a=auction();a["item"].update(attributes)
            with self.assertRaises(ValueError):
                normalize_full_market(doc(a),doc())
