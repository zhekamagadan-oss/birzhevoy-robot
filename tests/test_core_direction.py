"""Направление и уровни: спецiфикация §1.1."""

from __future__ import annotations

import unittest

from birzhevoy_robot.core import Direction, distances, stop_for, take_for, valid_levels
from birzhevoy_robot.core.checks import describe_status, is_filled, is_rejected


class TestDirection(unittest.TestCase):
    def test_bcs_codes(self):
        self.assertEqual(Direction.BUY.bcs_code, "1")
        self.assertEqual(Direction.SELL.bcs_code, "2")

    def test_opposite_is_symmetric(self):
        self.assertIs(Direction.BUY.opposite, Direction.SELL)
        self.assertIs(Direction.SELL.opposite, Direction.BUY)

    def test_arrow_shows_expectation(self):
        self.assertEqual(Direction.BUY.arrow, "↑")
        self.assertEqual(Direction.SELL.arrow, "↓")

    def test_from_bcs(self):
        self.assertIs(Direction.from_bcs("1"), Direction.BUY)
        self.assertIs(Direction.from_bcs("2"), Direction.SELL)
        self.assertIs(Direction.from_bcs(2), Direction.SELL)


class TestLevels(unittest.TestCase):
    """Главная авария прошлой версии: уровни всегда считались как для покупки."""

    def test_buy_levels(self):
        self.assertAlmostEqual(stop_for(Direction.BUY, 300.0, 3.0), 297.0)
        self.assertAlmostEqual(take_for(Direction.BUY, 300.0, 6.0), 306.0)

    def test_sell_levels_are_mirrored(self):
        self.assertAlmostEqual(stop_for(Direction.SELL, 300.0, 3.0), 303.0)
        self.assertAlmostEqual(take_for(Direction.SELL, 300.0, 6.0), 294.0)

    def test_distances_are_absolute(self):
        risk, reward = distances(Direction.SELL, 300.0, 303.0, 294.0)
        self.assertAlmostEqual(risk, 3.0)
        self.assertAlmostEqual(reward, 6.0)

    def test_zero_price_gives_zero_levels(self):
        self.assertEqual(stop_for(Direction.BUY, 0.0, 5.0), 0.0)
        self.assertEqual(distances(Direction.BUY, 0.0, 1.0, 2.0), (0.0, 0.0))

    def test_validation_buy(self):
        self.assertTrue(valid_levels(Direction.BUY, 300.0, 297.0, 306.0)[0])
        self.assertFalse(valid_levels(Direction.BUY, 300.0, 303.0, 306.0)[0])
        self.assertFalse(valid_levels(Direction.BUY, 300.0, 297.0, 294.0)[0])

    def test_validation_sell(self):
        self.assertTrue(valid_levels(Direction.SELL, 300.0, 303.0, 294.0)[0])
        self.assertFalse(valid_levels(Direction.SELL, 300.0, 297.0, 294.0)[0])
        self.assertFalse(valid_levels(Direction.SELL, 300.0, 303.0, 306.0)[0])

    def test_missing_levels_are_allowed(self):
        self.assertTrue(valid_levels(Direction.BUY, 300.0, None, None)[0])
        self.assertTrue(valid_levels(Direction.SELL, 300.0, None, 290.0)[0])

    def test_zero_entry_is_rejected(self):
        ok, message = valid_levels(Direction.BUY, 0.0, 1.0, 2.0)
        self.assertFalse(ok)
        self.assertIn("входа", message)


class TestStatuses(unittest.TestCase):
    """Статусы BCS: 1 отменена, 2 исполнена, 3 активна."""

    def test_describe(self):
        self.assertEqual(describe_status("1"), "отменена")
        self.assertEqual(describe_status("2"), "исполнена")
        self.assertTrue(describe_status("3").startswith("активна"))

    def test_rejected(self):
        self.assertTrue(is_rejected("1"))
        self.assertTrue(is_rejected("4"))
        self.assertFalse(is_rejected("2"))
        self.assertFalse(is_rejected("3"))

    def test_filled(self):
        self.assertTrue(is_filled("2", 0))
        self.assertTrue(is_filled("3", 5))
        self.assertFalse(is_filled("3", 0))


if __name__ == "__main__":
    unittest.main()
