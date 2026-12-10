#!/usr/bin/env python3
"""Локальный демо-сервер BCS Trade API — для проверки работы интерфейса без счёта.

Повторяет формат ответов настоящего API (по документации trade-api.bcs.ru):
авторизация, портфель, лимиты, справочник, свечи, стакан, котировки, лента,
создание/отмена/список заявок. Данные генерируются случайным блужданием.

Запуск:
    python3 tools/mock_api.py --port 8099
Клиент:
    BIRZHEVOY_API_BASE=http://127.0.0.1:8099 BIRZHEVOY_DISABLE_WS=1 python3 run.py
Токен в демо-режиме принимается любой непустой.
"""

from __future__ import annotations

import argparse
import json
import random
import threading
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

MSK = timezone(timedelta(hours=3))

TICKERS = [
    ("SBER", "Сбербанк", 10, 312.5),
    ("GAZP", "Газпром", 10, 132.6),
    ("LKOH", "Лукойл", 1, 7150.0),
    ("GMKN", "ГМК Норникель", 1, 121.4),
    ("ROSN", "Роснефть", 1, 628.5),
    ("NVTK", "Новатэк", 1, 1102.0),
    ("TATN", "Татнефть", 1, 642.9),
    ("MTSS", "МТС", 10, 268.3),
    ("MGNT", "Магнит", 1, 5240.0),
    ("VTBR", "ВТБ", 1, 96.4),
    ("ALRS", "Алроса", 10, 62.1),
    ("SNGS", "Сургутнефтегаз ап", 10, 58.7),
    ("PLZL", "Полюс", 1, 12480.0),
    ("YDEX", "Яндекс", 1, 4125.0),
    ("MOEX", "Московская биржа", 10, 231.5),
    ("AFLT", "Аэрофлот", 10, 68.9),
    ("FEES", "Россети", 1000, 0.328),
    ("CHMF", "Северсталь", 1, 1245.0),
    ("NLMK", "НЛМК", 10, 148.2),
    ("MAGN", "ММК", 1, 41.6),
]

STATE_LOCK = threading.RLock()
PRICES = {t[0]: t[3] for t in TICKERS}
META = {t[0]: {"name": t[1], "lotSize": t[2]} for t in TICKERS}
ORDERS: dict[str, dict] = {}
TRADES: list[dict] = []


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def tick() -> None:
    with STATE_LOCK:
        for ticker in PRICES:
            if ticker == "FEES":
                continue
            step = max(PRICES[ticker] * 0.0004, 0.01)
            PRICES[ticker] = round(max(0.01, PRICES[ticker] + random.uniform(-step, step) * 3), 4)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # тише в консоли
        if "--verbose" in _ARGS:
            super().log_message(fmt, *args)

    # --- helpers -----------------------------------------------------------
    def _send(self, payload, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except ValueError:
            return {}

    def _authorized(self) -> bool:
        auth = self.headers.get("Authorization") or ""
        if auth.startswith("Bearer ") and len(auth) > 8:
            return True
        self._send({"type": "UNAUTHORIZED", "message": "no bearer"}, 401)
        return False

    # --- routing -----------------------------------------------------------
    def do_POST(self):  # noqa: N802
        path = urlparse(self.path).path
        query = parse_qs(urlparse(self.path).query)
        if path.endswith("/protocol/openid-connect/token"):
            body = self._body()
            if not body.get("refresh_token") and not self.rfile:
                pass
            self._send({
                "access_token": "mock-" + uuid.uuid4().hex,
                "expires_in": 86400,
                "refresh_expires_in": 7776000,
                "refresh_token": body.get("refresh_token", ""),
                "token_type": "bearer",
                "scope": "trade-api-write",
            })
            return
        if not self._authorized():
            return
        tick()
        if path.endswith("/v1/quotes"):
            instruments = self._body().get("instruments") or []
            self._send([self._quote(i.get("ticker")) for i in instruments])
        elif path.endswith("/v1/last-trades"):
            body = self._body()
            self._send(self._trades(body.get("ticker")))
        elif path.endswith("/instruments/by-tickers"):
            body = self._body()
            size = int((query.get("size") or ["10"])[0])
            tickers = body.get("tickers") or []
            self._send({"instruments": [self._instrument(t) for t in tickers][:size]})
        elif path.endswith("/orders/sync"):
            # документированное тело: clientOrderId/side/orderType/orderQuantity/ticker/classCode/price
            self._create_order(self._body())
        elif "/operations/api/v1/orders" in path:
            # асинхронное создание: отвечает только clientOrderId + status
            self._create_order(self._body(), compact=True)
        elif path.endswith("/orders/cancel"):
            self._cancel_order(self._body().get("clientOrderId"))
        else:
            self._send({"type": "NOT_FOUND", "message": path}, 404)

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        path, query = parsed.path, parse_qs(parsed.query)
        if not self._authorized():
            return
        tick()
        if "portfolio/api/v1/portfolio" in path:
            self._send(self._portfolio())
        elif "limit/api/v1/limits" in path:
            # как в БКС: деньги приходят и в portfolio (moneyLimit/moneyLimitAcquisition), и здесь
            self._send({"data": {"moneyLimits": [
                {"currencyCode": "RUB", "exchange": "MOEX", "currentBalance": 128540.0,
                 "free": 118540.0, "locked": 10000.0, "openBalance": 118540.0}
            ]}})
        elif path.endswith("/candles-chart"):
            self._send(self._candles(query))
        elif path.endswith("/order-book"):
            self._send(self._order_book(query))
        elif "operations/api/v1/orders" in path:
            wanted = (query.get("orderId") or [""])[0]
            orders = [self._order_view(o) for o in ORDERS.values()
                      if not wanted or o["clientOrderId"] == wanted]
            self._send({"orders": orders})
        else:
            self._send({"type": "NOT_FOUND", "message": path}, 404)

    # --- data --------------------------------------------------------------
    def _quote(self, ticker: str) -> dict:
        ticker = (ticker or "SBER").upper()
        last = PRICES.get(ticker, 100.0)
        base = next((t[3] for t in TICKERS if t[0] == ticker), last)
        return {
            "ticker": ticker, "classCode": "TQBR", "type": "refresh", "dateTime": now_iso(),
            "securityTradingStatus": 17, "currency": "RUB",
            "bid": round(last * 0.9998, 4), "offer": round(last * 1.0002, 4),
            "last": last, "open": base, "close": base, "high": round(last * 1.01, 4),
            "low": round(last * 0.99, 4), "change": round(last - base, 4),
            "changeRate": round((last - base) / base * 100, 4),
        }

    def _trades(self, ticker: str) -> list[dict]:
        ticker = (ticker or "SBER").upper()
        last = PRICES.get(ticker, 100.0)
        out = []
        for i in range(60):
            out.append({
                "ticker": ticker, "classCode": "TQBR",
                "side": random.choice(["BUY", "SELL"]),
                "price": round(last + random.uniform(-0.3, 0.3), 4),
                "quantity": random.choice([1, 2, 5, 10, 20, 50, 100]),
                "volume": random.choice([300, 600, 1500, 3000]),
                "dateTime": (datetime.now(timezone.utc) - timedelta(seconds=2 * i))
                            .strftime("%Y-%m-%dT%H:%M:%S.000Z"),
            })
        return out

    def _instrument(self, ticker: str) -> dict:
        ticker = ticker.upper()
        meta = META.get(ticker, {"name": ticker, "lotSize": 1})
        return {
            "ticker": ticker, "classCode": "TQBR", "isin": f"RU000MOCK{ticker}",
            "name": meta["name"], "shortName": meta["name"], "type": "STOCK",
            "currency": "RUB", "lotSize": meta["lotSize"], "minStep": 0.01, "stepPrice": 0.01,
        }

    def _candles(self, query: dict) -> dict:
        ticker = (query.get("ticker") or ["SBER"])[0].upper()
        timeframe = (query.get("timeFrame") or ["M5"])[0].upper()
        minutes = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D": 1440}.get(timeframe, 5)
        count = 320 if minutes >= 1440 else 300
        start = datetime.now(MSK) - timedelta(minutes=minutes * count)
        price = PRICES.get(ticker, 100.0) * 0.985
        bars = []
        for i in range(count):
            o = price
            c = o * (1 + random.uniform(-0.004, 0.004))
            h = max(o, c) * (1 + random.uniform(0, 0.003))
            l = min(o, c) * (1 - random.uniform(0, 0.003))
            bars.append({
                "time": (start + timedelta(minutes=minutes * i)).strftime("%Y-%m-%dT%H:%M:%S.000+03:00"),
                "open": round(o, 4), "high": round(h, 4), "low": round(l, 4),
                "close": round(c, 4), "volume": random.randint(2000, 120000),
            })
            price = c
        # подтягиваем последнюю цену к «реальной», чтобы график и котировка совпадали
        if bars:
            diff = PRICES.get(ticker, price) - bars[-1]["close"]
            for bar in bars[-6:]:
                bar["open"] = round(bar["open"] + diff, 4)
                bar["high"] = round(bar["high"] + diff, 4)
                bar["low"] = round(bar["low"] + diff, 4)
                bar["close"] = round(bar["close"] + diff, 4)
        return {"ticker": ticker, "classCode": "TQBR", "timeFrame": timeframe, "bars": bars}

    def _order_book(self, query: dict) -> dict:
        ticker = (query.get("ticker") or ["SBER"])[0].upper()
        depth = int((query.get("depth") or ["20"])[0])
        last = PRICES.get(ticker, 100.0)
        step = 0.01 if last < 100 else 0.02
        bids, asks = [], []
        for i in range(1, depth + 1):
            bids.append({"price": round(last - step * i, 4), "quantity": random.choice([10, 20, 40, 100, 250, 700])})
            asks.append({"price": round(last + step * i, 4), "quantity": random.choice([10, 30, 60, 150, 300, 900])})
        return {
            "ticker": ticker, "classCode": "TQBR", "depth": depth, "dateTime": now_iso(),
            "bidVolume": sum(b["quantity"] for b in bids),
            "askVolume": sum(a["quantity"] for a in asks),
            "bids": bids, "asks": asks,
        }

    def _holdings(self) -> dict[str, int]:
        with STATE_LOCK:
            return {"SBER": 50, "GAZP": 100}

    def _portfolio(self) -> list[dict]:
        """Ответ как у GET /portfolio БКС (проверено по официальной документации).

        · деньги: quantity — объект {type, value}, type = moneyLimit / moneyLimitAcquisition;
          одна и та же сумма приходит двумя строками (T0/T2) — суммировать нельзя;
        · бумаги: quantity — число штук, ratioQuantity — размер лота,
          depoLimit и depoLimitAcquisition — одна и та же позиция.
        """
        money = 128540.0
        out = []
        for itype, term, value in (("moneyLimit", "T0", money),
                                   ("moneyLimitAcquisition", "T2", money)):
            out.append({
                "type": itype, "account": "MOCK-0001", "exchange": "MOEX",
                "ticker": "RUB", "displayName": "Рубль", "currencyCode": "RUB",
                "quantity": {"type": term, "value": value},
                "locked": 10000.0, "currentValueRub": value, "balanceValueRub": value,
            })
        with STATE_LOCK:
            for ticker, qty in (("SBER", 50), ("GAZP", 100)):
                price = PRICES.get(ticker, 100)
                for itype in ("depoLimit", "depoLimitAcquisition"):
                    out.append({
                        "type": itype, "account": "MOCK-0001", "exchange": "MOEX",
                        "ticker": ticker, "displayName": META[ticker]["name"], "currency": "RUB",
                        "quantity": qty, "locked": 0, "balancePrice": price * 0.99,
                        "currentPrice": price, "balanceValueRub": price * qty * 0.99,
                        "currentValueRub": price * qty, "unrealizedPL": price * qty * 0.01,
                        "unrealizedPercentPL": 1.0, "board": "TQBR",
                        "ratioQuantity": META[ticker]["lotSize"],
                    })
        return out

    # --- orders ------------------------------------------------------------
    def _create_order(self, body: dict, compact: bool = False) -> None:
        client_order_id = body.get("clientOrderId") or str(uuid.uuid4())
        ticker = str(body.get("ticker", "")).upper()
        if ticker not in META:
            self._send({"type": "VALIDATION_ERROR", "message": f"unknown ticker {ticker}",
                        "errors": [{"field": "ticker", "message": "инструмент не найден"}]}, 422)
            return
        side = str(body.get("side", "1"))
        order_type = str(body.get("orderType", "1"))
        quantity = int(body.get("orderQuantity") or 1)
        held = self._holdings().get(ticker, 0)
        if side == "2" and quantity > held:
            self._send({"code": "VALIDATION_ERROR",
                        "message": f"недостаточно бумаг {ticker}: на счёте {held} шт",
                        "errors": [{"field": "orderQuantity", "code": "VALIDATION_ERROR",
                                    "message": f"доступно {held} шт"}]}, 422)
            return
        price = float(body.get("price") or PRICES[ticker])
        order = {
            "clientOrderId": client_order_id, "status": "3", "side": side, "orderType": order_type,
            "ticker": ticker, "classCode": "TQBR",
            "orderQuantity": int(body.get("orderQuantity") or 1),
            "filledQuantity": 0, "price": price, "averagePrice": 0.0,
            "createdAt": datetime.now(timezone.utc).isoformat(),
            "updatedAt": datetime.now(timezone.utc).isoformat(),
        }
        with STATE_LOCK:
            ORDERS[client_order_id] = order
            # рыночная — исполняется сразу, лимитная — если цена «пересекает» рынок
            market = PRICES[ticker]
            crosses = (side == "1" and price >= market) or (side == "2" and price <= market)
            if order_type == "1" or crosses:
                order["status"] = "2"
                order["filledQuantity"] = order["orderQuantity"]
                order["averagePrice"] = round(market, 4)
                TRADES.append({
                    "ticker": ticker, "side": side, "price": order["averagePrice"],
                    "quantity": order["orderQuantity"], "dateTime": now_iso(),
                })
        if compact:
            self._send({"clientOrderId": client_order_id, "status": order["status"]}, 200)
        else:
            self._send(self._order_view(order), 200)

    def _cancel_order(self, client_order_id: str) -> None:
        with STATE_LOCK:
            order = ORDERS.get(client_order_id or "")
            if order is None:
                self._send({"type": "NOT_FOUND", "message": "order not found"}, 404)
                return
            if order["status"] == "3":
                order["status"] = "1"
        self._send({"clientOrderId": client_order_id, "status": order.get("status", "3")}, 200)

    @staticmethod
    def _order_view(order: dict) -> dict:
        return dict(order)


_ARGS: list[str] = []


def main() -> None:
    global _ARGS
    parser = argparse.ArgumentParser(description="Демо-сервер BCS Trade API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    _ARGS = [a for a in ("--verbose",) if getattr(args, "verbose")]
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Демо BCS API: http://{args.host}:{args.port}")
    print("Запуск клиента: BIRZHEVOY_API_BASE=http://%s:%d BIRZHEVOY_DISABLE_WS=1 ./birzhevoy-robot"
          % (args.host, args.port))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
