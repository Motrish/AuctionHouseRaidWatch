import base64
import unittest
from dataclasses import replace
from unittest.mock import patch
from auctionhouse.app import create_app
from auctionhouse.config import load
from auctionhouse.http import request, allowed_upstream, TransportError, UPSTREAM_HOSTS

TOKEN = "fixture-only-operator-token-" * 2

class OperatorSecurityTests(unittest.TestCase):
    def setUp(self):
        self.s = replace(load(), operator_token=TOKEN, provider="none")
        self.client = create_app(self.s).test_client()
        self.path = "/api/v1/items/13444/analysis"
        self.origin = {"Origin": self.s.public_origin}
        self.valid = {**self.origin, "Authorization": "Bearer " + TOKEN}
        self.basic = "Basic " + base64.b64encode(("operator:" + TOKEN).encode()).decode()

    def test_operator_and_origin_fail_closed(self):
        # No DB access may occur even when the request uses the expected Origin.
        with patch("auctionhouse.app.connect", side_effect=AssertionError("unexpected DB access")):
            for headers in (self.origin, {**self.origin, "Authorization":"Bearer wrong"},
                            {"Authorization":"Bearer "+TOKEN}, {**self.valid,"Origin":"https://evil.invalid"},
                            {**self.origin,"X-Forwarded-User":"operator"},
                            {**self.origin,"Authorization":"Basic "+base64.b64encode(("guest:"+TOKEN).encode()).decode()}):
                self.assertEqual(self.client.post(self.path,headers=headers,json={}).status_code,403)
            self.assertEqual(self.client.post(self.path,headers=self.valid,json={}).status_code,409)
            self.assertEqual(self.client.post(self.path,headers={**self.origin,"Authorization":self.basic},json={}).status_code,409)
            unconfigured=create_app(replace(self.s,operator_token="")).test_client()
            self.assertEqual(unconfigured.post(self.path,headers=self.valid,json={}).status_code,403)
            self.assertEqual(unconfigured.get("/operator").status_code,403)

    def test_content_limits_and_operator_challenge(self):
        with patch("auctionhouse.app.connect",side_effect=AssertionError("unexpected DB access")):
            self.assertEqual(self.client.post(self.path,headers=self.valid,data="{}",content_type="text/plain").status_code,403)
            self.assertEqual(self.client.post(self.path,headers=self.valid,json={"bad":"input"}).status_code,400)
            self.assertEqual(self.client.post(self.path,headers=self.valid,json={"x":"x"*3000}).status_code,413)
            denied=self.client.get("/operator")
            self.assertEqual(denied.status_code,401)
            self.assertIn("Basic",denied.headers["WWW-Authenticate"])
            self.assertNotIn(TOKEN.encode(),denied.data)
            self.assertEqual(self.client.get("/operator",headers={"Authorization":self.basic}).status_code,303)
            self.assertNotIn(TOKEN,repr(self.s))

    def test_invalid_operator_configuration(self):
        with patch.dict("os.environ",{"AH_OPERATOR_TOKEN":"short"}):
            with self.assertRaises(ValueError):
                load()

class TransportSecurityTests(unittest.TestCase):
    def test_exact_upstream_allowlist(self):
        for host in UPSTREAM_HOSTS:
            self.assertTrue(allowed_upstream("https://"+host+"/path?q=1"))
        with patch("auctionhouse.http.build_opener",side_effect=AssertionError("unexpected connection")):
            for url in ["http://eu.api.blizzard.com/a",
                        "https://127.0.0.1/x", "https://169.254.169.254/latest/meta-data",
                        "https://eu.api.blizzard.com.evil.invalid/",
                        "https://eu.api.blizzard.com:8080/a",
                        "https://attacker@eu.api.blizzard.com/",
                        "https://eu.api.blizzard.com@evil.invalid/",
                        "https://eu.api.blizzard.com/a#b",
                        "https://eu.api.blizzard.com/\\evil", "file:///etc/passwd"]:
                with self.subTest(url=url), self.assertRaises(TransportError):
                    request(url)
