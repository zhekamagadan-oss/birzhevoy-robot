"""Бюджеты производительности из SPEC §4 — как тесты, а не как обещания.

Тик перерисовки данных, реакция на клик, число запросов котировок и версии данных
(защита от утечек) проверяются здесь же. Тесты Qt идут через offscreen-платформу,
поэтому запускаются в обычном CI без экрана.
"""

from __future__ import annotations

import os
import time
import unittest
from datetime import datetime

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("BIRZHEVOY_DISABLE_WS", "1")

try:
    from PyQt5.QtWidgets import QApplication
    HAS_QT = True
except ImportError:              # pragma: no cover — Qt не установлен
    HAS_QT = False

from birzhevoy_robot.bcs import Quote
from birzhevoy_robot.core import Direction, Trade, TradeStatus
from birzhevoy_robot.service import TextResult
from birzhevoy_robot.worker import Feed

TICK_BUDGET_MS = 2.0
CLICK_BUDGET_MS = 50.0


def make_trades(count: int) -> list[Trade]:
    trades = []
    for index in range(count):
        trade = Trade(direction=Direction.BUY if index % 2 else Direction.SELL,
                      ticker="SBER", class_code="TQBR", lots=1, lot_size=10,
                      entry_price=300.0 + index, stop_price=295.0, take_price=310.0,
                      created_at=datetime(2025, 1, 1, 10, 0, index % 60))
        trade.exit_price = trade.entry_price + 1
        trade.status = TradeStatus.CLOSED
        trades.append(trade)
    return trades


class TestServiceBudgets(unittest.TestCase):
    """Быстрые проверки без Qt: то, что выполняется на каждый клик."""

    def setUp(self) -> None:
        from birzhevoy_robot.bcs import BcsClient
        from birzhevoy_robot.service import Plan, Service
        self.Plan = Plan
        self.service = Service(BcsClient())
        self.service.status.tradable = True

    def test_click_reaction_budget(self) -> None:
        plan = self.Plan(direction=Direction.SELL, ticker="SBER", class_code="TQBR",
                         lots=1, lot_size=10, entry_price=300.0,
                         stop_price=305.0, take_price=290.0)
        started = time.perf_counter()
        for _ in range(50):
            self.service.preview(plan)
        per_click = (time.perf_counter() - started) / 50 * 1000
        self.assertLess(per_click, CLICK_BUDGET_MS, f"проверка заявки {per_click:.2f} мс")

    def test_stats_on_large_book_budget(self) -> None:
        self.service.book.trades = make_trades(2000)
        started = time.perf_counter()
        self.service.stats()
        elapsed = (time.perf_counter() - started) * 1000
        self.assertLess(elapsed, 20.0, f"сводка по 2000 сделкам {elapsed:.2f} мс")


class TestFeedSnapshot(unittest.TestCase):
    def test_versions_grow_on_change(self) -> None:
        feed = Feed()
        before = feed.snapshot.quotes_version
        feed.update(quotes={"SBER": Quote(ticker="SBER", last=300.0)}, quotes_version=0)
        snapshot = feed.snapshot
        self.assertGreater(snapshot.quotes_version, before)
        # тот же снимок не должен требовать перерисовки
        self.assertIs(snapshot, feed.snapshot)

    def test_tick_is_fast(self) -> None:
        """Чтение снимка и решение «перерисовывать или нет» — микросекунды."""
        feed = Feed()
        feed.update(quotes={"SBER": Quote(ticker="SBER", last=300.0)}, quotes_version=0)
        started = time.perf_counter()
        for _ in range(1000):
            snapshot = feed.snapshot
            _ = snapshot.quotes_version
        elapsed = (time.perf_counter() - started) * 1000
        self.assertLess(elapsed, TICK_BUDGET_MS * 200, f"1000 тиков {elapsed:.2f} мс")


@unittest.skipUnless(HAS_QT, "PyQt5 не установлен")
class TestWidgetBudgets(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_chart_redraw_budget(self) -> None:
        from birzhevoy_robot.bcs import Candle
        from birzhevoy_robot.widgets import CandleChart, ChartLevels
        chart = CandleChart()
        chart.resize(600, 300)
        candles = [Candle(time=datetime(2025, 1, 1, 10, 0), open=300 + i, high=302 + i,
                          low=298 + i, close=301 + i) for i in range(120)]
        chart.set_candles(candles)
        chart.set_levels(ChartLevels(direction=Direction.SELL, entry=310, stop=320, take=290))
        started = time.perf_counter()
        for _ in range(20):
            chart.grab()
        per_frame = (time.perf_counter() - started) / 20 * 1000
        self.assertLess(per_frame, 60.0, f"кадр графика {per_frame:.2f} мс")

    def test_journal_render_budget(self) -> None:
        from birzhevoy_robot.widgets import JournalTable
        table = JournalTable()
        trades = make_trades(200)
        started = time.perf_counter()
        table.render_trades(trades, {"SBER": 305.0})
        elapsed = (time.perf_counter() - started) * 1000
        self.assertEqual(table.rowCount(), 200)
        self.assertLess(elapsed, 120.0, f"журнал на 200 строк {elapsed:.2f} мс")

    def test_watchlist_updates_without_rebuilding(self) -> None:
        from birzhevoy_robot.widgets import Watchlist
        watchlist = Watchlist()
        watchlist.set_instruments([(t, t, "TQBR") for t in ("SBER", "GAZP", "LKOH")])
        started = time.perf_counter()
        for index in range(100):
            watchlist.update_quotes({"SBER": Quote(ticker="SBER", last=300 + index)})
        elapsed = (time.perf_counter() - started) * 1000
        self.assertLess(elapsed, 60.0, f"100 тиков списка {elapsed:.2f} мс")

    def test_no_redraw_without_version_change(self) -> None:
        from birzhevoy_robot.widgets import CandleChart
        chart = CandleChart()
        candles = []
        chart.set_candles(candles)
        version = chart.version
        chart.set_candles(candles)      # тот же объект данных
        self.assertEqual(chart.version, version)


class TestQuoteRequestBudget(unittest.TestCase):
    def test_one_request_per_two_seconds(self) -> None:
        """≤ 1 запроса котировок в 2 с на весь список — константа worker."""
        from birzhevoy_robot import worker
        self.assertGreaterEqual(worker.QUOTE_INTERVAL, 2.0)


if __name__ == "__main__":
    unittest.main()
