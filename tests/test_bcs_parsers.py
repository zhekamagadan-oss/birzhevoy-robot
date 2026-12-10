"""Разбор ответов BCS: фикстуры повторяют реальные структуры (спецификация §2).

Схемы взяты из официальной документации и SDK: деньги приходят объектом,
позиции дублируются, статусы 1/2/3, котировки — changeRate, стакан — bids/asks.
"""

from __future__ import annotations

import unittest

from birzhevoy_robot.bcs import parsers


class TestQuotes(unittest.TestCase):
    def test_quote_fields(self):
        payload = [{"ticker": "SBER", "classCode": "TQBR", "bid": 305.86, "offer": 305.96,
                    "last": 305.97, "open": 304.76, "high": 307.24, "low": 304.75,
                    "change": 1.05, "changeRate": 0.34,
                    "dateTime": "2024-11-01T10:00:00.000Z"}]
        quotes = parsers.parse_quotes(payload)
        self.assertAlmostEqual(quotes["SBER"].ask, 305.96)
        self.assertAlmostEqual(quotes["SBER"].change_rate, 0.34)
        self.assertAlmostEqual(quotes["SBER"].price, 305.97)

    def test_mid_price_when_no_last(self):
        quotes = parsers.parse_quotes([{"ticker": "GAZP", "bid": 100.0, "offer": 101.0}])
        self.assertAlmostEqual(quotes["GAZP"].price, 100.5)

    def test_unknown_ticker_is_skipped(self):
        self.assertEqual(parsers.parse_quotes([{"bid": 1.0}]), {})


class TestOrderBook(unittest.TestCase):
    def test_levels_sorted(self):
        payload = {"ticker": "SBER", "bids": [{"price": 100.0, "quantity": 5},
                                              {"price": 101.0, "quantity": 3}],
                   "asks": [{"price": 103.0, "quantity": 2},
                            {"price": 102.0, "quantity": 4}]}
        book = parsers.parse_order_book(payload)
        self.assertEqual([level.price for level in book.bids], [101.0, 100.0])
        self.assertEqual([level.price for level in book.asks], [102.0, 103.0])
        self.assertAlmostEqual(book.best_bid, 101.0)
        self.assertAlmostEqual(book.best_ask, 102.0)

    def test_empty_book(self):
        book = parsers.parse_order_book({}, "SBER", "TQBR")
        self.assertEqual(book.bids, [])
        self.assertEqual(book.best_bid, 0.0)


class TestPortfolio(unittest.TestCase):
    """Главная авария прошлой версии: двойной счёт денег и бумаг."""

    ROWS = [
        {"type": "moneyLimit", "account": "3347666/25", "currencyCode": "RUB",
         "quantity": {"type": "T0", "value": 4082.11}},
        {"type": "moneyLimitAcquisition", "account": "3347666/25", "currencyCode": "RUB",
         "quantity": {"type": "T2", "value": 4082.11}},
        {"type": "depoLimit", "account": "3347666/25", "ticker": "SBER",
         "quantity": 2, "ratioQuantity": 1, "balancePrice": 278.605,
         "currentPrice": 278.45, "balanceValueRub": 557.21, "currentValueRub": 556.9},
        {"type": "depoLimitAcquisition", "account": "3347666/25", "ticker": "SBER",
         "quantity": 2, "ratioQuantity": 1, "balancePrice": 278.605,
         "currentPrice": 278.45, "balanceValueRub": 557.21, "currentValueRub": 556.9},
        {"type": "depoLimit", "account": "3347666/25", "ticker": "VTBR",
         "quantity": 6, "ratioQuantity": 1, "balancePrice": 54.434,
         "currentPrice": 54.615, "balanceValueRub": 326.6, "currentValueRub": 327.69},
    ]

    def test_cash_counted_once(self):
        account = parsers.parse_account(self.ROWS)
        self.assertAlmostEqual(account.cash_total, 4082.11)

    def test_positions_not_doubled(self):
        account = parsers.parse_account(self.ROWS)
        self.assertEqual(set(account.holdings), {"SBER", "VTBR"})
        self.assertAlmostEqual(account.position("SBER"), 2)
        self.assertAlmostEqual(account.holdings["SBER"].value_rub, 556.9)

    def test_total_value(self):
        account = parsers.parse_account(self.ROWS)
        self.assertAlmostEqual(account.holdings_value, 556.9 + 327.69, places=2)
        self.assertAlmostEqual(account.total_value, 4082.11 + 884.59, places=2)

    def test_limits_use_free_and_total(self):
        free, blocked, total = parsers.parse_limits({"data": {"moneyLimits": [
            {"currencyCode": "RUB", "free": 4000.0, "locked": 82.11, "currentBalance": 4082.11}]}})
        self.assertAlmostEqual(free, 4000.0)
        self.assertAlmostEqual(blocked, 82.11)
        self.assertAlmostEqual(total, 4082.11)

    def test_account_uses_limits_for_free_cash(self):
        account = parsers.parse_account(self.ROWS, cash_free=4000.0, cash_blocked=82.11,
                                        cash_total=4082.11)
        self.assertAlmostEqual(account.cash_free, 4000.0)

    def test_quantity_as_object(self):
        rows = [{"type": "depoLimit", "ticker": "GAZP", "quantity": {"type": "T1", "value": 100},
                 "ratioQuantity": 10, "currentValueRub": 13000.0, "balanceValueRub": 12000.0}]
        holding = parsers.parse_account(rows).holdings["GAZP"]
        self.assertAlmostEqual(holding.quantity, 100)
        self.assertAlmostEqual(holding.current_price, 130.0)
        self.assertAlmostEqual(holding.pnl_rub, 1000.0)

    def test_currency_rows_are_ignored(self):
        rows = [{"type": "depoLimit", "ticker": "RUB", "quantity": 1000}]
        self.assertEqual(parsers.parse_account(rows).holdings, {})


class TestOrders(unittest.TestCase):
    def test_statuses_are_strings(self):
        report = parsers.parse_order({"clientOrderId": "abc", "status": 3,
                                      "orderQuantity": 10, "filledQuantity": 0})
        self.assertEqual(report.status, "3")
        self.assertEqual(report.order_quantity, 10)

    def test_list_and_single_object(self):
        self.assertEqual(len(parsers.parse_orders({"orders": [{"status": "3"}, {"status": "2"}]})), 2)
        self.assertEqual(parsers.parse_order({"status": "1"}).status, "1")
        self.assertEqual(parsers.parse_order([{"status": "2"}]).status, "2")

    def test_data_wrapper(self):
        self.assertEqual(parsers.parse_order({"data": {"status": "2"}}).status, "2")


class TestInstruments(unittest.TestCase):
    def test_name_and_lot(self):
        payload = {"instruments": [{"ticker": "SBER", "classCode": "TQBR", "name": "Сбербанк",
                                    "lotSize": 10, "minStep": 0.01, "scale": 2}]}
        instruments = parsers.parse_instruments(payload)
        self.assertEqual(instruments["SBER"].name, "Сбербанк")
        self.assertEqual(instruments["SBER"].lot_size, 10)
        self.assertGreater(instruments["SBER"].min_step, 0)

    def test_defaults_when_fields_missing(self):
        instrument = parsers.parse_instruments({"instruments": [{"ticker": "AFLT"}]})["AFLT"]
        self.assertEqual(instrument.lot_size, 1)
        self.assertGreater(instrument.min_step, 0)


class TestCandles(unittest.TestCase):
    def test_sorted_ascending(self):
        payload = {"bars": [
            {"time": "2026-12-10T10:05:00.000+03:00", "open": 1, "high": 2, "low": 0.5,
             "close": 1.5, "volume": 10},
            {"time": "2026-12-10T10:00:00.000+03:00", "open": 1, "high": 1.9, "low": 0.6,
             "close": 1.4, "volume": 9},
        ]}
        candles = parsers.parse_candles(payload)
        self.assertEqual(len(candles), 2)
        self.assertLess(candles[0].time, candles[1].time)
        self.assertAlmostEqual(candles[1].close, 1.5)


if __name__ == "__main__":
    unittest.main()
