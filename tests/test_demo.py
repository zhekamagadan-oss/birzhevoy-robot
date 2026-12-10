import unittest
from decimal import Decimal

from birzhevoy_robot.catalog import BY_TICKER
from birzhevoy_robot.demo import DemoMarket
from birzhevoy_robot.domain import OrderDraft, OrderType, Side


class DemoMarketTests(unittest.TestCase):
    def setUp(self):
        self.market = DemoMarket([BY_TICKER["SBER"]], seed=7)

    def test_market_buy_and_sell_change_demo_portfolio_only(self):
        instrument = BY_TICKER["SBER"]
        buy = OrderDraft(
            "SBER", Side.BUY, OrderType.MARKET, 1, client_order_id="demo-buy"
        )
        buy_report = self.market.place_order(buy, instrument)
        portfolio = self.market.portfolio()
        self.assertEqual(buy_report.quantity, instrument.lot_size)
        self.assertEqual(portfolio.holdings[0].quantity, instrument.lot_size)
        self.assertLess(portfolio.cash_free, Decimal("1000000"))

        sell = OrderDraft(
            "SBER", Side.SELL, OrderType.MARKET, 1, client_order_id="demo-sell"
        )
        self.market.place_order(sell, instrument)
        self.assertEqual(self.market.portfolio().holdings, [])

    def test_added_demo_instrument_gets_simulated_data(self):
        from birzhevoy_robot.domain import Instrument

        instrument = Instrument("TEST", "Тест", lot_size=1)
        self.market.add_instrument(instrument)
        self.assertGreater(self.market.quote("TEST")["last"], 0)
        self.assertGreater(len(self.market.candles("TEST")), 0)


if __name__ == "__main__":
    unittest.main()
