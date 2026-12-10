"""Сделка и её жизненный цикл: спецификация §1.2–1.3."""

from __future__ import annotations

import unittest

from birzhevoy_robot.core import Direction, Trade, TradeStatus, TransitionError


def make(direction=Direction.BUY, entry=300.0, stop=297.0, take=306.0, lots=1, lot_size=10,
         status=TradeStatus.PENDING, commission_rate=0.0):
    return Trade(direction=direction, ticker="SBER", class_code="TQBR", lots=lots,
                 lot_size=lot_size, entry_price=entry, stop_price=stop, take_price=take,
                 status=status, commission_rate=commission_rate)


class TestTradeBasics(unittest.TestCase):
    def test_quantity_is_lots_times_lot_size(self):
        self.assertEqual(make(lots=3, lot_size=10).quantity, 30)

    def test_invalid_input_is_rejected_early(self):
        with self.assertRaises(ValueError):
            make(lots=0)
        with self.assertRaises(ValueError):
            make(lot_size=0)
        with self.assertRaises(ValueError):
            make(entry=0.0)

    def test_position_change_has_direction(self):
        self.assertEqual(make(Direction.BUY).position_change, 10)
        self.assertEqual(make(Direction.SELL).position_change, -10)


class TestLevelsAreSnapshot(unittest.TestCase):
    """Журнал не меняется, когда пользователь правит поля формы."""

    def test_stop_and_take_frozen(self):
        trade = make(stop=297.0, take=306.0)
        trade.stop_price = None       # форма «обнулила» поле
        trade.take_price = 999.0
        self.assertEqual(trade.stop, 297.0)
        self.assertEqual(trade.take, 306.0)

    def test_points_and_money(self):
        trade = make(lots=2, lot_size=10, entry=300.0, stop=297.0, take=306.0)
        self.assertAlmostEqual(trade.risk_points, 3.0)
        self.assertAlmostEqual(trade.reward_points, 6.0)
        self.assertAlmostEqual(trade.risk_money, 3.0 * 20)
        self.assertAlmostEqual(trade.reward_money, 6.0 * 20)
        self.assertAlmostEqual(trade.rr, 2.0)

    def test_sell_points_are_positive_when_price_falls(self):
        trade = make(Direction.SELL, entry=300.0, stop=303.0, take=294.0)
        self.assertAlmostEqual(trade.risk_points, 3.0)
        self.assertAlmostEqual(trade.reward_points, 6.0)


class TestPnl(unittest.TestCase):
    def _closed(self, direction, entry, exit_price, lots=1, lot_size=10):
        trade = make(direction, entry=entry, stop=entry - 3, take=entry + 6,
                     lots=lots, lot_size=lot_size)
        trade.move_to(TradeStatus.ACTIVE)
        trade.close(exit_price, "тейк-профит")
        return trade

    def test_long_profit(self):
        trade = self._closed(Direction.BUY, 300.0, 306.0)
        self.assertAlmostEqual(trade.pnl_points, 6.0)
        self.assertAlmostEqual(trade.pnl, 60.0)

    def test_short_profit_when_price_falls(self):
        trade = self._closed(Direction.SELL, 300.0, 294.0)
        self.assertAlmostEqual(trade.pnl_points, 6.0)
        self.assertAlmostEqual(trade.pnl, 60.0)

    def test_short_loss_when_price_rises(self):
        trade = self._closed(Direction.SELL, 300.0, 303.0)
        self.assertAlmostEqual(trade.pnl_points, -3.0)
        self.assertAlmostEqual(trade.pnl, -30.0)

    def test_open_trade_has_no_pnl(self):
        trade = make()
        trade.move_to(TradeStatus.ACTIVE)
        self.assertIsNone(trade.pnl)
        self.assertIsNone(trade.pnl_points)

    def test_commission_reduces_result(self):
        trade = make(entry=300.0, commission_rate=0.001)
        trade.move_to(TradeStatus.ACTIVE)
        trade.close(306.0, "ручное")
        self.assertLess(trade.pnl, 60.0)


class TestLifecycle(unittest.TestCase):
    """Разрешённые переходы: всё остальное — ошибка логики."""

    def test_pending_to_active(self):
        trade = make()
        trade.move_to(TradeStatus.ACTIVE)
        self.assertIs(trade.status, TradeStatus.ACTIVE)

    def test_pending_to_rejected(self):
        trade = make()
        trade.move_to(TradeStatus.REJECTED, message="422")
        self.assertIs(trade.status, TradeStatus.REJECTED)
        self.assertEqual(trade.message, "422")

    def test_cannot_close_unfilled_order(self):
        """Раньше это приводило к встречной заявке по несуществующей позиции."""
        trade = make()
        with self.assertRaises(TransitionError):
            trade.close(300.0, "ручное")

    def test_cannot_reject_active_position(self):
        trade = make()
        trade.move_to(TradeStatus.ACTIVE)
        with self.assertRaises(TransitionError):
            trade.move_to(TradeStatus.REJECTED)

    def test_closing_can_fall_back_to_active(self):
        """Встречная заявка отклонена — позиция осталась на счёте."""
        trade = make()
        trade.move_to(TradeStatus.ACTIVE)
        trade.move_to(TradeStatus.CLOSING)
        trade.move_to(TradeStatus.ACTIVE, message="встречная заявка отклонена")
        self.assertIs(trade.status, TradeStatus.ACTIVE)

    def test_closed_is_terminal(self):
        trade = make()
        trade.move_to(TradeStatus.ACTIVE)
        trade.close(306.0, "тейк")
        with self.assertRaises(TransitionError):
            trade.move_to(TradeStatus.ACTIVE)

    def test_close_requires_positive_price(self):
        trade = make()
        trade.move_to(TradeStatus.ACTIVE)
        with self.assertRaises(ValueError):
            trade.close(0.0, "стоп")

    def test_status_helpers(self):
        self.assertTrue(TradeStatus.ACTIVE.is_position)
        self.assertFalse(TradeStatus.PENDING.is_position)
        self.assertTrue(TradeStatus.REJECTED.is_finished)
        self.assertFalse(TradeStatus.CLOSING.is_finished)


if __name__ == "__main__":
    unittest.main()
