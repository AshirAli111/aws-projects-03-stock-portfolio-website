"""Stock Portfolio Lambda.

Routes (Lambda Function URL, payload v2):
    GET    /                      -> HTML portfolio website (public)
    GET    /api/portfolio         -> holdings with live prices and totals (public)
    GET    /api/session           -> 200 if x-admin-token is valid (admin)
    POST   /api/holdings          -> add or update a holding (admin)
    DELETE /api/holdings/{SYMBOL} -> remove a holding (admin)

Prices come from Finnhub (free API key, US stocks). Prices may be delayed.
"""
import base64
import hmac
import json
import logging
import math
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import boto3

logger = logging.getLogger()
logger.setLevel(logging.INFO)

PRICE_URL = "https://finnhub.io/api/v1/quote"
HTTP_TIMEOUT = 6
PRICE_CACHE_TTL = 60
MAX_HOLDINGS = 50
SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-]{0,9}$")

_table = None
_price_cache = {}
_html_cache = None


class BadRequest(Exception):
    pass


class Unauthorized(Exception):
    pass


class NotFound(Exception):
    pass


# ---------- storage ----------

def _get_table():
    global _table
    if _table is None:
        _table = boto3.resource("dynamodb").Table(os.environ["HOLDINGS_TABLE_NAME"])
    return _table


def list_holdings():
    table = _get_table()
    resp = table.scan()
    items = resp["Items"]
    while "LastEvaluatedKey" in resp:
        resp = table.scan(ExclusiveStartKey=resp["LastEvaluatedKey"])
        items.extend(resp["Items"])
    return sorted(items, key=lambda i: i["symbol"])


def put_holding(symbol, shares, buy_price):
    table = _get_table()
    existing = table.get_item(Key={"symbol": symbol}).get("Item")
    if not existing and len(list_holdings()) >= MAX_HOLDINGS:
        raise BadRequest(f"Portfolio is limited to {MAX_HOLDINGS} holdings")
    table.put_item(Item={
        "symbol": symbol,
        "shares": Decimal(str(shares)),
        "buyPrice": Decimal(str(buy_price)),
        "updatedAt": int(time.time()),
    })


def delete_holding(symbol):
    table = _get_table()
    if not table.get_item(Key={"symbol": symbol}).get("Item"):
        raise NotFound(f"Holding '{symbol}' not found")
    table.delete_item(Key={"symbol": symbol})


# ---------- prices ----------

def _finnhub_symbol(symbol):
    return symbol.replace("-", ".")  # Finnhub writes share classes as BRK.B, not BRK-B


def fetch_price(symbol):
    """Latest price for a symbol, or None if unavailable (never fails the whole page)."""
    now = time.time()
    cached = _price_cache.get(symbol)
    if cached and now - cached[0] < PRICE_CACHE_TTL:
        return cached[1]

    url = f"{PRICE_URL}?symbol={urllib.parse.quote(_finnhub_symbol(symbol))}"
    request = urllib.request.Request(url, headers={
        "X-Finnhub-Token": os.environ.get("FINNHUB_API_KEY", ""),  # header keeps the key out of URLs/logs
        "User-Agent": "stock-portfolio-lambda",
    })
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        price = float(data["c"])  # "c" = current price
    except (urllib.error.URLError, TimeoutError, KeyError, TypeError, ValueError) as exc:
        logger.warning("Price unavailable for %s (%s)", symbol, exc)
        return None

    if price <= 0:  # Finnhub answers unknown symbols with zeros
        logger.warning("No price returned for %s", symbol)
        return None

    _price_cache[symbol] = (now, price)
    return price


def build_portfolio():
    holdings = list_holdings()
    symbols = [h["symbol"] for h in holdings]
    with ThreadPoolExecutor(max_workers=8) as pool:
        prices = dict(zip(symbols, pool.map(fetch_price, symbols)))

    rows = []
    invested = value = 0.0
    unpriced = 0
    for h in holdings:
        symbol = h["symbol"]
        shares = float(h["shares"])
        buy = float(h["buyPrice"])
        price = prices[symbol]
        cost = shares * buy
        row = {
            "symbol": symbol,
            "shares": shares,
            "buyPrice": buy,
            "cost": round(cost, 2),
            "price": price,
            "marketValue": None,
            "gain": None,
            "gainPct": None,
            "weightPct": None,
        }
        if price is None:
            unpriced += 1
        else:
            mv = shares * price
            row["marketValue"] = round(mv, 2)
            row["gain"] = round(mv - cost, 2)
            row["gainPct"] = round((mv - cost) / cost * 100, 2) if cost else None
            invested += cost
            value += mv
        rows.append(row)

    for row in rows:
        if row["marketValue"] is not None and value:
            row["weightPct"] = round(row["marketValue"] / value * 100, 1)

    gain = value - invested
    return {
        "holdings": rows,
        "totals": {
            "invested": round(invested, 2),
            "marketValue": round(value, 2),
            "gain": round(gain, 2),
            "gainPct": round(gain / invested * 100, 2) if invested else None,
            "holdingCount": len(rows),
            "unpricedCount": unpriced,
        },
        "updatedAt": int(time.time()),
    }


# ---------- request helpers ----------

def _check_admin(event):
    supplied = (event.get("headers") or {}).get("x-admin-token", "")
    expected = os.environ["ADMIN_TOKEN"]
    if not hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8")):
        raise Unauthorized("Invalid or missing admin token")


def _json_body(event):
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode("utf-8")
    try:
        data = json.loads(body)
    except json.JSONDecodeError as exc:
        raise BadRequest("Body must be valid JSON") from exc
    if not isinstance(data, dict):
        raise BadRequest("Body must be a JSON object")
    return data


def _positive_number(data, field, maximum):
    try:
        value = float(data[field])
    except (KeyError, TypeError, ValueError) as exc:
        raise BadRequest(f"'{field}' must be a number") from exc
    if not math.isfinite(value) or value <= 0 or value > maximum:
        raise BadRequest(f"'{field}' must be greater than 0 and at most {maximum:g}")
    return value


def parse_holding(data):
    symbol = str(data.get("symbol", "")).strip().upper()
    if not SYMBOL_RE.match(symbol):
        raise BadRequest("'symbol' must be 1-10 characters: letters, digits, '.' or '-'")
    shares = _positive_number(data, "shares", 1e9)
    buy_price = _positive_number(data, "buyPrice", 1e7)
    return symbol, shares, buy_price


def _json_response(status, body):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": json.dumps(body),
    }


def _html_response():
    global _html_cache
    if _html_cache is None:
        path = os.path.join(os.path.dirname(__file__), "dashboard.html")
        with open(path, "r", encoding="utf-8") as f:
            _html_cache = f.read()
    return {
        "statusCode": 200,
        "headers": {
            "Content-Type": "text/html; charset=utf-8",
            "X-Content-Type-Options": "nosniff",
        },
        "body": _html_cache,
    }


# ---------- entry point ----------

def lambda_handler(event, context):
    http = event.get("requestContext", {}).get("http", {})
    method = http.get("method", "GET")
    path = event.get("rawPath", "/")

    logger.info("Request: %s %s", method, path)

    try:
        if path == "/" and method == "GET":
            return _html_response()

        if path == "/api/portfolio" and method == "GET":
            return _json_response(200, build_portfolio())

        if path == "/api/session" and method == "GET":
            _check_admin(event)
            return _json_response(200, {"admin": True})

        if path == "/api/holdings" and method == "POST":
            _check_admin(event)
            symbol, shares, buy_price = parse_holding(_json_body(event))
            put_holding(symbol, shares, buy_price)
            return _json_response(200, {"saved": symbol})

        if path.startswith("/api/holdings/") and method == "DELETE":
            _check_admin(event)
            symbol = urllib.parse.unquote(path[len("/api/holdings/"):]).strip().upper()
            if not SYMBOL_RE.match(symbol):
                raise BadRequest("Invalid symbol")
            delete_holding(symbol)
            return _json_response(200, {"deleted": symbol})

        known = path in ("/", "/api/portfolio", "/api/session", "/api/holdings") \
            or path.startswith("/api/holdings/")
        if known:
            return _json_response(405, {"error": "Method not allowed"})
        return _json_response(404, {"error": "Not found"})

    except BadRequest as exc:
        return _json_response(400, {"error": str(exc)})
    except Unauthorized as exc:
        return _json_response(401, {"error": str(exc)})
    except NotFound as exc:
        return _json_response(404, {"error": str(exc)})
    # Anything unexpected is deliberately NOT caught: the invocation fails
    # visibly (and is logged/alarmable) instead of being masked as success.
