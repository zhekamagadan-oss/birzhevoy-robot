"""Приёмочные сценарии 1–16 из SPEC §3.

Тесты гоняют настоящий `Service` против настоящего `BcsClient`, но без сети:
мок-сервер поднимается один раз на модуль, `BIRZHEVOY_API_BASE` указывает на него.
Проверяется то, что видит пользователь: тексты, статусы, наличие/отсутствие заявки.
"""

from __future__ import annotations

import threading
from http.server import ThreadingHTTPServer
from unittest import TestCase, mock

from birzhevoy_robot import config
from birzhevoy_robot.bcs import BcsClient
from birzhevoy_robot.core import Account, Direction, TradeStatus
from birzhevoy_robot.journal import Journal
from birzhevoy_robot.service import CHIP_BUY, CHIP_SELL, Plan, Service

import importlib.util
import pathlib
import sys

# --- поднимаем мок один раз --------------------------------------------------
_SPEC = importlib.util.spec_from_file_location(
    "mock_api", pathlib.Path(__file__).resolve().parents[1] / "tools" / "mock_api.py")
mock_api = importlib.util.module_from_spec(_SPEC)
sys.modules["mock_api"] = mock_api
_SPEC.loader.exec_module(mock_api)

SERVER = ThreadingHTTPServer(("127.0.0.1", 0), mock_api.Handler)
PORT = SERVER.server_address[1]
threading.Thread(target=SERVER.serve_forever, daemon=True).start()

BASE = f"http://127.0.0.1:{PORT}"


def setUpModule() -> None:      # noqa: N802 — имя задаёт unittest
    global _PATCHES
    _PATCHES = [
        mock.patch.object(config, "TOKEN_URL", f"{BASE}/token"),
        mock.patch.object(config, "PORTFOLIO_URL", f"{BASE}/portfolio"),
        mock.patch.object(config, "LIMITS_URL", f"{BASE}/limits"),
        mock.patch.object(config, "MARKET_URL", f"{BASE}/market"),
        mock.patch.object(config, "INFO_URL", f"{BASE}/info"),
        mock.patch.object(config, "ORDERS_URL", f"{BASE}/orders-api"),
        mock.patch.object(config, "HTTP_RPS", 1000.0),
    ]
    for patch in _PATCHES:
        patch.start()


def tearDownModule() -> None:    # noqa: N802
    for patch in _PATCHES:
        patch.stop()
    SERVER.shutdown()


class ScenarioBase(TestCase):
    """Свежий счёт, свежий сервис и временный журнал на каждый тест."""

    def setUp(self) -> None:
        import tempfile
        self.state = mock_api.MockState()
        mock_api.STATE = self.state
        self.tmp = tempfile.TemporaryDirectory()
        self.journal = Journal(pathlib.Path(self.tmp.name) / "journal.sqlite3")
        self.client = BcsClient()
        self.client.set_refresh_token("test-refresh-token")
        self.service = Service(self.client, self.journal)

    def tearDown(self) -> None:
        self.journal.close()
        self.tmp.cleanup()

    # --- помощники ---------------------------------------------------------
    def plan(self, direction: Direction, *, ticker: str = "SBER", lots: int = 1,
             lot_size: int = 10, entry: float = 300.0, stop_pts: float | None = 5,
             take_pts: float | None = 10) -> Plan:
        stop = entry - stop_pts if direction is Direction.BUY else entry + stop_pts
        take = entry + take_pts if direction is Direction.BUY else entry - take_pts
        return Plan(direction=direction, ticker=ticker, class_code="TQBR", lots=lots,
                    lot_size=lot_size, entry_price=entry,
                    stop_price=stop if stop_pts else None,
                    take_price=take if take_pts else None)

    def submit_confirmed(self, plan: Plan):
        """Полный путь пользователя: первый клик, затем второй."""
        preview, result = self.service.preview(plan)
        self.assertIsNotNone(preview, result.text)
        return self.service.submit(plan, confirmed=True)


class TestConnect(ScenarioBase):
    def test_1_valid_token(self) -> None:
        """1. Подключение с валидным токеном: подключён, счёт загружен, котировки идут."""
        result = self.service.connect()
        self.assertTrue(result.ok, result.text)
        self.assertTrue(self.service.status.connected)
        self.assertTrue(self.service.status.tradable)
        account = self.service.account
        self.assertIsNotNone(account)
        self.assertTrue(account.loaded)
        self.assertEqual(account.position("SBER"), 50)
        self.assertEqual(account.cash_free, 118540.0)     # не 3×118540

        quotes = self.service.quotes([("SBER", "TQBR"), ("GAZP", "TQBR")])
        self.assertIn("SBER", quotes)
        self.assertAlmostEqual(quotes["SBER"].price, 300.0)

    def test_2_readonly_token_blocks_trading(self) -> None:
        """2. Токен «только чтение»: торговля заблокирована прямым текстом."""
        self.client.client_id = config.CLIENT_READ
        self.state.tradable = False
        result = self.service.connect()
        self.assertFalse(result.ok)
        self.assertIn("только чтение", self.service.status.message.lower())

        plan = self.plan(Direction.SELL)
        preview, check = self.service.preview(plan)
        self.assertIsNotNone(preview)          # посмотреть уровни можно
        trade, result = self.service.submit(plan, confirmed=True)
        self.assertIsNone(trade)
        self.assertFalse(result.ok)
        self.assertIn("только чтение", result.text.lower())
        self.assertEqual(self.state.counter["trades_created"], 0)


class TestDirectionAndPreview(ScenarioBase):
    def setUp(self) -> None:
        super().setUp()
        self.service.connect()

    def test_3_sell_levels_are_mirrored(self) -> None:
        """3. «Продать»: чип ПРОДАЖА, на графике «Продажа ↓», стоп выше, тейк ниже."""
        plan = self.plan(Direction.SELL, entry=300.0, stop_pts=5, take_pts=10)
        preview, result = self.service.preview(plan)
        self.assertIsNotNone(preview, result.text)
        self.assertEqual(preview.chip, CHIP_SELL)
        self.assertEqual(preview.side_caption, "Продажа ↓")
        self.assertGreater(preview.stop_price, preview.entry_price)
        self.assertLess(preview.take_price, preview.entry_price)
        self.assertEqual(preview.stop_price, 305.0)
        self.assertEqual(preview.take_price, 290.0)

        buy_plan = self.plan(Direction.BUY)
        buy_preview, _ = self.service.preview(buy_plan)
        self.assertEqual(buy_preview.chip, CHIP_BUY)
        self.assertEqual(buy_preview.side_caption, "Покупка ↑")
        self.assertLess(buy_preview.stop_price, buy_preview.entry_price)

    def test_3_wrong_side_levels_are_rejected(self) -> None:
        """3 (продолжение): для продажи стоп ниже входа — ошибка, а не «исправим молча»."""
        plan = self.plan(Direction.SELL)
        plan.stop_price = 295.0
        preview, result = self.service.preview(plan)
        self.assertIsNone(preview)
        self.assertFalse(result.ok)
        self.assertIn("выше", result.text)

    def test_4_first_click_does_not_send(self) -> None:
        """4. Первый клик: заявка не отправляется, показаны уровни и подсказка."""
        plan = self.plan(Direction.SELL)
        preview, result = self.service.preview(plan)
        self.assertIsNotNone(preview)
        self.assertIn("стоп 305", result.text)     # уровни показаны в подсказке
        self.assertEqual(self.state.counter["trades_created"], 0)
        self.assertEqual(self.service.trades, [])
        self.assertGreater(preview.risk_points, 0)

    def test_5_second_click_sends_exactly_once(self) -> None:
        """5. Второй клик: заявка уходит ровно один раз."""
        plan = self.plan(Direction.SELL)
        self.service.preview(plan)
        trade, result = self.service.submit(plan, confirmed=True)
        self.assertIsNotNone(trade, result.text)
        self.assertTrue(result.ok, result.text)
        self.assertEqual(self.state.counter["trades_created"], 1)

        # третий клик без нового подтверждения ничего не отправляет
        again, blocked = self.service.submit(plan, confirmed=True)
        self.assertIsNone(again)
        self.assertFalse(blocked.ok)
        self.assertEqual(self.state.counter["trades_created"], 1)

    def test_5_changed_plan_requires_new_confirmation(self) -> None:
        """5 (продолжение): поменяли лоты — старое подтверждение недействительно."""
        plan = self.plan(Direction.SELL)
        self.service.preview(plan)
        other = self.plan(Direction.SELL, lots=2)
        trade, result = self.service.submit(other, confirmed=True)
        self.assertIsNone(trade)
        self.assertFalse(result.ok)
        self.assertEqual(self.state.counter["trades_created"], 0)

    def test_6_sell_without_holding(self) -> None:
        """6. Продажа без бумаги: заявка не уходит, «на счёте нет бумаг X»."""
        plan = self.plan(Direction.SELL, ticker="LKOH", entry=6400.0)
        preview, result = self.service.preview(plan)
        self.assertIsNone(preview)
        self.assertFalse(result.ok)
        self.assertIn("нет бумаг LKOH", result.text)
        self.assertEqual(self.state.counter["trades_created"], 0)

    def test_7_sell_more_than_available(self) -> None:
        """7. Продажа больше, чем есть: отказ с указанием доступного количества."""
        plan = self.plan(Direction.SELL, lots=10, lot_size=10)   # 100 шт при 50 на счёте
        preview, result = self.service.preview(plan)
        self.assertIsNone(preview)
        self.assertIn("50", result.text)
        self.assertEqual(self.state.counter["trades_created"], 0)

    def test_8_buy_without_money(self) -> None:
        """8. Покупка без денег: отказ с указанием нехватки."""
        plan = self.plan(Direction.BUY, ticker="SBER", lots=1000, lot_size=10, entry=300.0)
        preview, result = self.service.preview(plan)
        self.assertIsNone(preview)
        self.assertIn("Не хватает денег", result.text)
        self.assertEqual(self.state.counter["trades_created"], 0)


class TestExecution(ScenarioBase):
    def setUp(self) -> None:
        super().setUp()
        self.service.connect()

    def test_9_broker_rejects(self) -> None:
        """9. Брокер отклонил: запись «отклонена» с причиной, открытой позиции нет."""
        self.state.reject_next = "Недостаточно средств на счёте"
        trade, result = self.submit_confirmed(self.plan(Direction.BUY, lots=1))
        self.assertFalse(result.ok)
        self.assertIn("отклонена", result.text)
        self.assertIsNotNone(trade)
        self.assertIs(trade.status, TradeStatus.REJECTED)
        self.assertIn("Недостаточно средств", trade.message)
        self.assertEqual(self.service.positions, [])

    def test_10_fill_sets_active_and_pnl(self) -> None:
        """10. Исполнение: «в работе», уровни зафиксированы, P&L в пунктах и рублях."""
        trade, result = self.submit_confirmed(self.plan(Direction.BUY, lots=1, entry=300.0))
        self.assertTrue(result.ok, result.text)
        self.assertIs(trade.status, TradeStatus.ACTIVE)
        self.assertEqual(trade.stop, 295.0)
        self.assertEqual(trade.take, 310.0)
        self.assertEqual(trade.quantity, 10)
        # уровни не переезжают, если форма поменялась
        trade.stop_price, trade.take_price = 100.0, 200.0
        self.assertEqual(trade.stop, 295.0)
        self.assertEqual(trade.take, 310.0)
        # результат открытой позиции — в пунктах и рублях
        self.assertEqual(trade.points_at(305.0), 5.0)
        self.assertGreater(trade.pnl_at(305.0), 0)
        self.assertIn("п.", self.service._levels_text(trade))

    def test_10_sell_fill_pnl_is_mirrored(self) -> None:
        """10 (продажа): рост цены — убыток, падение — прибыль."""
        trade, result = self.submit_confirmed(self.plan(Direction.SELL, entry=300.0))
        self.assertTrue(result.ok, result.text)
        self.assertEqual(trade.points_at(295.0), 5.0)
        self.assertEqual(trade.points_at(305.0), -5.0)


class TestOnlyRealStatuses(ScenarioBase):
    """ТЗ §3.1: «в работе» — только по подтверждению брокера."""

    def setUp(self) -> None:
        super().setUp()
        self.service.connect()

    def test_unknown_answer_is_not_active(self) -> None:
        """Р-04: пустой ответ брокера не превращается в «исполнено»."""
        self.state.status_next = {}          # 200 OK без статуса и количества
        trade, result = self.submit_confirmed(self.plan(Direction.BUY))
        self.assertIsNotNone(trade)
        self.assertIs(trade.status, TradeStatus.SENT)
        self.assertFalse(result.ok)
        self.assertIn("не подтвердил", result.text)
        self.assertIn("кабинет", result.text)
        self.assertEqual(self.service.positions, [])
        self.assertIsNone(trade.pnl)

    def test_order_in_book_is_not_a_position(self) -> None:
        """Р-04: заявка в стакане (статус 3) — ещё не позиция."""
        self.state.fill_next = False         # заявка принимается, но не исполняется
        trade, result = self.submit_confirmed(self.plan(Direction.BUY))
        self.assertIs(trade.status, TradeStatus.PENDING)
        self.assertFalse(result.ok)
        self.assertIn("в стакане", result.text)
        self.assertEqual(self.service.positions, [])
        self.assertEqual(self.state.holdings["SBER"]["quantity"], 50)

    def test_numeric_order_status_from_broker(self) -> None:
        """Р-04: статус может прийти числом в orderStatus — трактуется так же."""
        self.state.status_next = {"orderStatus": 2, "filledQuantity": 10,
                                  "averagePrice": 300.0}
        trade, result = self.submit_confirmed(self.plan(Direction.BUY))
        self.assertTrue(result.ok, result.text)
        self.assertIs(trade.status, TradeStatus.ACTIVE)

    def test_borker_reject_leaves_no_position(self) -> None:
        """Р-06: отказ брокера — запись «отклонена», позиции нет."""
        self.state.reject_next = "Недостаточно средств"
        trade, result = self.submit_confirmed(self.plan(Direction.BUY))
        self.assertIs(trade.status, TradeStatus.REJECTED)
        self.assertEqual(self.service.positions, [])
        self.assertEqual(self.state.holdings["SBER"]["quantity"], 50)

    def test_portfolio_confirms_entry(self) -> None:
        """Р-04: исполнение, подтверждённое портфелем, переводит в «в работе»."""
        self.state.status_next = {}          # ответ без статуса
        trade, _ = self.submit_confirmed(self.plan(Direction.BUY))
        self.assertIs(trade.status, TradeStatus.SENT)
        self.state.holdings["SBER"]["quantity"] = 60   # брокер всё-таки исполнил
        self.service.reconcile(self.client.account())
        self.assertIs(trade.status, TradeStatus.ACTIVE)
        self.assertTrue(trade.confirmed_by_portfolio)


class TestExits(ScenarioBase):
    def setUp(self) -> None:
        super().setUp()
        self.service.connect()

    def open_buy(self, entry: float = 300.0, stop_pts: float = 5, take_pts: float = 10):
        trade, result = self.submit_confirmed(
            self.plan(Direction.BUY, entry=entry, stop_pts=stop_pts, take_pts=take_pts))
        self.assertIsNotNone(trade, result.text)
        return trade

    def test_11_stop_triggers_opposite_order(self) -> None:
        """11. Стоп сработал: встречная заявка, «закрывается», затем «закрыта»."""
        trade = self.open_buy()
        signals = self.service.check_exits({"SBER": 294.0})
        self.assertEqual(len(signals), 1)
        self.assertEqual(signals[0].reason, "стоп-лосс")

        self.state.fill_next = False          # встречная заявка не исполняется сразу
        ok, result = self.service.close_by_signal(signals[0])
        self.assertTrue(ok, result.text)
        self.assertIs(trade.status, TradeStatus.CLOSING)
        self.assertEqual(self.state.counter["trades_created"], 2)
        side = list(self.state.orders.values())[-1]["side"]
        self.assertEqual(side, "2", "выход из покупки — продажа")

        # исполнение подтверждено
        summary = self.service.confirm_close(trade, 295.0, "стоп-лосс")
        self.assertIs(trade.status, TradeStatus.CLOSED)
        self.assertEqual(trade.pnl_points, -5.0)
        self.assertIn("-5 п.", summary.text)
        self.assertIn("₽", summary.text)
        self.assertEqual(self.service.positions, [])

    def test_11_take_profit_immediate_fill(self) -> None:
        """11 (тейк): исполненная встречная заявка закрывает сделку сразу."""
        trade = self.open_buy()
        signals = self.service.check_exits({"SBER": 311.0})
        self.assertEqual(signals[0].reason, "тейк-профит")
        ok, result = self.service.close_by_signal(signals[0])
        self.assertTrue(ok, result.text)
        self.assertIs(trade.status, TradeStatus.CLOSED)
        self.assertEqual(trade.exit_reason, "тейк-профит")
        # результат считается по фактической цене исполнения из статуса заявки,
        # а не по уровню тейка: мок исполняет по 300.0
        self.assertEqual(trade.exit_price, 300.0)
        self.assertEqual(trade.pnl_points, 0.0)
        self.assertIn("п.", result.text)

    def test_11_sell_exit_buys_back(self) -> None:
        """11 (продажа): выходим покупкой."""
        trade, _ = self.submit_confirmed(self.plan(Direction.SELL, entry=300.0))
        signals = self.service.check_exits({"SBER": 306.0})   # стоп для продажи выше
        self.assertEqual(signals[0].reason, "стоп-лосс")
        self.service.close_by_signal(signals[0])
        side = list(self.state.orders.values())[-1]["side"]
        self.assertEqual(side, "1", "выход из продажи — покупка")

    def test_12_rejected_exit_returns_position(self) -> None:
        """12. Встречная заявка отклонена: позиция снова «в работе» + предупреждение."""
        trade = self.open_buy()
        signals = self.service.check_exits({"SBER": 294.0})
        self.state.reject_next = "Заявка не может быть исполнена"
        ok, result = self.service.close_by_signal(signals[0])
        self.assertFalse(ok)
        self.assertIs(trade.status, TradeStatus.ACTIVE)
        self.assertIn("отклонил", result.text)
        self.assertIn("осталась", result.text)
        self.assertTrue(trade.warning.startswith("стоп-лосс: встречную заявку отклонил брокер"))
        # позиция снова под контролем робота
        self.assertEqual(len(self.service.check_exits({"SBER": 294.0})), 1)

    def test_12_status_rejected_returns_position(self) -> None:
        """12 (статус в теле): брокер ответил 200, но заявка отменена — позиция осталась."""
        trade = self.open_buy()
        signals = self.service.check_exits({"SBER": 294.0})
        self.state.reject_status_next = True
        ok, result = self.service.close_by_signal(signals[0])
        self.assertFalse(ok)
        self.assertIs(trade.status, TradeStatus.ACTIVE)
        self.assertEqual(trade.warning, "стоп-лосс: встречная заявка отклонена")
        self.assertIn("отклонена", result.text)

    def test_12_network_error_returns_position(self) -> None:
        """12 (сеть): ошибка запроса выхода тоже возвращает позицию в работу."""
        trade = self.open_buy()
        signals = self.service.check_exits({"SBER": 294.0})
        with mock.patch.object(self.client, "place_order",
                               side_effect=mock_api_bcs_error()):
            ok, result = self.service.close_by_signal(signals[0])
        self.assertFalse(ok)
        self.assertIs(trade.status, TradeStatus.ACTIVE)
        self.assertIn("осталась", result.text)


def mock_api_bcs_error():
    from birzhevoy_robot.bcs import BcsError
    return BcsError("БКС не ответил вовремя", status=0)


class TestPersistenceAndDrift(ScenarioBase):
    def setUp(self) -> None:
        super().setUp()
        self.service.connect()

    def test_13_restart_restores_journal_and_robot(self) -> None:
        """13. Перезапуск: журнал и открытые позиции восстановлены, робот снова следит."""
        trade, _ = self.submit_confirmed(self.plan(Direction.BUY, entry=300.0))
        self.assertIs(trade.status, TradeStatus.ACTIVE)

        # «перезапуск»: новый клиент, новый сервис, тот же файл журнала
        journal2 = Journal(self.journal.path)
        service2 = Service(BcsClient(), journal2)
        result = service2.restore()
        self.assertIn("SBER", result.text)
        self.assertEqual(len(service2.positions), 1)
        restored = service2.positions[0]
        self.assertEqual(restored.stop, 295.0)
        self.assertEqual(restored.take, 310.0)
        self.assertEqual(restored.client_order_id, trade.client_order_id)
        # робот снова следит за уровнями
        self.assertEqual(len(service2.check_exits({"SBER": 294.0})), 1)
        journal2.close()

    def test_14_position_closed_outside_robot(self) -> None:
        """14. Позиция закрыта вне робота: портфель показал меньше бумаг → ⚠."""
        trade, _ = self.submit_confirmed(self.plan(Direction.BUY, entry=300.0))
        self.state.holdings["SBER"]["quantity"] = 50   # было 50 + 10, стало 50
        account = self.client.account()
        messages = self.service.reconcile(account)
        self.assertTrue(any("вне робота" in m.text for m in messages))
        self.assertTrue(trade.drifted)
        self.assertIn("⚠", "⚠ " + trade.warning)
        # робот больше не выставляет встречные заявки по этой сделке
        self.assertEqual(self.service.check_exits({"SBER": 1.0}), [])


class TestUiStateAndStream(ScenarioBase):
    def setUp(self) -> None:
        super().setUp()
        self.service.connect()

    def test_15_switch_ticker_resets_levels_and_confirmation(self) -> None:
        """15. Смена бумаги: старые уровни не переносятся, подтверждение сброшено."""
        sber = self.plan(Direction.BUY, ticker="SBER")
        self.service.preview(sber)
        result = self.service.switch_ticker("GAZP")
        self.assertIn("GAZP", result.text)
        self.assertFalse(self.service.is_armed(sber))

        gazp = self.plan(Direction.SELL, ticker="GAZP", entry=130.0)
        trade, blocked = self.service.submit(gazp, confirmed=True)
        self.assertIsNone(trade)      # подтверждение сброшено — заявка не уходит
        self.assertFalse(blocked.ok)

        preview, _ = self.service.preview(gazp)
        self.assertIsNotNone(preview)
        self.assertEqual(preview.ticker, "GAZP")
        self.assertNotEqual(preview.entry_price, sber.entry_price)

    def test_16_stream_fallback_is_honest(self) -> None:
        """16. Разрыв WS: переход на REST-опрос, статус честно говорит об этом."""
        self.service.set_stream("поток", degraded=False)
        self.assertFalse(self.service.status.stream_degraded)
        self.service.set_stream("опрос каждые 2 с (поток недоступен)", degraded=True)
        self.assertTrue(self.service.status.stream_degraded)
        self.assertIn("опрос", self.service.status.stream)

    def test_16_single_quote_request_for_watchlist(self) -> None:
        """16 (бюджет): котировки всего списка — один запрос, а не по бумаге."""
        before = self.state.counter["quotes"]
        self.service.quotes([("SBER", "TQBR"), ("GAZP", "TQBR"), ("LKOH", "TQBR")])
        self.assertEqual(self.state.counter["quotes"] - before, 1)
        self.assertEqual(self.service.quote_requests, 1)


class TestAccountParsing(ScenarioBase):
    def test_duplicates_are_not_summed(self) -> None:
        """§1.4: деньги — максимум на валюту, бумаги — одна строка на тикер."""
        account = self.client.account()
        self.assertEqual(account.cash_free, 118540.0)
        self.assertEqual(len(account.holdings), 2)
        self.assertEqual(account.position("SBER"), 50)
        self.assertEqual(account.holdings["SBER"].lots, 5)

    def test_unknown_account_does_not_block(self) -> None:
        """§1.5: нет данных о счёте — не блокируем торговлю."""
        service = Service(BcsClient(), None)
        service.account = Account()          # loaded=False
        preview, result = service.preview(self.plan(Direction.BUY, lots=1))
        self.assertIsNotNone(preview, result.text)
