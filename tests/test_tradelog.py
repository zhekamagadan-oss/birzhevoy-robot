"""ТЗ Р-11…Р-13, Р-27: журнал обмена, маскирование токенов, самодиагностика."""

from __future__ import annotations

import pathlib
import tempfile
from unittest import TestCase

from birzhevoy_robot.tradelog import MAX_BYTES, TradeLog, mask


class TestMask(TestCase):
    def test_bearer_token_is_hidden(self) -> None:
        text = mask('{"Authorization": "Bearer eyJhbGciOiJIUzI1NiJ9.payload.signature"}')
        self.assertNotIn("eyJhbGciOiJIUzI1NiJ9", text)
        self.assertIn("***", text)

    def test_refresh_and_access_tokens_are_hidden(self) -> None:
        text = mask('{"refresh_token": "secret-value", "access_token": "other-secret"}')
        self.assertNotIn("secret-value", text)
        self.assertNotIn("other-secret", text)

    def test_plain_text_survives(self) -> None:
        self.assertEqual(mask("HTTP 422 orderId REQUIRED_FIELD"), "HTTP 422 orderId REQUIRED_FIELD")


class TestTradeLog(TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = pathlib.Path(self.tmp.name) / "trade.log"
        self.log = TradeLog(self.path)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_order_body_is_written(self) -> None:
        """Р-13: тело заявки видно в логе целиком — по нему ловится лишнее поле."""
        self.log.order({"clientOrderId": "abc", "side": "2", "orderType": "1",
                        "orderQuantity": 1, "ticker": "SBER", "classCode": "TQBR"})
        text = self.path.read_text(encoding="utf-8")
        self.assertIn("ORDER_BODY", text)
        self.assertIn('"orderQuantity": 1', text)

    def test_response_and_problem_are_written(self) -> None:
        self.log.response("POST", "https://be.broker.ru/orders/sync", 422,
                          {"message": "orderId REQUIRED_FIELD"})
        self.log.problem("POST /orders/sync: HTTP 422")
        lines = self.path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("REQUIRED_FIELD", lines[0])
        self.assertIn("PROBLEM", lines[1])

    def test_token_never_reaches_file(self) -> None:
        """Р-27: даже если токен попал в тело запроса, в файле его нет."""
        self.log.request("POST", "https://be.broker.ru/token",
                         body={"refresh_token": "super-secret-token", "grant_type": "refresh_token"})
        self.assertNotIn("super-secret-token", self.path.read_text(encoding="utf-8"))

    def test_rotation_keeps_file_bounded(self) -> None:
        self.path.write_text("x" * (MAX_BYTES + 10), encoding="utf-8")
        self.log.problem("после ротации")
        self.assertTrue(self.path.with_suffix(".log.1").exists())
        self.assertLess(self.path.stat().st_size, MAX_BYTES)

    def test_write_never_raises_on_bad_path(self) -> None:
        broken = TradeLog(pathlib.Path("/proc/denied/trade.log"))
        broken.problem("не должно упасть")     # запись просто не произойдёт

    def test_disabled_log_is_noop(self) -> None:
        silent = TradeLog(None)
        silent.problem("ничего")
        self.assertEqual(silent.tail(), [])
