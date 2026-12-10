"""Книга сделок, выходы по стоп/тейк и статистика: спецификация §1.3."""

from __future__ import annotations

import unittest

from birzhevoy_robot.core import Direction, Trade, TradeBook, TradeStatus


def trade(direction=Direction.BUY, entry=300.0, stop=297.0, take=306.0,
          status=TradeStatus.ACTIVE, ticker="SBER", lots=1, lot_size=10):
    return Trade(direction=direction, ticker=ticker, class_code="TQBR", lots=lots,
                 lot_size=lot_size, entry_price=entry, stop_price=stop, take_price=take,
                 status=status, commission_rate=0.0)


class TestSelections(unittest.TestCase):
    def test_positions_only_active(self):
        book = TradeBook([trade(status=TradeStatus.PENDING),
                          trade(status=TradeStatus.ACTIVE),
                          trade(status=TradeStatus.CLOSING)])
        self.assertEqual(len(book.positions), 1)
        self.assertEqual(len(book.pending), 1)
        self.assertEqual(len(book.active), 3)

    def test_position_size_signed(self):
        book = TradeBook([trade(Direction.BUY, lots=2),
                          trade(Direction.SELL, lots=1)])
        self.assertEqual(book.position_size("SBER"), 10)   # +20 − 10

    def test_find_by_client_order_id(self):
        item = trade()
        self.assertIs(TradeBook([item]).find(item.client_order_id), item)
        self.assertIsNone(TradeBook().find("нет-такой"))


class TestExits(unittest.TestCase):
    def test_buy_stop(self):
        book = TradeBook([trade(stop=297.0)])
        signals = book.check_exits(296.0)
        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0].reason, "стоп-лосс")
        self.assertAlmostEqual(signals[0].price, 297.0)

    def test_buy_take(self):
        signals = TradeBook([trade(take=306.0)]).check_exits(307.0)
        self.assertEqual(signals[0].reason, "тейк-профит")

    def test_sell_stop_is_above_entry(self):
        book = TradeBook([trade(Direction.SELL, entry=300.0, stop=303.0, take=294.0)])
        signals = book.check_exits(304.0)
        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0].reason, "стоп-лосс")

    def test_sell_take_is_below_entry(self):
        book = TradeBook([trade(Direction.SELL, entry=300.0, stop=303.0, take=294.0)])
        signals = book.check_exits(293.0)
        self.assertEqual(signals[0].reason, "тейк-профит")

    def test_no_signal_inside_range(self):
        self.assertEqual(TradeBook([trade()]).check_exits(301.0), [])

    def test_pending_order_does_not_trigger(self):
        """Заявка без исполнения не имеет позиции — стоп по ней не срабатывает."""
        book = TradeBook([trade(status=TradeStatus.PENDING)])
        self.assertEqual(book.check_exits(200.0), [])

    def test_closing_does_not_repeat(self):
        book = TradeBook([trade(status=TradeStatus.CLOSING)])
        self.assertEqual(book.check_exits(200.0), [])

    def test_ticker_filter(self):
        book = TradeBook([trade(ticker="SBER"), trade(ticker="GAZP")])
        self.assertEqual(len(book.check_exits(200.0, "SBER")), 1)

    def test_zero_price_ignored(self):
        self.assertEqual(TradeBook([trade()]).check_exits(0.0), [])


class TestStats(unittest.TestCase):
    def test_stats_use_closed_only(self):
        win = trade()
        win.move_to(TradeStatus.CLOSING)
        win.close(306.0, "тейк")
        loss = trade()
        loss.move_to(TradeStatus.CLOSING)
        loss.close(297.0, "стоп")
        book = TradeBook([win, loss, trade()])
        stats = book.stats()
        self.assertEqual(stats["closed"], 2)
        self.assertEqual(stats["wins"], 1)
        self.assertAlmostEqual(stats["winrate"], 50.0)
        self.assertAlmostEqual(stats["pnl"], 60.0 - 30.0)

    def test_empty_stats(self):
        stats = TradeBook().stats()
        self.assertEqual(stats["closed"], 0)
        self.assertEqual(stats["winrate"], 0.0)


if __name__ == "__main__":
    unittest.main()
