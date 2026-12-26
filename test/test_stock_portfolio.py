"""Unit tests for lambdas/stock_portfolio.py (no AWS or network needed).

Run:  python -m unittest discover -s test -p "test_*.py"
"""
import json
import os
import sys
import types
import unittest
from unittest import mock

try:
    import boto3  # noqa: F401
except ImportError:  # keep tests runnable without boto3 installed
    sys.modules["boto3"] = types.ModuleType("boto3")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lambdas"))
os.environ["HOLDINGS_TABLE_NAME"] = "test-table"
os.environ["ADMIN_TOKEN"] = "secret-token-123"

import stock_portfolio as sp  # noqa: E402


class FakeTable:
    def __init__(self):
        self.items = {}

    def scan(self, **_):
        return {"Items": list(self.items.values())}

    def get_item(self, Key):
        item = self.items.get(Key["symbol"])
        return {"Item": item} if item else {}

    def put_item(self, Item):
        self.items[Item["symbol"]] = Item

    def delete_item(self, Key):
        self.items.pop(Key["symbol"], None)


def event(method, path, body=None, token=None):
    return {
        "rawPath": path,
        "headers": {"x-admin-token": token} if token else {},
        "body": json.dumps(body) if body is not None else None,
        "requestContext": {"http": {"method": method}},
    }


class StockPortfolioTests(unittest.TestCase):
    def setUp(self):
        self.table = FakeTable()
        patches = [
            mock.patch.object(sp, "_get_table", return_value=self.table),
            mock.patch.object(sp, "fetch_price", side_effect=lambda s: {"AAPL": 200.0, "MSFT": None}.get(s)),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def call(self, *args, **kwargs):
        resp = sp.lambda_handler(event(*args, **kwargs), None)
        body = json.loads(resp["body"]) if resp["headers"]["Content-Type"] == "application/json" else resp["body"]
        return resp["statusCode"], body

    def test_html_page(self):
        status, body = self.call("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("My Stock Portfolio", body)

    def test_add_requires_admin_token(self):
        payload = {"symbol": "aapl", "shares": 10, "buyPrice": 150}
        self.assertEqual(self.call("POST", "/api/holdings", payload)[0], 401)
        self.assertEqual(self.call("POST", "/api/holdings", payload, token="wrong")[0], 401)
        self.assertEqual(self.call("POST", "/api/holdings", payload, token="secret-token-123")[0], 200)
        self.assertIn("AAPL", self.table.items)

    def test_validation(self):
        t = "secret-token-123"
        self.assertEqual(self.call("POST", "/api/holdings", {"symbol": "A B", "shares": 1, "buyPrice": 1}, token=t)[0], 400)
        self.assertEqual(self.call("POST", "/api/holdings", {"symbol": "AAPL", "shares": -1, "buyPrice": 1}, token=t)[0], 400)
        self.assertEqual(self.call("POST", "/api/holdings", {"symbol": "AAPL", "shares": "x", "buyPrice": 1}, token=t)[0], 400)

    def test_portfolio_totals_and_unpriced(self):
        t = "secret-token-123"
        self.call("POST", "/api/holdings", {"symbol": "AAPL", "shares": 10, "buyPrice": 150}, token=t)
        self.call("POST", "/api/holdings", {"symbol": "MSFT", "shares": 5, "buyPrice": 300}, token=t)
        status, body = self.call("GET", "/api/portfolio")
        self.assertEqual(status, 200)
        totals = body["totals"]
        self.assertEqual(totals["marketValue"], 2000.0)
        self.assertEqual(totals["invested"], 1500.0)
        self.assertEqual(totals["gain"], 500.0)
        self.assertEqual(totals["gainPct"], 33.33)
        self.assertEqual(totals["unpricedCount"], 1)
        msft = [h for h in body["holdings"] if h["symbol"] == "MSFT"][0]
        self.assertIsNone(msft["price"])

    def test_delete(self):
        t = "secret-token-123"
        self.call("POST", "/api/holdings", {"symbol": "AAPL", "shares": 1, "buyPrice": 1}, token=t)
        self.assertEqual(self.call("DELETE", "/api/holdings/AAPL")[0], 401)
        self.assertEqual(self.call("DELETE", "/api/holdings/AAPL", token=t)[0], 200)
        self.assertEqual(self.call("DELETE", "/api/holdings/AAPL", token=t)[0], 404)

    def test_session_and_routes(self):
        self.assertEqual(self.call("GET", "/api/session")[0], 401)
        self.assertEqual(self.call("GET", "/api/session", token="secret-token-123")[0], 200)
        self.assertEqual(self.call("GET", "/nope")[0], 404)
        self.assertEqual(self.call("PUT", "/api/portfolio")[0], 405)


class FetchPriceTests(unittest.TestCase):
    """fetch_price against a faked Finnhub response (no network)."""

    def setUp(self):
        sp._price_cache.clear()
        os.environ["FINNHUB_API_KEY"] = "test-key-1234567890"

    def fake_response(self, payload):
        resp = mock.MagicMock()
        resp.read.return_value = json.dumps(payload).encode("utf-8")
        resp.__enter__.return_value = resp
        return resp

    def test_parses_current_price_and_sends_key_in_header(self):
        with mock.patch.object(sp.urllib.request, "urlopen", return_value=self.fake_response({"c": 123.45})) as m:
            self.assertEqual(sp.fetch_price("AAPL"), 123.45)
        request = m.call_args[0][0]
        self.assertEqual(request.get_header("X-finnhub-token"), "test-key-1234567890")
        self.assertNotIn("test-key", request.full_url)

    def test_share_class_symbol_uses_dot(self):
        with mock.patch.object(sp.urllib.request, "urlopen", return_value=self.fake_response({"c": 400})) as m:
            sp.fetch_price("BRK-B")
        self.assertIn("symbol=BRK.B", m.call_args[0][0].full_url)

    def test_unknown_symbol_returns_none(self):
        with mock.patch.object(sp.urllib.request, "urlopen", return_value=self.fake_response({"c": 0, "d": None})):
            self.assertIsNone(sp.fetch_price("TESLA"))

    def test_network_or_auth_error_returns_none(self):
        err = sp.urllib.error.HTTPError("u", 401, "Unauthorized", {}, None)
        with mock.patch.object(sp.urllib.request, "urlopen", side_effect=err):
            self.assertIsNone(sp.fetch_price("AAPL"))


if __name__ == "__main__":
    unittest.main()
