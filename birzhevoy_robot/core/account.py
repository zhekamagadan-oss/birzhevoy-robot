"""Счёт: деньги и бумаги. Одна сумма на валюту, одна позиция на тикер.

В ответе BCS одна и та же сумма приходит несколькими строками (сроки расчётов
и «приобретение»), а бумага — дважды (depoLimit и depoLimitAcquisition).
Сложение всего подряд как раз и давало неверные суммы, поэтому правило здесь
одно и на весь проект: **не суммировать дубли**.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Optional


@dataclass
class Holding:
    """Бумага на счёте."""

    ticker: str
    quantity: float = 0.0          # штук
    lot_size: int = 1
    average_price: float = 0.0
    current_price: float = 0.0
    value_rub: float = 0.0
    cost_rub: float = 0.0
    name: str = ""
    class_code: str = ""

    @property
    def lots(self) -> float:
        return self.quantity / self.lot_size if self.lot_size else self.quantity

    @property
    def pnl_rub(self) -> float:
        return self.value_rub - self.cost_rub

    @property
    def pnl_percent(self) -> float:
        return (self.pnl_rub / self.cost_rub * 100) if self.cost_rub else 0.0


@dataclass
class Account:
    """Состояние счёта на момент времени."""

    holdings: dict[str, Holding] = field(default_factory=dict)
    cash_free: float = 0.0
    cash_blocked: float = 0.0
    cash_total: float = 0.0
    accounts: list[str] = field(default_factory=list)
    loaded: bool = False           # данные реально пришли с сервера
    fetched_at: Optional[str] = None

    # --- бумаги --------------------------------------------------------------
    def position(self, ticker: str) -> float:
        holding = self.holdings.get(ticker.upper())
        return holding.quantity if holding else 0.0

    def holding(self, ticker: str) -> Optional[Holding]:
        return self.holdings.get(ticker.upper())

    @property
    def positions(self) -> list[Holding]:
        return sorted(self.holdings.values(), key=lambda h: h.value_rub, reverse=True)

    @property
    def holdings_value(self) -> float:
        return sum(h.value_rub for h in self.holdings.values())

    @property
    def total_value(self) -> float:
        return self.cash_total + self.holdings_value

    @property
    def pnl_rub(self) -> float:
        return sum(h.pnl_rub for h in self.holdings.values())

    def merge_duplicates(self) -> None:
        """Схлопнуть повторы по тикеру: остаётся позиция с большей стоимостью."""
        # вызывается адаптером; здесь — страховка на случай прямого наполнения
        best: dict[str, Holding] = {}
        for ticker, holding in self.holdings.items():
            current = best.get(ticker)
            if current is None or holding.value_rub > current.value_rub:
                best[ticker] = holding
        self.holdings = best


def add_money(store: dict[str, float], currency: str, value: float) -> None:
    """Деньги по валюте: максимум, а не сумма — так приходят сроки расчётов T0/T1/T2."""
    if value <= 0:
        return
    store[currency] = max(store.get(currency, 0.0), value)


def merged_holdings(items: Iterable[Holding]) -> dict[str, Holding]:
    """Оставить по одной позиции на тикер."""
    result: dict[str, Holding] = {}
    for holding in items:
        key = holding.ticker.upper()
        current = result.get(key)
        if current is None or holding.value_rub > current.value_rub:
            result[key] = holding
    return result
