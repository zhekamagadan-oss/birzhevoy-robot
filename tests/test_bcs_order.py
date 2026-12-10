"""Тело заявки и её отправка: спецификация §2.2."""

from __future__ import annotations

import unittest

from birzhevoy_robot.bcs import BcsClient, BcsError, OrderBodyError, build_order_body
from birzhevoy_robot.bcs.orders import ALLOWED_FIELDS, validate_body
from birzhevoy_robot.core import Direction


class TestOrderBody(unittest.TestCase):
    def test_market_body_has_exactly_documented_fields(self):
        body = build_order_body(direction=Direction.SELL, ticker="sber", class_code="TQBR",
                                quantity=10, limit=False)
        self.assertEqual(set(body), set(ALLOWED_FIELDS) - {"price"})
        self.assertEqual(body["side"], "2")
        self.assertEqual(body["orderType"], "1")
        self.assertEqual(body["orderQuantity"], 10)
        self.assertEqual(body["ticker"], "SBER")
        self.assertNotIn("orderId", body)      # это поле и давало 422 REQUIRED_FIELD

    def test_limit_body_has_price(self):
        body = build_order_body(direction=Direction.BUY, ticker="SBER", class_code="TQBR",
                                quantity=1, limit=True, price=300.123456789)
        self.assertEqual(body["orderType"], "2")
        self.assertAlmostEqual(body["price"], 300.12345679, places=8)

    def test_limit_without_price_fails(self):
        with self.assertRaises(OrderBodyError):
            build_order_body(direction=Direction.BUY, ticker="SBER", class_code="TQBR",
                             quantity=1, limit=True, price=0)

    def test_quantity_and_ticker_are_validated(self):
        with self.assertRaises(OrderBodyError):
            build_order_body(direction=Direction.BUY, ticker="", class_code="TQBR",
                             quantity=1, limit=False)
        with self.assertRaises(OrderBodyError):
            build_order_body(direction=Direction.BUY, ticker="SBER", class_code="",
                             quantity=1, limit=False)
        with self.assertRaises(OrderBodyError):
            build_order_body(direction=Direction.BUY, ticker="SBER", class_code="TQBR",
                             quantity=0, limit=False)

    def test_validate_body_catches_extra_fields(self):
        body = build_order_body(direction=Direction.BUY, ticker="SBER", class_code="TQBR",
                                quantity=1, limit=False)
        body["orderId"] = "лишнее"
        with self.assertRaises(OrderBodyError):
            validate_body(body)

    def test_client_order_id_is_uuid_like(self):
        body = build_order_body(direction=Direction.BUY, ticker="SBER", class_code="TQBR",
                                quantity=1, limit=False)
        parts = body["clientOrderId"].split("-")
        self.assertEqual(len(parts), 5)
        self.assertEqual(len(parts[0]), 8)


class FakeClient(BcsClient):
    """Клиент без сети: подменяем request, чтобы проверить логику отправки."""

    def __init__(self, responses):
        super().__init__()
        self.responses = responses
        self.calls = []

    def request(self, method, url, *, params=None, body=None, retries=1, auth=True):
        self.calls.append((method, url, body, params))
        # ключ — метод и последний сегмент пути: POST /orders и GET /orders не путаются
        handler = self.responses.get((method, url.rsplit("/", 1)[-1]))
        if handler is None:
            handler = self.responses.get(url.rsplit("/", 1)[-1])
        if handler is None:
            raise BcsError(f"нет ответа для {url}", status=404)
        if isinstance(handler, Exception):
            raise handler
        if callable(handler):
            return handler(body or params or {})
        return handler


class TestPlaceOrder(unittest.TestCase):
    def test_sync_success(self):
        def sync(body):
            return {"clientOrderId": body["clientOrderId"], "status": "3"}

        client = FakeClient({("POST", "sync"): sync})
        report = client.place_order(direction=Direction.BUY, ticker="SBER", class_code="TQBR",
                                    quantity=1, limit=False)
        self.assertEqual(report.status, "3")
        self.assertEqual(len(client.calls), 1)

    def test_falls_back_to_async_when_sync_rejects_body(self):
        def status_lookup(query):
            # GET /orders?orderIdType=1&orderId=... отвечает заявкой по clientOrderId
            return {"clientOrderId": query.get("orderId"), "status": "2",
                    "filledQuantity": 1, "averagePrice": 300.0}

        def async_create(body):
            # асинхронный метод отвечает только идентификатором — статус добираем опросом
            return {"clientOrderId": body["clientOrderId"]}

        client = FakeClient({("POST", "sync"): BcsError(
                                 "Брокер отклонил заявку: HTTP 422", status=422,
                                 payload={"errors": [{"field": "orderId",
                                                      "message": "REQUIRED_FIELD"}]}),
                             ("POST", "orders"): async_create,
                             ("GET", "orders"): status_lookup})
        report = client.place_order(direction=Direction.SELL, ticker="SBER", class_code="TQBR",
                                    quantity=10, limit=True, price=300.0)
        self.assertEqual(report.status, "2")
        self.assertTrue(client.last_sync_error)
        # падение на /sync не должно пробрасываться наверх
        urls = [call[1] for call in client.calls]
        self.assertTrue(urls[0].endswith("/orders/sync"))
        self.assertIn("/orders", urls[1])

    def test_auth_errors_are_not_hidden(self):
        client = FakeClient({("POST", "sync"): BcsError("нет прав", status=403)})
        with self.assertRaises(BcsError) as ctx:
            client.place_order(direction=Direction.BUY, ticker="SBER", class_code="TQBR",
                               quantity=1, limit=False)
        self.assertEqual(ctx.exception.status, 403)


if __name__ == "__main__":
    unittest.main()
