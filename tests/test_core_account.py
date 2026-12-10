"""Счёт и проверки выполнимости: спецификация §1.4–1.5."""

from __future__ import annotations

import unittest

from birzhevoy_robot.core import Account, Direction, Holding, add_money, merged_holdings
from birzhevoy_robot.core.checks import check_order


def account(cash=10_000.0, positions=None, loaded=True):
    acc = Account(cash_free=cash, cash_total=cash, loaded=loaded)
    for ticker, qty in (positions or {}).items():
        acc.holdings[ticker] = Holding(ticker=ticker, quantity=qty, lot_size=10,
                                       current_price=300.0, value_rub=qty * 300.0,
                                       cost_rub=qty * 300.0)
    return acc


class TestAccount(unittest.TestCase):
    def test_money_is_max_not_sum(self):
        """Деньги приходят строками T0/T1/T2 — сумма была бы двойным счётом."""
        store: dict[str, float] = {}
        for value in (4700.0, 4700.0, 4100.0):
            add_money(store, "RUB", value)
        self.assertAlmostEqual(store["RUB"], 4700.0)

    def test_holdings_merge_by_ticker(self):
        items = [
            Holding("SBER", quantity=10, value_rub=3000.0),
            Holding("SBER", quantity=10, value_rub=3100.0),
            Holding("GAZP", quantity=5, value_rub=600.0),
        ]
        merged = merged_holdings(items)
        self.assertEqual(set(merged), {"SBER", "GAZP"})
        self.assertAlmostEqual(merged["SBER"].value_rub, 3100.0)

    def test_total_and_pnl(self):
        acc = account(cash=4_000.0, positions={"SBER": 10})
        self.assertAlmostEqual(acc.holdings_value, 3000.0)
        self.assertAlmostEqual(acc.total_value, 7000.0)
        acc.holdings["SBER"].cost_rub = 2800.0
        self.assertAlmostEqual(acc.pnl_rub, 200.0)

    def test_position_unknown_ticker_is_zero(self):
        self.assertEqual(account(positions={"SBER": 10}).position("ROSN"), 0.0)

    def test_lots_from_lot_size(self):
        holding = Holding("SBER", quantity=50, lot_size=10)
        self.assertAlmostEqual(holding.lots, 5.0)


class TestCheckOrder(unittest.TestCase):
    def test_sell_without_holding_is_blocked(self):
        verdict = check_order(Direction.SELL, "ROSN", 10, 300.0,
                              account(positions={"SBER": 10}))
        self.assertFalse(verdict)
        self.assertIn("нет бумаг", verdict.reason)

    def test_sell_more_than_held_is_blocked(self):
        verdict = check_order(Direction.SELL, "SBER", 20, 300.0, account(positions={"SBER": 10}))
        self.assertFalse(verdict)
        self.assertIn("20", verdict.reason)

    def test_sell_exactly_held_is_allowed(self):
        self.assertTrue(check_order(Direction.SELL, "SBER", 10, 300.0,
                                    account(positions={"SBER": 10})))

    def test_buy_without_money_is_blocked(self):
        verdict = check_order(Direction.BUY, "SBER", 100, 300.0, account(cash=1000.0))
        self.assertFalse(verdict)
        self.assertIn("Не хватает денег", verdict.reason)

    def test_buy_with_money_is_allowed(self):
        self.assertTrue(check_order(Direction.BUY, "SBER", 10, 300.0, account(cash=5000.0)))

    def test_unknown_account_does_not_block(self):
        self.assertTrue(check_order(Direction.SELL, "SBER", 10, 300.0, None))

    def test_zero_quantity_and_price(self):
        self.assertFalse(check_order(Direction.BUY, "SBER", 0, 300.0, None))
        self.assertFalse(check_order(Direction.BUY, "SBER", 10, 0.0, None))


if __name__ == "__main__":
    unittest.main()
