"""Тесты логики без GUI и без сети: unittest, запускаются `python3 -m unittest`."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from birzhevoy_robot import bcs, config, robot  # noqa: E402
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


class TestPortfolio(unittest.TestCase):
    """Портфель: разбор /portfolio и /limits."""

    def _client(self, rows, limits=None):
        client = bcs.BcsClient("x")
        client.raw_portfolio = lambda: rows          # type: ignore[assignment]
        client.cash_limits = lambda: (*(limits or (0.0, 0.0)), 0.0)   # type: ignore[assignment]
        return client

    def test_position_parsed(self):
        rows = [{
            "type": "depoLimit", "ticker": "SBER", "displayName": "Сбербанк",
            "quantity": 50, "ratioQuantity": 10, "balancePrice": 300.0,
            "currentPrice": 310.0, "balanceValueRub": 15000.0, "currentValueRub": 15500.0,
            "unrealizedPL": 500.0, "unrealizedPercentPL": 3.33, "board": "TQBR",
        }]
        position = self._client(rows).portfolio().positions[0]
        self.assertEqual(position.ticker, "SBER")
        self.assertEqual(position.quantity, 50)
        self.assertEqual(position.lot_size, 10)
        self.assertAlmostEqual(position.lots, 5.0)
        self.assertAlmostEqual(position.average_price, 300.0)
        self.assertAlmostEqual(position.pnl_rub, 500.0)

    def test_portfolio_totals_and_free_cash_from_limits(self):
        rows = [
            {"type": "moneyLimit", "account": "A1", "quantity": 100000.0, "currentValueRub": 100000.0},
            {"type": "depoLimit", "account": "A1", "ticker": "GAZP", "quantity": 100,
             "ratioQuantity": 10, "currentPrice": 130.0, "currentValueRub": 13000.0,
             "balancePrice": 128.0, "balanceValueRub": 12800.0},
        ]
        portfolio = self._client(rows, limits=(90000.0, 10000.0)).portfolio()
        self.assertAlmostEqual(portfolio.positions_value, 13000.0)
        self.assertAlmostEqual(portfolio.total_value, 113000.0)
        self.assertAlmostEqual(portfolio.cash_free, 90000.0)      # уточнено по /limits
        self.assertAlmostEqual(portfolio.cash_blocked, 10000.0)
        self.assertAlmostEqual(portfolio.pnl_rub, 200.0)
        self.assertEqual(portfolio.accounts, ["A1"])

    def test_position_without_fields_does_not_crash(self):
        rows = [{"type": "depoLimit", "ticker": "vtbr", "quantity": 10}]
        position = self._client(rows).portfolio().positions[0]
        self.assertEqual(position.ticker, "VTBR")
        self.assertAlmostEqual(position.quantity, 10.0)


class TestChartRange(unittest.TestCase):
    """Шкала графика не должна растягиваться чужим стоп-лоссом."""

    def setUp(self):
        from birzhevoy_robot.widgets.candles import CandlesChart, PriceLevels
        from birzhevoy_robot.bcs import Candle
        from datetime import datetime
        self.chart_mod = CandlesChart
        self.PriceLevels = PriceLevels
        self.candles = [
            Candle(time=datetime(2026, 12, 10, 10, i), open=54.5, high=55.0, low=54.0,
                   close=54.8, volume=100)
            for i in range(5)
        ]

    def test_far_levels_ignored(self):
        lo, hi = self.chart_mod._price_range(
            self.candles, self.PriceLevels(entry=96.0, stop=95.3, take=98.2))
        self.assertLess(hi, 60.0)     # уровни от другого инструмента не растягивают шкалу

    def test_near_levels_included(self):
        lo, hi = self.chart_mod._price_range(
            self.candles, self.PriceLevels(entry=54.8, stop=53.9, take=56.0))
        self.assertLess(lo, 53.9)
        self.assertGreater(hi, 56.0)


class TestAuthErrors(unittest.TestCase):
    def test_mask_detected(self):
        self.assertTrue(bcs.looks_like_token_mask("eyJ••••Dl3w"))
        self.assertTrue(bcs.looks_like_token_mask("eyJhbGciOi…"))
        self.assertFalse(bcs.looks_like_token_mask("eyJhbGciOiJIUzI1NiJ9." + "a" * 700 + ".sig"))

    def test_describe_auth_error_shows_code(self):
        class Resp:
            status_code = 400
            def json(self):
                return {"error": "invalid_grant", "error_description": "Invalid refresh token"}
        text = bcs.describe_auth_error(Resp(), "trade-api-write")
        self.assertIn("invalid_grant", text)
        self.assertIn("Invalid refresh token", text)


class TestPortfolioSchema(unittest.TestCase):
    """Схема ответа БКС: деньги объектом, позиции дважды, лотность отдельно."""

    def _client(self, rows, limits=(0.0, 0.0, 0.0)):
        client = bcs.BcsClient("token")
        client.raw_portfolio = lambda: rows           # type: ignore[assignment]
        client.cash_limits = lambda: limits           # type: ignore[assignment]
        return client

    def test_money_counted_once(self):
        rows = [
            {"type": "moneyLimit", "quantity": {"type": "T0", "value": 5000.0}},
            {"type": "moneyLimitAcquisition", "quantity": {"type": "T2", "value": 5000.0}},
        ]
        portfolio = self._client(rows).portfolio()
        self.assertAlmostEqual(portfolio.cash_total, 5000.0, places=2)

    def test_currency_code_and_locked(self):
        rows = [{"type": "moneyLimit", "quantity": {"type": "T1", "value": 4731.5}}]
        portfolio = self._client(rows, limits=(4000.0, 731.5, 4731.5)).portfolio()
        self.assertAlmostEqual(portfolio.cash_total, 4731.5, places=2)
        self.assertAlmostEqual(portfolio.cash_free, 4000.0, places=2)
        self.assertAlmostEqual(portfolio.cash_blocked, 731.5, places=2)

    def test_position_not_doubled(self):
        row = {
            "type": "depoLimit", "ticker": "SBER", "quantity": 10, "ratioQuantity": 10,
            "balancePrice": 300.0, "currentPrice": 310.0,
            "balanceValueRub": 3000.0, "currentValueRub": 3100.0,
        }
        rows = [row, {**row, "type": "depoLimitAcquisition"}]
        portfolio = self._client(rows).portfolio()
        self.assertEqual(len(portfolio.positions), 1)
        position = portfolio.positions[0]
        self.assertEqual(position.quantity, 10)
        self.assertEqual(position.lot_size, 10)
        self.assertAlmostEqual(position.value_rub, 3100.0, places=2)
        self.assertAlmostEqual(portfolio.positions_value, 3100.0, places=2)

    def test_quantity_as_dict_and_derived_price(self):
        row = {
            "type": "depoLimit", "ticker": "GAZP",
            "quantity": {"type": "T1", "value": 100}, "ratioQuantity": 10,
            "currentValueRub": 13000.0, "balanceValueRub": 12000.0,
        }
        position = self._client([row]).portfolio().positions[0]
        self.assertEqual(position.quantity, 100)
        self.assertAlmostEqual(position.current_price, 130.0, places=2)
        self.assertAlmostEqual(position.pnl_rub, 1000.0, places=2)
        self.assertGreater(position.pnl_percent, 8.0)

    def test_total_value_is_cash_plus_securities(self):
        rows = [
            {"type": "moneyLimit", "quantity": {"type": "T0", "value": 4700.0}},
            {"type": "depoLimit", "ticker": "SBER", "quantity": 1, "currentPrice": 300.0,
             "currentValueRub": 300.0, "balanceValueRub": 300.0},
        ]
        portfolio = self._client(rows).portfolio()
        self.assertAlmostEqual(portfolio.total_value, 5000.0, places=2)


class TestOrderFallback(unittest.TestCase):
    """Отправка заявки: единственное документированное тело и запасной путь."""

    def test_documented_body_has_no_order_id(self):
        client = bcs.BcsClient("token")
        seen = {}

        def fake_request(method, url, *, params=None, body=None, retries=2):
            seen.update(body)
            return {"clientOrderId": body["clientOrderId"], "status": "2"}

        client._request = fake_request            # type: ignore[assignment]
        report = client.place_order(ticker="SBER", class_code="TQBR", side=1,
                                    quantity=10, order_type=1, price=0.0, sync=True)
        self.assertEqual(report.status, "2")
        self.assertNotIn("orderId", seen)         # лишнее поле = 422 REQUIRED_FIELD
        self.assertEqual(seen["side"], "1")
        self.assertEqual(seen["orderType"], "1")
        self.assertEqual(seen["orderQuantity"], 10)

    def test_falls_back_to_async_endpoint(self):
        client = bcs.BcsClient("token")
        urls = []

        def fake_request(method, url, *, params=None, body=None, retries=2):
            urls.append(url)
            if url.endswith("/orders/sync"):
                raise bcs.BcsError("orderId", status=422)
            if url.endswith("/orders") and method == "POST":
                return {"clientOrderId": body["clientOrderId"], "status": "3"}
            # статус по clientOrderId: orderIdType=1, ответ одним объектом
            self.assertEqual((params or {}).get("orderIdType"), "1")
            return {"clientOrderId": (params or {}).get("orderId"), "status": "2",
                    "filledQuantity": 10, "averagePrice": 300.0}

        client._request = fake_request            # type: ignore[assignment]
        report = client.place_order(ticker="SBER", class_code="TQBR", side=2,
                                    quantity=10, order_type=2, price=300.0, sync=True)
        self.assertTrue(urls[0].endswith("/orders/sync"))
        self.assertTrue(any(u.endswith("/orders") for u in urls))
        self.assertEqual(report.status, "2")
        self.assertEqual(report.filled_quantity, 10)


class TestOrderStatuses(unittest.TestCase):
    """Статусы BCS: 1 отменена, 2 исполнена, 3 активна (сверено с официальным SDK)."""

    def test_active_statuses(self):
        self.assertTrue(bcs.OrderReport(client_order_id="x", status="3").is_active)
        self.assertFalse(bcs.OrderReport(client_order_id="x", status="2").is_active)
        self.assertFalse(bcs.OrderReport(client_order_id="x", status="1").is_active)

    def test_status_text(self):
        self.assertEqual(robot.describe_status("1"), "отменена")
        self.assertEqual(robot.describe_status("2"), "исполнена")
        self.assertTrue(robot.describe_status("3").startswith("активна"))

    def test_position_only_for_filled(self):
        book = robot.TradeBook()
        pending = robot.Trade(ticker="SBER", class_code="TQBR", side=robot.Side.BUY,
                              lots=1, lot_size=10, entry_price=300.0,
                              status=robot.TradeStatus.NEW)
        filled = robot.Trade(ticker="SBER", class_code="TQBR", side=robot.Side.BUY,
                             lots=1, lot_size=10, entry_price=300.0,
                             status=robot.TradeStatus.ACTIVE)
        book.add(pending)
        book.add(filled)
        self.assertEqual(len(book.active()), 2)
        self.assertEqual(len(book.positions()), 1)
        self.assertEqual(book.position_size("SBER"), 10)


class TestSellDirection(unittest.TestCase):
    """Продажа: стоп сверху, тейк снизу, и это видно в уровнях сделки."""

    def test_levels_for_sell(self):
        stop, take = robot.levels_from_percent(robot.Side.SELL, 300.0, 1.0, 2.0)
        self.assertGreater(stop, 300.0)
        self.assertLess(take, 300.0)

    def test_validate_sell(self):
        ok, _ = robot.validate_levels(robot.Side.SELL, 300.0, 303.0, 294.0)
        self.assertTrue(ok)
        bad, message = robot.validate_levels(robot.Side.SELL, 300.0, 297.0, 294.0)
        self.assertFalse(bad)
        self.assertTrue(message)

    def test_trade_keeps_levels_at_entry(self):
        trade = robot.Trade(ticker="SBER", class_code="TQBR", side=robot.Side.SELL,
                            lots=1, lot_size=10, entry_price=300.0,
                            stop_price=303.0, take_price=294.0,
                            status=robot.TradeStatus.ACTIVE)
        # пользователь потом поменял поля формы — журнал не должен «поплыть»
        trade.stop_price = None
        self.assertEqual(trade.stop, 303.0)
        self.assertAlmostEqual(trade.risk_points, 3.0)
        self.assertAlmostEqual(trade.reward_points, 6.0)

    def test_sell_without_position_is_blocked(self):
        ok, message = robot.check_side_affordable(robot.Side.SELL, "ROSN", 10, {}, 4000.0, 300.0)
        self.assertFalse(ok)
        self.assertIn("нет бумаг", message)

    def test_sell_more_than_have_is_blocked(self):
        ok, message = robot.check_side_affordable(
            robot.Side.SELL, "ROSN", 20, {"ROSN": 10.0}, 4000.0, 300.0)
        self.assertFalse(ok)
        self.assertIn("20", message)

    def test_sell_with_position_is_allowed(self):
        ok, _ = robot.check_side_affordable(
            robot.Side.SELL, "ROSN", 10, {"ROSN": 10.0}, 0.0, 300.0)
        self.assertTrue(ok)

    def test_buy_without_money_is_blocked(self):
        ok, message = robot.check_side_affordable(
            robot.Side.BUY, "SBER", 10, {}, 500.0, 300.0)
        self.assertFalse(ok)
        self.assertIn("Не хватает денег", message)
