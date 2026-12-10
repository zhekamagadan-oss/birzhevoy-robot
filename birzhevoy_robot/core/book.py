"""Книга сделок робота: что открыто, что закрыто, когда выходить.

Логика выхода не зависит от UI: сюда приходит цена, отсюда — решения.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional

from .direction import Direction
from .trade import Trade, TradeStatus


@dataclass(frozen=True)
class ExitSignal:
    """Сигнал на закрытие позиции."""

    trade: Trade
    reason: str
    price: float


class TradeBook:
    """Сделки робота за время работы приложения (журнал)."""

    def __init__(self, trades: Optional[Iterable[Trade]] = None):
        self.trades: list[Trade] = list(trades or [])

    # --- наполнение ----------------------------------------------------------
    def add(self, trade: Trade) -> Trade:
        self.trades.append(trade)
        return trade

    def extend(self, trades: Iterable[Trade]) -> None:
        self.trades.extend(trades)

    def clear(self) -> None:
        self.trades.clear()

    def find(self, client_order_id: str) -> Optional[Trade]:
        return next((t for t in self.trades if t.client_order_id == client_order_id), None)

    # --- выборки -------------------------------------------------------------
    @property
    def pending(self) -> list[Trade]:
        return [t for t in self.trades if t.status is TradeStatus.PENDING]

    @property
    def positions(self) -> list[Trade]:
        """Открытые позиции — только по ним работает робот и считается P&L."""
        return [t for t in self.trades if t.status is TradeStatus.ACTIVE]

    @property
    def active(self) -> list[Trade]:
        """Незавершённые сделки любого вида."""
        return [t for t in self.trades if not t.status.is_finished]

    @property
    def closed(self) -> list[Trade]:
        return [t for t in self.trades if t.status is TradeStatus.CLOSED]

    def position_size(self, ticker: str) -> int:
        total = 0
        for trade in self.positions:
            if trade.ticker.upper() == ticker.upper():
                total += trade.position_change
        return total

    # --- решения -------------------------------------------------------------
    def check_exits(self, price: float, ticker: Optional[str] = None) -> list[ExitSignal]:
        """Что пора закрывать по текущей цене.

        Работает только с ACTIVE: заявка, которая ещё не исполнена, уровней не имеет,
        а сделка в статусе «закрывается» уже не требует решения.
        """
        if price <= 0:
            return []
        signals: list[ExitSignal] = []
        for trade in self.positions:
            if trade.drifted:
                # счёт разошёлся с ожиданием: выставлять встречную заявку не по чему
                continue
            if ticker and trade.ticker.upper() != ticker.upper():
                continue
            if trade.direction is Direction.BUY:
                if trade.stop and price <= trade.stop:
                    signals.append(ExitSignal(trade, "стоп-лосс", trade.stop))
                elif trade.take and price >= trade.take:
                    signals.append(ExitSignal(trade, "тейк-профит", trade.take))
            else:
                if trade.stop and price >= trade.stop:
                    signals.append(ExitSignal(trade, "стоп-лосс", trade.stop))
                elif trade.take and price <= trade.take:
                    signals.append(ExitSignal(trade, "тейк-профит", trade.take))
        return signals

    # --- статистика ----------------------------------------------------------
    def stats(self) -> dict[str, float]:
        closed = [t for t in self.closed if t.pnl is not None]
        wins = [t for t in closed if (t.pnl or 0) > 0]
        return {
            "closed": len(closed),
            "wins": len(wins),
            "winrate": (len(wins) / len(closed) * 100) if closed else 0.0,
            "pnl": round(sum(t.pnl or 0 for t in closed), 2),
            "points": round(sum(t.pnl_points or 0 for t in closed), 6),
        }
