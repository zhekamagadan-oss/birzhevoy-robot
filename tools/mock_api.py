"""Локальный мок BCS Trade API для прогона сценариев без реального счёта.

Запуск:  python tools/mock_api.py --port 8097
Приложение:  BIRZHEVOY_API_BASE=http://127.0.0.1:8097 BIRZHEVOY_DISABLE_WS=1 ./birzhevoy-robot

Мок повторяет контракт из SPEC §2: тот же набор полей заявки, те же коды статусов,
та же двойная структура портфеля (T0/T1/T2 и depoLimit/depoLimitAcquisition).
Счётчики запросов видны в /mock/stats — по ним проверяется бюджет «1 запрос в 2 с».
"""

from __future__ import annotations

import argparse
import json
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ALLOWED_ORDER_FIELDS = {"clientOrderId", "side", "orderType", "orderQuantity",
                        "ticker", "classCode", "price"}

STATUS_CANCELLED = "1"
STATUS_FILLED = "2"
STATUS_ACTIVE = "3"


class MockState:
    """Состояние «счёта» и «биржи» в памяти мока."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.cash = {"RUB": 118540.0}
        self.holdings = {
            "SBER": {"quantity": 50, "ratioQuantity": 10, "price": 300.0},
            "GAZP": {"quantity": 100, "ratioQuantity": 10, "price": 130.0},
        }
        self.quotes = {
            "SBER": {"last": 300.0, "bid": 299.8, "offer": 300.2},
            "GAZP": {"last": 130.0, "bid": 129.9, "offer": 130.1},
            "LKOH": {"last": 6400.0, "bid": 6398.0, "offer": 6402.0},
        }
        self.orders: dict[str, dict] = {}
        self.counter = {"quotes": 0, "portfolio": 0, "orders": 0, "trades_created": 0}
        self.tradable = True          # токен «только чтение» → False
        self.reject_next: str = ""    # текст отказа для следующей заявки
        self.reject_status_next = False  # следующая заявка «принимается», но с отменой
        self.fill_next = True         # следующая заявка исполняется сразу
        # подменить тело ответа на заявку (проверка Р-04); None — отвечать как обычно
        self.status_next: dict | None = None

    # --- портфель ---------------------------------------------------------
    def portfolio(self) -> list[dict]:
        rows: list[dict] = []
        for currency, value in self.cash.items():
            # одна и та же сумма приходит строками T0/T1/T2 — приложение не должно суммировать
            for kind in ("T0", "T1", "T2"):
                rows.append({"type": "moneyLimit", "currency": currency,
                             "quantity": {"type": kind, "value": value}})
        for ticker, item in self.holdings.items():
            quantity = item["quantity"]
            value = quantity * item["price"]
            for row_type in ("depoLimit", "depoLimitAcquisition"):
                rows.append({
                    "type": row_type,
                    "ticker": ticker,
                    "classCode": "TQBR",
                    "quantity": quantity,
                    "ratioQuantity": item["ratioQuantity"],
                    "balancePrice": item["price"],
                    "currentPrice": item["price"],
                    "currentValueRub": value,
                    "balanceValueRub": value,
                })
        return rows

    def limits(self) -> dict:
        free = self.cash["RUB"]
        return {"data": {"moneyLimits": [
            {"currency": "RUB", "currentBalance": free, "free": free, "locked": 0.0}]}}

    # --- заявки -----------------------------------------------------------
    def place(self, body: dict) -> tuple[int, dict]:
        if not self.tradable:
            return 403, {"message": "Токен только для чтения: торговля запрещена"}
        extra = set(body) - ALLOWED_ORDER_FIELDS
        if extra:
            return 422, {"errors": [{"field": sorted(extra)[0],
                                     "message": "поле не документировано"}]}
        missing = [f for f in ("clientOrderId", "side", "orderType", "orderQuantity",
                               "ticker", "classCode") if not body.get(f)]
        if missing:
            return 422, {"errors": [{"field": missing[0], "message": "обязательное поле"}]}
        if body["orderType"] == "2" and not body.get("price"):
            return 422, {"errors": [{"field": "price", "message": "нужна цена лимитной заявки"}]}
        if self.reject_status_next:
            self.reject_status_next = False
            order = {"clientOrderId": body["clientOrderId"], "ticker": body["ticker"].upper(),
                     "classCode": body["classCode"], "side": body["side"],
                     "orderType": body["orderType"], "orderQuantity": int(body["orderQuantity"]),
                     "filledQuantity": 0, "price": body.get("price") or 0,
                     "status": STATUS_CANCELLED,
                     "createdAt": datetime.now().isoformat(timespec="seconds")}
            self.orders[order["clientOrderId"]] = order
            return 200, {"clientOrderId": order["clientOrderId"], "status": STATUS_CANCELLED}
        if self.reject_next:
            text, self.reject_next = self.reject_next, ""
            return 422, {"message": text}

        ticker = body["ticker"].upper()
        quantity = int(body["orderQuantity"])
        price = float(self.quotes.get(ticker, {}).get("last") or body.get("price") or 0)
        order = {
            "clientOrderId": body["clientOrderId"],
            "ticker": ticker,
            "classCode": body["classCode"],
            "side": body["side"],
            "orderType": body["orderType"],
            "orderQuantity": quantity,
            "filledQuantity": quantity if self.fill_next else 0,
            "averagePrice": price if self.fill_next else 0,
            "price": body.get("price") or price,
            "status": STATUS_FILLED if self.fill_next else STATUS_ACTIVE,
            "createdAt": datetime.now().isoformat(timespec="seconds"),
        }
        if self.status_next is not None:
            payload = dict(self.status_next)
            payload.setdefault("clientOrderId", order["clientOrderId"])
            with self.lock:
                if payload.get("status") in (2, "2", 11, "11") or payload.get("filledQuantity"):
                    self.apply_to_account(order)
                self.orders[order["clientOrderId"]] = order
            return 200, payload
        with self.lock:
            self.orders[order["clientOrderId"]] = order
            self.counter["trades_created"] += 1
            self.apply_to_account(order)
        return 200, {"clientOrderId": order["clientOrderId"], "status": order["status"]}

    def apply_to_account(self, order: dict) -> None:
        filled = order["filledQuantity"]
        if not filled:
            return
        ticker, price = order["ticker"], order["averagePrice"]
        position = self.holdings.setdefault(ticker, {"quantity": 0, "ratioQuantity": 10,
                                                     "price": price})
        if order["side"] == "1":
            self.cash["RUB"] -= filled * price
            position["quantity"] += filled
        else:
            self.cash["RUB"] += filled * price
            position["quantity"] -= filled
        position["price"] = price
        if position["quantity"] <= 0:
            self.holdings.pop(ticker, None)

    def order_status(self, client_order_id: str) -> dict | None:
        return self.orders.get(client_order_id)


STATE = MockState()


def mock_reset() -> None:
    """Сбросить «счёт» и «биржу» (используется тестами и кнопкой демо-режима)."""
    global STATE
    STATE = MockState()


class Handler(BaseHTTPRequestHandler):
    server_version = "MockBcs/2.0"

    def log_message(self, *args) -> None:   # тихий лог: не мешает выводу приложения
        pass

    # --- утилиты ----------------------------------------------------------
    def _send(self, code: int, payload: object) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return {}

    def _path(self) -> tuple[str, dict]:
        parsed = urlparse(self.path)
        return parsed.path, {k: v[0] for k, v in parse_qs(parsed.query).items()}

    # --- маршруты ---------------------------------------------------------
    def do_GET(self) -> None:
        path, query = self._path()
        if path.endswith("/portfolio"):
            STATE.counter["portfolio"] += 1
            return self._send(200, STATE.portfolio())
        if path.endswith("/limits"):
            return self._send(200, STATE.limits())
        if path.endswith("/orders"):
            STATE.counter["orders"] += 1
            if query.get("orderId"):
                order = STATE.order_status(query["orderId"])
                return self._send(200, {"orders": [order] if order else []})
            return self._send(200, {"orders": list(STATE.orders.values())})
        if path.endswith("/order-book"):
            ticker = query.get("ticker", "SBER").upper()
            last = STATE.quotes.get(ticker, {}).get("last", 100.0)
            bids = [{"price": last - 0.1 * i, "quantity": 100} for i in range(1, 21)]
            asks = [{"price": last + 0.1 * i, "quantity": 100} for i in range(1, 21)]
            return self._send(200, {"bids": bids, "asks": asks})
        if path.endswith("/candles-chart"):
            ticker = query.get("ticker", "SBER").upper()
            last = STATE.quotes.get(ticker, {}).get("last", 100.0)
            candles = []
            base = datetime(2025, 1, 1, 10, 0)
            for i in range(60):
                # пила вокруг текущей цены: видно и рост, и падение
                drift = (i - 30) * 0.4 + (3.0 if i % 7 < 3 else -3.0)
                price = last + drift
                candles.append({
                    "time": (base + timedelta(minutes=5 * i)).isoformat(),
                    "open": round(price - 1.2, 2), "close": round(price + 0.8, 2),
                    "high": round(price + 2.0, 2), "low": round(price - 2.0, 2),
                    "volume": 1000 + i * 15})
            return self._send(200, candles)
        if path.startswith("/mock/stats"):
            return self._send(200, {"counter": STATE.counter, "orders": len(STATE.orders),
                                    "tradable": STATE.tradable})
        return self._send(404, {"message": f"нет маршрута GET {path}"})

    def do_POST(self) -> None:
        path, query = self._path()
        body = self._body()
        if path.endswith("/token") or path.endswith("/protocol/openid-connect/token"):
            return self._send(200, {"access_token": "mock-access-token", "expires_in": 86400})
        if path.endswith("/portfolio/token"):
            return self._send(200, {"access_token": "mock-access-token", "expires_in": 86400})
        if path.endswith("/orders/sync"):
            code, payload = STATE.place(body)
            return self._send(code, payload)
        if path.endswith("/orders"):
            code, payload = STATE.place(body)
            # асинхронный путь: тело заявки без деталей, статус — отдельным запросом
            return self._send(code, {"clientOrderId": body.get("clientOrderId", "")}
                              if code == 200 else payload)
        if path.endswith("/orders/cancel"):
            order = STATE.order_status(body.get("clientOrderId", ""))
            if order is None:
                return self._send(404, {"message": "заявка не найдена"})
            order["status"] = STATUS_CANCELLED
            return self._send(200, order)
        if path.endswith("/quotes"):
            STATE.counter["quotes"] += 1
            items = []
            for item in body.get("instruments", []) or [{}]:
                ticker = str(item.get("ticker", "")).upper()
                quote = STATE.quotes.get(ticker)
                if quote:
                    items.append({"ticker": ticker, "classCode": item.get("classCode", "TQBR"),
                                  "last": quote["last"], "bid": quote["bid"],
                                  "offer": quote["offer"], "open": quote["last"],
                                  "close": quote["last"], "high": quote["last"] * 1.01,
                                  "low": quote["last"] * 0.99, "change": 0.0,
                                  "changeRate": 0.0})
            return self._send(200, {"quotes": items})
        if path.endswith("/last-trades"):
            ticker = str(body.get("ticker", "")).upper()
            last = STATE.quotes.get(ticker, {}).get("last", 100.0)
            return self._send(200, {"trades": [{"price": last, "quantity": 10, "side": "1",
                                                "time": 1700000000}]})
        if path.endswith("/instruments/by-tickers"):
            tickers = body.get("tickers") or []
            return self._send(200, {"instruments": [
                {"ticker": t.upper(), "classCode": "TQBR", "shortName": t.upper(),
                 "lotSize": 10, "minStep": 0.01} for t in tickers]})
        # управление моком для тестов и демонстрации
        if path.startswith("/mock/reset"):
            mock_reset()
            return self._send(200, {"ok": True})
        if path.startswith("/mock/reject-next"):
            STATE.reject_next = str(body.get("reason") or "заявка отклонена брокером")
            return self._send(200, {"ok": True})
        if path.startswith("/mock/fill-next"):
            STATE.fill_next = bool(body.get("fill", True))
            return self._send(200, {"ok": True})
        if path.startswith("/mock/quote"):
            # двигаем цену извне: так проверяются стоп/тейк на живом окне
            ticker = str(body.get("ticker") or "SBER").upper()
            value = float(body.get("last") or 0)
            if value <= 0:
                return self._send(400, {"message": "нужна цена больше нуля"})
            item = STATE.quotes.setdefault(ticker, {"last": value, "bid": value, "offer": value})
            item.update({"last": value, "bid": value - 0.2, "offer": value + 0.2})
            return self._send(200, {"ticker": ticker, "last": value})
        if path.startswith("/mock/readonly"):
            STATE.tradable = not bool(body.get("readonly", True))
            return self._send(200, {"tradable": STATE.tradable})
        return self._send(404, {"message": f"нет маршрута POST {path}"})


def main() -> None:
    parser = argparse.ArgumentParser(description="Мок BCS Trade API")
    parser.add_argument("--port", type=int, default=8097)
    args = parser.parse_args()
    server = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    print(f"Мок BCS API: http://127.0.0.1:{args.port}  (статистика: /mock/stats)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
