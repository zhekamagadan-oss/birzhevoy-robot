"""Тесты логики без GUI и без сети: unittest, запускаются `python3 -m unittest`."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from birzhevoy_robot import bcs, config  # noqa: E402
from birzhevoy_robot.robot import (  # noqa: E402
    Side, Trade, TradeBook, TradeStatus, levels_from_percent, order_cost, validate_levels,
)
from birzhevoy_robot.storage import Settings, TradeLog  # noqa: E402


class TestParsers(unittest.TestCase):
    def test_parse_candles(self):
        payload = {"bars": [
            {"time": "2026-12-10T10:05:00.000+03:00", "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 10},
            {"time": "2026-12-10T10:00:00.000+03:00", "open": 1, "high": 1.9, "low": 0.6, "close": 1.4, "volume": 9},
        ]}
        candles = bcs._parse_candles(payload)
        self.assertEqual(len(candles), 2)
        self.assertLess(candles[0].time, candles[1].time)   # отсортированы по времени
        self.assertEqual(candles[1].close, 1.5)

    def test_parse_quotes(self):
        payload = [{"ticker": "SBER", "classCode": "TQBR", "bid": 300.1, "offer": 300.2,
                    "last": 300.15, "change": 1.5, "changeRate": 0.5}]
        quotes = bcs.parse_quotes(payload)
        self.assertIn("SBER", quotes)
        self.assertAlmostEqual(quotes["SBER"].mid, 300.15, places=4)

    def test_parse_order_book(self):
        payload = {"ticker": "SBER", "classCode": "TQBR",
                   "bids": [{"price": 10, "quantity": 5}, {"price": 11, "quantity": 1}],
                   "asks": [{"price": 13, "quantity": 2}, {"price": 12, "quantity": 3}]}
        book = bcs.parse_order_book(payload, "SBER", "TQBR")
        self.assertEqual([l.price for l in book.bids], [11, 10])   # биды по убыванию
        self.assertEqual([l.price for l in book.asks], [12, 13])   # аски по возрастанию

    def test_parse_trades(self):
        payload = [{"price": 100, "quantity": 3, "side": "buy", "dateTime": "2026-12-10T10:00:00Z"}]
        trades = bcs.parse_trades(payload)
        self.assertEqual(trades[0].side, "BUY")
        self.assertEqual(trades[0].quantity, 3)

    def test_parse_order_response(self):
        payload = {"data": [{"clientOrderId": "abc", "status": "2", "orderQuantity": 10,
                             "filledQuantity": 10, "averagePrice": 301.5}]}
        report = bcs.parse_order(payload)
        self.assertEqual(report.client_order_id, "abc")
        self.assertEqual(report.filled_quantity, 10)
        self.assertFalse(report.is_active)


class TestRobotLevels(unittest.TestCase):
    def test_validate_buy_levels(self):
        ok, _ = validate_levels(Side.BUY, 100, 98, 104)
        self.assertTrue(ok)
        bad, message = validate_levels(Side.BUY, 100, 101, 104)
        self.assertFalse(bad)
        self.assertIn("стоп-лосс", message)

    def test_validate_sell_levels(self):
        ok, _ = validate_levels(Side.SELL, 100, 102, 96)
        self.assertTrue(ok)
        bad, _ = validate_levels(Side.SELL, 100, 98, 96)
        self.assertFalse(bad)

    def test_percent_levels(self):
        stop, take = levels_from_percent(Side.BUY, 100.0, 2.0, 5.0)
        self.assertAlmostEqual(stop, 98.0)    # покупка: стоп ниже входа
        self.assertAlmostEqual(take, 105.0)   # покупка: тейк выше входа
        stop, take = levels_from_percent(Side.SELL, 100.0, 2.0, 5.0)
        self.assertAlmostEqual(stop, 102.0)   # продажа: стоп выше входа
        self.assertAlmostEqual(take, 95.0)    # продажа: тейк ниже входа

    def test_exit_signals_buy(self):
        book = TradeBook()
        trade = Trade("SBER", "TQBR", Side.BUY, 1, 10, 100.0, stop_price=98.0,
                      take_price=104.0, status=TradeStatus.ACTIVE)
        book.add(trade)
        self.assertEqual(book.check_exits(101.0), [])
        signals = book.check_exits(97.5)
        self.assertEqual(signals[0].reason, "стоп-лосс")
        signals = book.check_exits(104.5)
        self.assertEqual(signals[0].reason, "тейк-профит")

    def test_exit_signals_sell(self):
        book = TradeBook()
        trade = Trade("GAZP", "TQBR", Side.SELL, 2, 10, 200.0, stop_price=204.0,
                      take_price=190.0, status=TradeStatus.ACTIVE)
        book.add(trade)
        self.assertEqual(book.check_exits(198.0), [])
        self.assertEqual(book.check_exits(205.0)[0].reason, "стоп-лосс")
        self.assertEqual(book.check_exits(189.0)[0].reason, "тейк-профит")

    def test_new_trade_ignored_by_exits(self):
        book = TradeBook()
        book.add(Trade("SBER", "TQBR", Side.BUY, 1, 10, 100.0, stop_price=99.0,
                       status=TradeStatus.NEW))
        self.assertEqual(book.check_exits(90.0), [])

    def test_pnl_and_stats(self):
        trade = Trade("SBER", "TQBR", Side.BUY, 1, 10, 100.0, status=TradeStatus.CLOSED,
                      exit_price=105.0)
        self.assertGreater(trade.pnl, 40)          # 50 ₽ минус комиссия
        book = TradeBook()
        book.add(trade)
        book.add(Trade("SBER", "TQBR", Side.BUY, 1, 10, 100.0, status=TradeStatus.CLOSED,
                       exit_price=98.0))
        stats = book.stats()
        self.assertEqual(stats["closed"], 2)
        self.assertEqual(stats["wins"], 1)
        self.assertAlmostEqual(stats["winrate"], 50.0)

    def test_quantity_uses_lot_size(self):
        trade = Trade("SBER", "TQBR", Side.BUY, 3, 10, 100.0)
        self.assertEqual(trade.quantity, 30)
        self.assertAlmostEqual(order_cost(100.0, 3, 10), 3000.0)

    def test_side_codes(self):
        self.assertEqual(Side.BUY.bcs_code, "1")
        self.assertEqual(Side.SELL.bcs_code, "2")
        self.assertEqual(Side.BUY.opposite, Side.SELL)


class TestStorage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_settings_roundtrip(self):
        settings = Settings(self.dir / "settings.json")
        settings.set("ticker", "GAZP")
        settings.store_token("secret-token")
        settings.save()
        again = Settings(self.dir / "settings.json")
        self.assertEqual(again.get("ticker"), "GAZP")
        self.assertEqual(again.load_token(), "secret-token")
        self.assertTrue(again.watchlist)

    def test_watchlist_add(self):
        settings = Settings(self.dir / "settings.json")
        settings.add_to_watchlist({"ticker": "aflt", "classCode": "tqbr", "name": "Аэрофлот", "lotSize": 10})
        self.assertEqual(settings.watchlist[0]["ticker"], "AFLT")
        self.assertEqual(settings.watchlist[0]["classCode"], "TQBR")

    def test_trade_log(self):
        log = TradeLog(self.dir / "log.sqlite3")
        log.log("order", ticker="SBER", side="Покупка", quantity=10, price=300.0, detail="ok")
        rows = log.recent()
        self.assertEqual(len(rows), 1)
        log.close()

    @unittest.skipIf(os.getuid() == 0, "root игнорирует права файлов")
    def test_settings_file_mode(self):
        settings = Settings(self.dir / "settings.json")
        settings.save()
        mode = oct((self.dir / "settings.json").stat().st_mode & 0o777)
        self.assertEqual(mode, "0o600")


class TestOrderPayload(unittest.TestCase):
    def test_payload_without_network(self):
        """Проверяем формирование тела заявки, подменяя транспорт клиента."""
        client = bcs.BcsClient("token", config.BCS_CLIENT_ID_WRITE)
        captured = {}

        def fake_request(method, url, params=None, body=None, retries=2):
            captured.update({"method": method, "url": url, "body": body})
            return {"clientOrderId": body["clientOrderId"], "status": "2",
                    "orderQuantity": body["orderQuantity"], "filledQuantity": body["orderQuantity"],
                    "averagePrice": body["price"]}

        client._request = fake_request  # type: ignore[assignment]
        report = client.place_order(ticker="SBER", class_code="TQBR", side=1, order_type=2,
                                    quantity=50, price=301.25)
        self.assertTrue(captured["url"].endswith("/orders/sync"))
        self.assertEqual(captured["body"]["side"], "1")
        self.assertEqual(captured["body"]["orderType"], "2")
        self.assertEqual(captured["body"]["orderQuantity"], 50)
        self.assertAlmostEqual(captured["body"]["price"], 301.25)
        self.assertEqual(report.filled_quantity, 50)

    def test_limit_requires_price(self):
        client = bcs.BcsClient("token", config.BCS_CLIENT_ID_WRITE)
        with self.assertRaises(bcs.BcsError):
            client.place_order(ticker="SBER", class_code="TQBR", side=1, order_type=2,
                               quantity=1, price=None)


if __name__ == "__main__":
    unittest.main(verbosity=2)
