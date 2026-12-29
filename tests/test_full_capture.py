import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from unittest.mock import Mock
from auctionhouse.config import load
from auctionhouse.full_capture import fetch_full_market, verify_index, make_capture, MARKET
from auctionhouse.http import TransportError

AT = datetime(2026, 12, 29, 12, tzinfo=timezone.utc)
BASE = "/data/wow/ruleset/2/auctions"
def index(name="PvE Alliance"):
    return {"ruleset_id":2,"auctions":[{"id":111,"name":name},{"id":112,"name":"PvE Horde"}]}
def actual(value=101):
    return {"id":111,"auctions":[{"id":1,"item":{"id":20725},"quantity":3,"buyout":value}]}
def commodity(value=50):
    return {"id":111,"auctions":[{"id":2,"item":{"id":999999},"quantity":4,"unit_price":value}]}
def headers(at=AT):
    return {"Last-Modified":format_datetime(at, usegmt=True)}
def capture(r_at=AT,c_at=AT,fetch_at=AT+timedelta(minutes=1),regular=101,commodities=50):
    return make_capture(actual(regular),headers(r_at),fetch_at,commodity(commodities),headers(c_at),fetch_at)

class FullCaptureTests(unittest.TestCase):
    def setUp(self):
        self.b=Mock()
        self.b.s=load()
        self.b.token="fixture-token"

    def test_scoped_routes_and_independent_times(self):
        self.b.get.side_effect=[(index(),{}),(actual(),headers(AT)),(commodity(),headers(AT-timedelta(minutes=2)))]
        stamps=iter([AT+timedelta(seconds=30),AT+timedelta(seconds=50)])
        got=fetch_full_market(self.b,clock=lambda:next(stamps))
        self.assertEqual(got.market,MARKET)
        self.assertEqual(got.regular.source_at,AT)
        self.assertEqual(got.commodities.source_at,AT-timedelta(minutes=2))
        self.assertEqual(got.observed_at,AT+timedelta(seconds=50))
        self.assertEqual(len(got.offers),2)
        self.assertEqual([x.args[0] for x in self.b.get.call_args_list],[BASE+"/",BASE+"/111",BASE+"/111/commodities"])
        self.assertTrue(all(x.kwargs=={"locale":"en_GB"} for x in self.b.get.call_args_list))
        self.b.s=replace(self.b.s,house=112)
        old=self.b.get.call_count
        with self.assertRaises(TransportError):
            fetch_full_market(self.b)
        self.assertEqual(self.b.get.call_count,old)

    def test_scope_and_wrong_house_fail_closed(self):
        for bad in [index("Horde"),index("Alliance Horde"),index("nonalliance"),index("PvP Alliance"),
                    {"auctions":[{"id":111,"name":"Alliance"},{"id":111,"name":"Alliance"}]},
                    {"ruleset_id":1,"auctions":[{"id":111,"name":"Alliance"}]}]:
            with self.subTest(bad=bad), self.assertRaises(TransportError):
                verify_index(bad)
        self.b.get.side_effect=[(index(),{}),({"id":112,"auctions":[]},headers()),(commodity(),headers())]
        with self.assertRaises(TransportError):
            fetch_full_market(self.b,clock=lambda:AT)
    
    def test_bad_timestamps_or_payload_are_not_empty_markets(self):
        for h in [{},{"Last-Modified":"invalid"},{"Last-Modified":"Tue, 29 Dec 2026 12:00:00"},
                  headers(AT+timedelta(minutes=10)),{"Last-Modified":format_datetime(AT,usegmt=True),"last-modified":format_datetime(AT,usegmt=True)}]:
            with self.subTest(h=h), self.assertRaises(TransportError):
                make_capture(actual(),headers(),AT,commodity(),h,AT)
        with self.assertRaises(TransportError):
            make_capture(actual(),headers(),AT,{"id":111},headers(),AT)
        self.assertEqual(make_capture({"auctions":[]},headers(),AT,{"auctions":[]},headers(),AT).offers,())

    def test_one_token_refresh_then_no_fast_retry_for_other_failures(self):
        self.b.get.side_effect=[TransportError("Upstream HTTP 401"),(index(),{}),
                                (actual(),headers()),(commodity(),headers())]
        self.assertEqual(len(fetch_full_market(self.b,clock=lambda:AT).offers),2)
        self.assertIsNone(self.b.token)
        self.assertEqual(self.b.get.call_count,4)
        for error in ["Upstream HTTP 429","Upstream HTTP 503","Upstream connection failed"]:
            self.b.get.reset_mock()
            self.b.get.side_effect=[(index(),{}),(actual(),headers()),TransportError(error)]
            with self.assertRaisesRegex(TransportError,error):
                fetch_full_market(self.b,clock=lambda:AT)
            self.assertEqual(self.b.get.call_count,3)
        self.b.get.reset_mock()
        self.b.get.side_effect=[TransportError("Upstream HTTP 401"),TransportError("Upstream HTTP 401")]
        with self.assertRaises(TransportError):
            fetch_full_market(self.b)
        self.assertEqual(self.b.get.call_count,2)
