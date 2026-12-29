import unittest
from unittest.mock import Mock
from auctionhouse.diagnostics import event,fault
from auctionhouse.http import TransportError

class DiagnosticTests(unittest.TestCase):
    def test_only_fixed_codes_and_numeric_counters(self):
        self.assertEqual(fault(TransportError("Upstream HTTP 429",retry_after=120)),("rate_limited",429,120))
        self.assertEqual(fault(TransportError("opaque upstream credential value")),("invalid_schema",None,0))
        c=Mock()
        with self.assertRaises(ValueError):
            event(c,"eu:2:111","recipes","recipe","error",reason="arbitrary raw message")
        c.execute.assert_not_called()
        event(c,"eu:2:111","recipes","recipe","error",reason="http_error",http_status=404)
        self.assertEqual(c.execute.call_count,2)
