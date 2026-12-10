import unittest
from decimal import Decimal

import requests

from birzhevoy_robot.bcs_api import BcsClient, BcsError
from birzhevoy_robot.domain import Instrument, OrderDraft, OrderType, Side


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, order_status=200, network_error=False):
        self.headers = {}
        self.order_status = order_status
        self.network_error = network_error
        self.calls = []
        self.order_payload = None

    def post(self, url, data=None, timeout=None):
        self.calls.append(("AUTH", url, data))
        return FakeResponse({"access_token": "not-a-real-token", "expires_in": 3600})

    def request(self, method, url, params=None, json=None, headers=None, timeout=None):
        self.calls.append((method, url, params, json, headers))
        if method == "POST" and url.endswith("/orders/sync"):
            self.order_payload = json
            if self.network_error:
                raise requests.Timeout("network timeout")
            if self.order_status >= 400:
                return FakeResponse(
                    {"message": "orderId REQUIRED_FIELD"}, self.order_status
                )
            return FakeResponse(
                {
                    "clientOrderId": json["clientOrderId"],
                    "ticker": json["ticker"],
                    "side": json["side"],
                    "orderQuantity": json["orderQuantity"],
                    "filledQuantity": 0,
                    "price": json.get("price", 0),
                    "status": "3",
                }
            )
        if method == "POST" and url.endswith("/orders"):
            return FakeResponse(
                {
                    "clientOrderId": json["clientOrderId"],
                    "ticker": json["ticker"],
                    "side": json["side"],
                    "orderQuantity": json["orderQuantity"],
                    "status": "3",
                }
            )
        if method == "GET" and url.endswith("/orders"):
            return FakeResponse([])
        return FakeResponse({})

    def close(self):
        pass


class BcsOrderContractTests(unittest.TestCase):
    def setUp(self):
        self.instrument = Instrument(
            "SBER", "Сбербанк", lot_size=10, tick_size=Decimal("0.01")
        )

    def test_limit_payload_uses_shares_and_no_legacy_order_id(self):
        session = FakeSession()
        client = BcsClient("refresh-token", session=session)
        draft = OrderDraft(
            "SBER",
            Side.BUY,
            OrderType.LIMIT,
            2,
            Decimal("286.40"),
            client_order_id="client-123",
        )
        report = client.place_order(draft, self.instrument)
        self.assertEqual(report.quantity, 20)
        self.assertEqual(report.raw_status, "3")
        payload = session.order_payload
        self.assertEqual(payload["clientOrderId"], "client-123")
        self.assertEqual(payload["orderQuantity"], 20)
        self.assertEqual(payload["side"], "1")
        self.assertEqual(payload["orderType"], "2")
        self.assertEqual(payload["price"], 286.4)
        self.assertNotIn("orderId", payload)
        self.assertEqual(
            set(payload),
            {
                "clientOrderId",
                "side",
                "orderType",
                "orderQuantity",
                "ticker",
                "classCode",
                "price",
            },
        )

    def test_market_payload_does_not_send_price(self):
        session = FakeSession()
        client = BcsClient("refresh-token", session=session)
        draft = OrderDraft(
            "SBER", Side.SELL, OrderType.MARKET, 1, client_order_id="client-456"
        )
        client.place_order(draft, self.instrument)
        payload = session.order_payload
        self.assertEqual(payload["side"], "2")
        self.assertEqual(payload["orderType"], "1")
        self.assertEqual(payload["orderQuantity"], 10)
        self.assertNotIn("price", payload)

    def test_422_is_not_retried_or_sent_to_alternate_order_endpoint(self):
        session = FakeSession(order_status=422)
        client = BcsClient("refresh-token", session=session)
        draft = OrderDraft(
            "SBER",
            Side.BUY,
            OrderType.LIMIT,
            1,
            Decimal("286.40"),
            client_order_id="client-422",
        )
        with self.assertRaises(BcsError) as context:
            client.place_order(draft, self.instrument)
        self.assertEqual(context.exception.status, 422)
        self.assertIn("orderId REQUIRED_FIELD", str(context.exception))
        order_posts = [
            call
            for call in session.calls
            if call[0] == "POST" and call[1].endswith("/orders/sync")
        ]
        self.assertEqual(len(order_posts), 1)
        self.assertFalse(
            any(
                call[0] == "POST" and call[1].endswith("/orders")
                for call in session.calls
            )
        )

    def test_401_trading_post_is_not_retried_after_token_refresh(self):
        session = FakeSession(order_status=401)
        client = BcsClient("refresh-token", session=session)
        draft = OrderDraft(
            "SBER",
            Side.BUY,
            OrderType.LIMIT,
            1,
            Decimal("286.40"),
            client_order_id="client-401",
        )
        with self.assertRaises(BcsError) as context:
            client.place_order(draft, self.instrument)
        self.assertEqual(context.exception.status, 401)
        sync_posts = [
            call
            for call in session.calls
            if call[0] == "POST" and call[1].endswith("/orders/sync")
        ]
        self.assertEqual(len(sync_posts), 1)

    def test_missing_sync_route_uses_async_endpoint_but_422_does_not(self):
        session = FakeSession(order_status=404)
        client = BcsClient("refresh-token", session=session)
        draft = OrderDraft(
            "SBER",
            Side.BUY,
            OrderType.LIMIT,
            1,
            Decimal("286.40"),
            client_order_id="client-async",
        )
        report = client.place_order(draft, self.instrument)
        self.assertEqual(report.state.value, "В стакане")
        self.assertTrue(
            any(
                call[1].endswith("/orders/sync")
                for call in session.calls
                if call[0] == "POST"
            )
        )
        self.assertTrue(
            any(
                call[1].endswith("/orders")
                for call in session.calls
                if call[0] == "POST"
            )
        )

    def test_uncertain_network_result_is_queried_but_post_is_not_repeated(self):
        session = FakeSession(network_error=True)
        client = BcsClient("refresh-token", session=session)
        draft = OrderDraft(
            "SBER", Side.BUY, OrderType.MARKET, 1, client_order_id="client-unknown"
        )
        with self.assertRaises(BcsError) as context:
            client.place_order(draft, self.instrument)
        self.assertTrue(context.exception.uncertain)
        self.assertIn("Не отправляйте её повторно", str(context.exception))
        order_posts = [
            call
            for call in session.calls
            if call[0] == "POST" and call[1].endswith("/orders/sync")
        ]
        self.assertEqual(len(order_posts), 1)
        self.assertTrue(
            any(
                call[0] == "GET" and call[1].endswith("/orders")
                for call in session.calls
            )
        )

    def test_scope_id_is_explicit(self):
        write = BcsClient("refresh", write_access=True, session=FakeSession())
        read = BcsClient("refresh", write_access=False, session=FakeSession())
        write.access_token()
        read.access_token()
        self.assertEqual(write._client_id, "trade-api-write")
        self.assertEqual(read._client_id, "trade-api-read")
        self.assertIn("trade-api-write", write._session.calls[0][2]["client_id"])
        self.assertIn("trade-api-read", read._session.calls[0][2]["client_id"])


if __name__ == "__main__":
    unittest.main()
