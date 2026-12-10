import unittest
from decimal import Decimal

from birzhevoy_robot.domain import (
    Instrument,
    OrderDraft,
    OrderType,
    Quote,
    Side,
    protective_levels,
    round_to_tick,
    validate_order,
)


class OrderValidationTests(unittest.TestCase):
    def setUp(self):
        self.instrument = Instrument(
            "SBER", "Сбербанк", lot_size=10, tick_size=Decimal("0.01")
        )
        self.quote = Quote(
            "SBER", last=Decimal("286.40"), bid=Decimal("286.39"), ask=Decimal("286.41")
        )

    def test_share_quantity_is_lots_times_lot_size(self):
        draft = OrderDraft("SBER", Side.BUY, OrderType.LIMIT, 3, Decimal("286.40"))
        result = validate_order(
            draft, self.instrument, self.quote, cash_available=Decimal("10000")
        )
        self.assertTrue(result.ok)
        self.assertEqual(result.quantity, 30)
        self.assertEqual(result.notional, Decimal("8592.00"))

    def test_buy_requires_enough_free_cash(self):
        draft = OrderDraft("SBER", Side.BUY, OrderType.MARKET, 4)
        result = validate_order(
            draft, self.instrument, self.quote, cash_available=Decimal("10000")
        )
        self.assertFalse(result.ok)
        self.assertIn("Недостаточно", result.message)

    def test_sell_requires_available_shares(self):
        draft = OrderDraft("SBER", Side.SELL, OrderType.LIMIT, 2, Decimal("286.40"))
        result = validate_order(draft, self.instrument, self.quote, shares_available=10)
        self.assertFalse(result.ok)
        self.assertIn("доступно 10", result.message)

    def test_limit_price_must_follow_tick(self):
        draft = OrderDraft("SBER", Side.BUY, OrderType.LIMIT, 1, Decimal("286.405"))
        result = validate_order(
            draft, self.instrument, self.quote, cash_available=Decimal("10000")
        )
        self.assertFalse(result.ok)
        self.assertIn("286.41", result.message)

    def test_market_order_uses_side_of_book_for_estimate(self):
        buy = OrderDraft("SBER", Side.BUY, OrderType.MARKET, 1)
        sell = OrderDraft("SBER", Side.SELL, OrderType.MARKET, 1)
        self.assertEqual(
            validate_order(buy, self.instrument, self.quote).estimated_price,
            Decimal("286.41"),
        )
        self.assertEqual(
            validate_order(sell, self.instrument, self.quote).estimated_price,
            Decimal("286.39"),
        )

    def test_protective_levels_reverse_for_sell(self):
        buy_stop, buy_take = protective_levels(
            Side.BUY, Decimal("100"), Decimal("1"), Decimal("2")
        )
        sell_stop, sell_take = protective_levels(
            Side.SELL, Decimal("100"), Decimal("1"), Decimal("2")
        )
        self.assertEqual((buy_stop, buy_take), (Decimal("99.00"), Decimal("102.00")))
        self.assertEqual((sell_stop, sell_take), (Decimal("101.00"), Decimal("98.00")))

    def test_wrong_stop_direction_is_rejected(self):
        draft = OrderDraft(
            "SBER",
            Side.SELL,
            OrderType.LIMIT,
            1,
            Decimal("286.40"),
            stop_price=Decimal("280"),
        )
        result = validate_order(draft, self.instrument, self.quote)
        self.assertFalse(result.ok)
        self.assertIn("стоп должен быть выше", result.message)

    def test_read_only_scope_cannot_trade(self):
        draft = OrderDraft("SBER", Side.BUY, OrderType.LIMIT, 1, Decimal("286.40"))
        result = validate_order(draft, self.instrument, self.quote, can_trade=False)
        self.assertFalse(result.ok)
        self.assertIn("права", result.message)

    def test_tick_rounding(self):
        self.assertEqual(round_to_tick("0.0259", "0.0001"), Decimal("0.025900"))
        self.assertEqual(round_to_tick("12.346", "0.01"), Decimal("12.35"))


if __name__ == "__main__":
    unittest.main()
