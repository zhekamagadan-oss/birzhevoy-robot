"""Сценарии приложения — единственное место, где «нажатие кнопки» превращается в действие.

Ни Qt, ни прямых сетевых вызовов: сюда приходят клиент БКС, журнал и книга сделок,
отсюда наружу уходят решения (TextResult) и меняется состояние книги.

Каждый сценарий из SPEC §3 реализован методом этого класса и проверен тестом
`tests/test_scenarios.py`. Интерфейс не принимает решений — он показывает то,
что вернул сценарий.
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from typing import Iterable, Optional

from .core import (Account, Direction, ExitSignal, Trade, TradeBook, TradeStatus,
                   TransitionError, check_order, describe_status,
                   is_rejected, stop_for, take_for, valid_levels)
from .journal import Journal
from .bcs import BcsClient, BcsError, OrderReport, Quote

# --- что показывать пользователю ---------------------------------------------

CHIP_BUY = "ПОКУПКА"
CHIP_SELL = "ПРОДАЖА"


@dataclass(frozen=True)
class TextResult:
    """Результат действия: короткий текст и признак успеха."""

    text: str
    ok: bool = True

    def __bool__(self) -> bool:
        return self.ok


@dataclass(frozen=True)
class OrderPreview:
    """Что увидит пользователь после первого клика по кнопке сделки (сценарий 4)."""

    direction: Direction
    ticker: str
    lots: int
    lot_size: int
    entry_price: float
    stop_price: Optional[float]
    take_price: Optional[float]
    quantity: int
    risk_points: float
    reward_points: float
    risk_money: float
    notional: float
    hint: str

    @property
    def chip(self) -> str:
        return CHIP_BUY if self.direction is Direction.BUY else CHIP_SELL

    @property
    def side_caption(self) -> str:
        """Подпись на графике: «Покупка ↑» / «Продажа ↓» (сценарий 3)."""
        return f"{self.direction.title} {self.direction.arrow}"


@dataclass
class Plan:
    """Параметры сделки, снятые с формы в момент первого клика."""

    direction: Direction
    ticker: str
    class_code: str
    lots: int
    lot_size: int
    entry_price: float
    stop_price: Optional[float] = None
    take_price: Optional[float] = None
    limit: bool = False
    price: Optional[float] = None

    @property
    def quantity(self) -> int:
        return int(self.lots) * int(self.lot_size)


# --- сервис ------------------------------------------------------------------

@dataclass
class RobotStatus:
    """Честное состояние связи: кто подключён, что с потоком данных."""

    connected: bool = False
    tradable: bool = True
    account_names: list[str] = field(default_factory=list)
    message: str = ""
    stream: str = ""          # «поток», «опрос каждые 2 с», «отключено»
    stream_degraded: bool = False


class Service:
    """Действия пользователя и робота поверх клиента, счёта и журнала."""

    def __init__(self, client: BcsClient, journal: Optional[Journal] = None,
                 book: Optional[TradeBook] = None):
        self.client = client
        self.journal = journal
        self.book = book or TradeBook(journal.load() if journal else None)
        self.account: Optional[Account] = None
        self.status = RobotStatus()
        self.last_quotes: dict[str, Quote] = {}
        self._lock = threading.RLock()
        self._armed: Optional[Plan] = None       # подтверждённый первым кликом план
        # счётчики для мока и диагностики
        self.quote_requests = 0

    # --- служебное ------------------------------------------------------------
    def _persist(self, trade: Trade) -> Trade:
        if self.journal:
            self.journal.save(trade)
        return trade

    def _add(self, trade: Trade) -> Trade:
        with self._lock:
            self.book.add(trade)
        return self._persist(trade)

    @property
    def trades(self) -> list[Trade]:
        return list(self.book.trades)

    @property
    def positions(self) -> list[Trade]:
        return self.book.positions

    def find(self, client_order_id: str) -> Optional[Trade]:
        return self.book.find(client_order_id)

    # --- 1–2. подключение -----------------------------------------------------
    def connect(self) -> TextResult:
        """Сценарий 1 и 2: подключиться и честно сказать, что можно делать."""
        try:
            info = self.client.check_connection()
        except BcsError as exc:
            self.status = RobotStatus(connected=False, message=str(exc))
            return TextResult(str(exc), ok=False)
        self.status.connected = True
        self.status.account_names = list(info.accounts)
        self.status.tradable = self.client.is_tradable
        if not self.status.tradable:
            self.status.message = ("Подключён токен «только чтение»: котировки и портфель "
                                   "работают, торговля заблокирована. Нужен токен с правом торговли.")
            return TextResult(self.status.message, ok=False)
        self.status.message = "Подключено к БКС"
        try:
            self.refresh_account()
        except BcsError as exc:
            return TextResult(f"Подключено, но счёт не загружен: {exc}", ok=False)
        return TextResult("Подключено, счёт загружен")

    def refresh_account(self) -> Account:
        account = self.client.account()
        self.account = account
        return account

    def set_stream(self, text: str, *, degraded: bool = False) -> None:
        """Честная надпись про поток данных (сценарий 16)."""
        self.status.stream = text
        self.status.stream_degraded = degraded

    # --- 3, 4. направление и предпросмотр -------------------------------------
    def levels_for(self, direction: Direction, entry: float, points: float) -> tuple[float, float]:
        """Стоп и тейк для направления: покупка — стоп ниже, продажа — выше."""
        return stop_for(direction, entry, points), take_for(direction, entry, points)

    def preview(self, plan: Plan) -> tuple[Optional[OrderPreview], TextResult]:
        """Первый клик: ничего не отправляем, показываем уровни и подсказку."""
        problems = self._validate(plan)
        if problems is not None:
            return None, problems
        verdict = check_order(plan.direction, plan.ticker, plan.quantity,
                              plan.price or plan.entry_price, self.account)
        if not verdict.ok:
            return None, TextResult(verdict.reason, ok=False)

        stop, take = plan.stop_price, plan.take_price
        ok, reason = valid_levels(plan.direction, plan.entry_price, stop, take)
        if not ok:
            return None, TextResult(reason, ok=False)

        trade = Trade(direction=plan.direction, ticker=plan.ticker, class_code=plan.class_code,
                      lots=plan.lots, lot_size=plan.lot_size, entry_price=plan.entry_price,
                      stop_price=stop, take_price=take)
        hint = self._hint(plan, trade)
        preview = OrderPreview(
            direction=plan.direction, ticker=plan.ticker.upper(), lots=plan.lots,
            lot_size=plan.lot_size, entry_price=trade.entry_actual,
            stop_price=trade.stop, take_price=trade.take, quantity=trade.quantity,
            risk_points=trade.risk_points, reward_points=trade.reward_points,
            risk_money=trade.risk_money, notional=trade.notional, hint=hint,
        )
        with self._lock:
            self._armed = plan
        return preview, TextResult(hint)

    @staticmethod
    def _hint(plan: Plan, trade: Trade) -> str:
        chip = CHIP_BUY if plan.direction is Direction.BUY else CHIP_SELL
        parts = [f"{chip}: {trade.quantity} шт {trade.ticker.upper()}"]
        parts.append(f"вход {trade.entry_price:g}")
        if trade.stop:
            parts.append(f"стоп {trade.stop:g} (−{trade.risk_points:g} п.)")
        if trade.take:
            parts.append(f"тейк {trade.take:g} (+{trade.reward_points:g} п.)")
        return ", ".join(parts)

    def _validate(self, plan: Plan) -> Optional[TextResult]:
        if plan.quantity <= 0:
            return TextResult("Количество должно быть больше нуля", ok=False)
        if plan.entry_price <= 0:
            return TextResult("Не известна цена — дождитесь котировки", ok=False)
        if not plan.ticker.strip():
            return TextResult("Не выбрана бумага", ok=False)
        return None

    def is_armed(self, plan: Plan) -> bool:
        """Второй клик должен повторить ровно тот же план, что был подтверждён."""
        armed = self._armed
        if armed is None:
            return False
        return (armed.direction is plan.direction and armed.ticker.upper() == plan.ticker.upper()
                and armed.lots == plan.lots and armed.lot_size == plan.lot_size
                and abs(armed.entry_price - plan.entry_price) < 1e-9)

    def disarm(self) -> None:
        with self._lock:
            self._armed = None

    # --- 5–10. отправка заявки -----------------------------------------------
    def submit(self, plan: Plan, *, confirmed: bool) -> tuple[Optional[Trade], TextResult]:
        """Второй клик: отправляем ровно одну заявку.

        `confirmed` — пользователь уже видел предпросмотр. Без подтверждения заявка
        не уходит никогда: это и есть защита от случайного клика.
        """
        if not confirmed or not self.is_armed(plan):
            return None, TextResult("Сначала проверьте уровни: одно нажатие показывает, "
                                    "второе отправляет.", ok=False)
        self.disarm()
        problems = self._validate(plan)
        if problems is not None:
            return None, problems
        if not self.status.tradable:
            return None, TextResult(self.status.message or "Торговля недоступна: токен только для чтения", ok=False)
        verdict = check_order(plan.direction, plan.ticker, plan.quantity,
                              plan.price or plan.entry_price, self.account)
        if not verdict.ok:
            return None, TextResult(verdict.reason, ok=False)

        trade = Trade(direction=plan.direction, ticker=plan.ticker.upper(),
                      class_code=plan.class_code, lots=plan.lots, lot_size=plan.lot_size,
                      entry_price=plan.entry_price, stop_price=plan.stop_price,
                      take_price=plan.take_price,
                      account=", ".join(self.status.account_names),
                      baseline_position=self.account.position(plan.ticker) if self.account else 0.0)
        self._add(trade)
        try:
            report = self.client.place_order(
                direction=trade.direction, ticker=trade.ticker, class_code=trade.class_code,
                quantity=trade.quantity, limit=plan.limit, price=plan.price,
                client_order_id=trade.client_order_id)
        except BcsError as exc:
            trade.move_to(TradeStatus.REJECTED, message=str(exc))
            self._persist(trade)
            return trade, TextResult(f"Заявка отклонена: {exc}", ok=False)

        return self._apply_report(trade, report)

    def _apply_report(self, trade: Trade, report: OrderReport) -> tuple[Trade, TextResult]:
        """Перевести сделку по ответу брокера.

        Правило (ТЗ Р-04): «в работе» — только по подтверждению. Статус 2/11 или
        положительное исполненное количество. Заявка, стоящая в стакане (3), — это
        ещё не позиция: бумаги на счёте нет.
        """
        if report.client_order_id:
            trade.client_order_id = report.client_order_id
        if report.average_price:
            trade.filled_price = report.average_price
        if is_rejected(report.status):
            reason = (self.client.last_sync_error or "брокер вернул статус "
                      f"«{describe_status(report.status)}»")
            trade.move_to(TradeStatus.REJECTED, message=reason)
            self._persist(trade)
            return trade, TextResult(f"Заявка отклонена: {reason}", ok=False)

        filled = report.filled_quantity > 0 or report.status in {"2", "11"}
        if filled:
            if not trade.filled_price:
                trade.filled_price = report.average_price or trade.entry_price
            trade.move_to(TradeStatus.ACTIVE, message="исполнена")
            self._persist(trade)
            return trade, TextResult(f"{trade.ticker}: исполнена, в работе. "
                                     f"{self._levels_text(trade)}")
        if report.status == "3":
            trade.move_to(TradeStatus.PENDING, message="выставлена в стакан, ждём исполнения")
            self._persist(trade)
            return trade, TextResult(f"{trade.ticker}: заявка у брокера в стакане, "
                                     f"исполнения пока нет", ok=False)
        # ответ без статуса: заявка могла уйти, но подтверждения нет
        self._persist(trade)
        return trade, TextResult(self._unknown_text(trade), ok=False)

    @staticmethod
    def _unknown_text(trade: Trade) -> str:
        return (f"{trade.ticker}: заявка отправлена, но брокер не подтвердил статус. "
                f"Проверьте заявку в кабинете БКС — повторно не отправляйте.")

    @staticmethod
    def _levels_text(trade: Trade) -> str:
        parts = []
        if trade.stop:
            parts.append(f"стоп {trade.stop:g}")
        if trade.take:
            parts.append(f"тейк {trade.take:g}")
        parts.append(f"риск {trade.risk_points:g} п. ({trade.risk_money:,.0f} ₽)".replace(",", " "))
        return ", ".join(parts)

    # --- 10, 14. сверка с портфелем ------------------------------------------
    def reconcile(self, account: Optional[Account] = None) -> list[TextResult]:
        """Сверить открытые сделки с реальным счётом.

        Позиция закрыта вне робота → помечаем ⚠ и снимаем с контроля (сценарий 14).
        Исполнение входа подтверждено портфелем → сделка переходит в «в работе».
        """
        account = account or self.account
        if account is None or not account.loaded:
            return []
        results: list[TextResult] = []
        with self._lock:
            trades = list(self.book.active)
        for trade in trades:
            if trade.status.is_unconfirmed:
                change = trade.position_change
                have = account.position(trade.ticker)
                expected = trade.baseline_position + change
                arrived = (have >= expected - 0.5) if change > 0 else (have <= expected + 0.5)
                if arrived and abs(change) > 0:
                    trade.move_to(TradeStatus.ACTIVE, message="исполнена (подтверждено портфелем)")
                    trade.confirmed_by_portfolio = True
                    results.append(TextResult(f"{trade.ticker}: исполнена, в работе"))
                    self._persist(trade)
                continue
            if trade.status is not TradeStatus.ACTIVE:
                continue
            have = account.position(trade.ticker)
            if trade.direction is Direction.BUY:
                expected = trade.baseline_position + trade.quantity
                if have < expected - 0.5:
                    trade.drifted = True
                    trade.warning = (f"На счёте {have:g} шт {trade.ticker}, робот ожидал "
                                     f"{expected:g} шт — позиция закрыта вне робота")
                    results.append(TextResult(trade.warning, ok=False))
                    self._persist(trade)
            else:
                expected = trade.baseline_position - trade.quantity
                if have > expected + 0.5 or have <= trade.quantity - 0.5:
                    trade.drifted = True
                    trade.warning = (f"На счёте {have:g} шт {trade.ticker}, робот ожидал "
                                     f"{expected:g} шт — позиция изменилась вне робота")
                    results.append(TextResult(trade.warning, ok=False))
                    self._persist(trade)
        return results

    # --- 11–12. выход --------------------------------------------------------
    def check_exits(self, prices: dict[str, float]) -> list[ExitSignal]:
        signals: list[ExitSignal] = []
        for ticker, price in prices.items():
            signals.extend(self.book.check_exits(price, ticker))
        return signals

    def close_by_signal(self, signal: ExitSignal) -> tuple[bool, TextResult]:
        """Стоп/тейк сработал: выставить встречную заявку (сценарий 11)."""
        trade = signal.trade
        if trade.status is not TradeStatus.ACTIVE:
            return False, TextResult("Сделка уже не в работе", ok=False)
        if not trade.exit_order_id:
            trade.exit_order_id = str(uuid.uuid4())
        try:
            trade.move_to(TradeStatus.CLOSING, message=f"{signal.reason}: выставляю встречную заявку")
        except TransitionError as exc:
            return False, TextResult(str(exc), ok=False)
        self._persist(trade)
        direction = trade.direction.opposite
        try:
            report = self.client.place_order(
                direction=direction, ticker=trade.ticker, class_code=trade.class_code,
                quantity=trade.quantity, limit=False,
                client_order_id=trade.exit_order_id)
        except BcsError as exc:
            trade.move_to(TradeStatus.ACTIVE,
                          message=f"{signal.reason}: встречную заявку отклонил брокер — {exc}")
            trade.warning = (f"{signal.reason}: встречную заявку отклонил брокер — {exc}. "
                             f"Позиция осталась.")
            self._persist(trade)
            return False, TextResult(f"{trade.ticker}: встречную заявку отклонил брокер — "
                                     f"{exc}. Позиция осталась в работе.", ok=False)
        if is_rejected(report.status):
            trade.move_to(TradeStatus.ACTIVE,
                          message=f"{signal.reason}: встречная заявка отклонена")
            trade.warning = f"{signal.reason}: встречная заявка отклонена"
            self._persist(trade)
            return False, TextResult(f"{trade.ticker}: встречная заявка отклонена, "
                                     f"позиция осталась в работе.", ok=False)

        self._persist(trade)
        if report.filled_quantity > 0 or report.status in {"2", "11"}:
            # фактическая цена выхода важнее уровня: берём её из статуса заявки
            price = report.average_price or signal.price
            if not report.average_price:
                try:
                    detail = self.client.order_status(trade.exit_order_id, attempts=1)
                    price = detail.average_price or price
                except BcsError:
                    pass
            trade.close(price, signal.reason)
            self._persist(trade)
            return True, TextResult(f"{trade.ticker}: закрыта по «{signal.reason}», "
                                    f"{self.outcome_text(trade)}")
        self._persist(trade)
        return True, TextResult(f"{trade.ticker}: закрывается по «{signal.reason}», "
                                f"ждём исполнения")

    def confirm_close(self, trade: Trade, exit_price: float,
                      reason: str = "выход исполнен") -> TextResult:
        """Исполнение встречной заявки подтверждено: фиксируем результат (сценарий 11)."""
        if trade.status not in (TradeStatus.CLOSING, TradeStatus.ACTIVE):
            return TextResult("Сделка уже завершена", ok=False)
        trade.close(exit_price, reason)
        self._persist(trade)
        return TextResult(f"{trade.ticker}: закрыта, {self.outcome_text(trade)}")

    @staticmethod
    def outcome_text(trade: Trade) -> str:
        """«+12.5 п. / +1 250 ₽» — в пунктах и рублях, как требует пользователь."""
        if trade.pnl_points is None:
            return "результат неизвестен"
        sign = "+" if trade.pnl_points >= 0 else ""
        money = f"{trade.pnl or 0:+,.2f} ₽".replace(",", " ")
        return f"{sign}{trade.pnl_points:g} п. / {money}"

    # --- 13. перезапуск ------------------------------------------------------
    def restore(self) -> TextResult:
        """После старта: поднять журнал и снова взять ACTIVE под контроль."""
        if self.journal:
            trades = self.journal.load()
            with self._lock:
                self.book.clear()
                self.book.extend(trades)
        positions = self.positions
        if not positions:
            return TextResult("Журнал пуст — открытых позиций нет")
        return TextResult("Восстановлено из журнала: " +
                          ", ".join(f"{t.ticker} ({t.status.value})" for t in self.trades[-5:]))

    # --- 15. смена бумаги ----------------------------------------------------
    def switch_ticker(self, ticker: str) -> TextResult:
        """Смена бумаги сбрасывает подтверждение и не переносит уровни."""
        self.disarm()
        return TextResult(f"Выбрана {ticker.upper()}: уровни прежней бумаги не переносятся")

    # --- 16. котировки -------------------------------------------------------
    def set_quotes(self, quotes: dict[str, Quote]) -> None:
        self.last_quotes = dict(quotes)

    def quotes(self, instruments: Iterable[tuple[str, str]]) -> dict[str, Quote]:
        """Один запрос котировок на весь список — не по одной бумаге."""
        pairs = list(instruments)
        if not pairs:
            return {}
        self.quote_requests += 1
        data = self.client.quotes(pairs)
        self.set_quotes(data)
        return data

    # --- сводка --------------------------------------------------------------
    def stats(self) -> dict[str, float]:
        return self.book.stats()
