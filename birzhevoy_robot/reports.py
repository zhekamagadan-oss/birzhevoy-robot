"""Отчёты (ТЗ раздел 2.6 и Приложение B).

Построение закрытых циклов из ФАКТИЧЕСКИХ исполнений (fills), а не из сигналов или
невыполненных заявок. Атрибуция стратегии по назначению на момент входа. Открытый
P&L отделяется от закрытого. Пустая/неполная история честно маркируется.

В alpha fills не поступают от БКС, поэтому отчёты пусты, а покрытие неполное.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Optional

from .db import Storage


@dataclass
class ClosedCycle:
    ticker: str
    strategy_id: Optional[str]
    strategy_version: Optional[str]
    side_open: str
    qty: float
    avg_entry: float
    avg_exit: float
    gross: float
    commission: float
    net: float
    opened_at: str
    closed_at: str
    is_synthetic: bool


@dataclass
class ReportSummary:
    total_closed: int
    profitable: int
    losing: int
    breakeven: int
    win_rate: float
    gross_total: float
    net_total: float
    commission_total: float
    open_pnl_note: str = "открытый P&L отдельно, не входит в win/loss закрытых"
    coverage_note: str = "история неполная: исполнения БКС не загружены (alpha)"


def _parse_ts(ts: str) -> datetime:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:
        return datetime.now(timezone.utc)


def build_closed_cycles(storage: Storage, ticker: Optional[str] = None) -> List[ClosedCycle]:
    """FIFO-реконструкция позиции по исполнениям; каждое возвращение к нулю (или
    переворот) формирует закрытый цикл. Частичное закрытие распределяет результат
    пропорционально закрытому количеству."""
    fills = storage.get_fills(ticker=ticker)
    # группируем по тикеру, сортируем по времени
    by_ticker: dict[str, list] = {}
    for f in fills:
        by_ticker.setdefault(f["ticker"], []).append(f)
    cycles: List[ClosedCycle] = []

    for tk, fl in by_ticker.items():
        fl.sort(key=lambda x: _parse_ts(x["ts"]))
        # позиция: (side, remaining_qty, weighted_price, opened_at, strategy...)
        pos = None  # dict
        for f in fl:
            qty = float(f["qty"])
            price = float(f["price"])
            side = f["side"]
            if pos is None:
                pos = {
                    "side": side, "qty": qty, "price": price,
                    "opened_at": f["ts"], "strategy_id": f.get("strategy_id"),
                    "strategy_version": f.get("strategy_version"),
                    "commission": float(f.get("commission") or 0),
                    "is_synthetic": bool(f.get("is_synthetic")),
                }
                continue
            # встречная сторона -> закрываем
            if side != pos["side"]:
                close_qty = min(qty, pos["qty"])
                entry = pos["price"]
                # P&L: для LONG gross = (exit-entry)*qty; для SHORT = (entry-exit)*qty
                if pos["side"] == "BUY":
                    gross = (price - entry) * close_qty
                else:
                    gross = (entry - price) * close_qty
                comm = float(f.get("commission") or 0) + pos["commission"] * (close_qty / pos["qty"]) if pos["qty"] else 0
                net = gross - comm
                cycles.append(ClosedCycle(
                    ticker=tk, strategy_id=pos["strategy_id"],
                    strategy_version=pos["strategy_version"],
                    side_open=pos["side"], qty=close_qty, avg_entry=entry,
                    avg_exit=price, gross=gross, commission=comm, net=net,
                    opened_at=pos["opened_at"], closed_at=f["ts"],
                    is_synthetic=pos["is_synthetic"]))
                # уменьшаем позицию
                pos["qty"] -= close_qty
                f_rem = qty - close_qty
                if pos["qty"] <= 1e-9:
                    pos = None
                if f_rem > 1e-9:
                    # переворот: новая позиция противоположной стороны
                    pos = {
                        "side": side, "qty": f_rem, "price": price,
                        "opened_at": f["ts"], "strategy_id": f.get("strategy_id"),
                        "strategy_version": f.get("strategy_version"),
                        "commission": 0.0, "is_synthetic": bool(f.get("is_synthetic")),
                    }
            else:
                # наращивание той же стороны
                total = pos["qty"] + qty
                pos["price"] = (pos["price"] * pos["qty"] + price * qty) / total
                pos["qty"] = total
                pos["commission"] += float(f.get("commission") or 0)

    cycles.sort(key=lambda c: _parse_ts(c.closed_at))
    return cycles


def summarize(cycles: List[ClosedCycle]) -> ReportSummary:
    total = len(cycles)
    profitable = sum(1 for c in cycles if c.net > 0)
    losing = sum(1 for c in cycles if c.net < 0)
    breakeven = total - profitable - losing
    win_rate = (profitable / total * 100.0) if total else 0.0
    gross_total = sum(c.gross for c in cycles)
    net_total = sum(c.net for c in cycles)
    comm_total = sum(c.commission for c in cycles)
    return ReportSummary(
        total_closed=total, profitable=profitable, losing=losing,
        breakeven=breakeven, win_rate=round(win_rate, 2),
        gross_total=round(gross_total, 2), net_total=round(net_total, 2),
        commission_total=round(comm_total, 2))


def breakdown_by_strategy(cycles: List[ClosedCycle]) -> dict:
    out: dict = {}
    for c in cycles:
        key = c.strategy_id or "—"
        d = out.setdefault(key, {"closed": 0, "net": 0.0, "gross": 0.0, "commission": 0.0})
        d["closed"] += 1
        d["net"] += c.net
        d["gross"] += c.gross
        d["commission"] += c.commission
    for k in out:
        for fld in ("net", "gross", "commission"):
            out[k][fld] = round(out[k][fld], 2)
    return out


def assignment_timeline(storage: Storage, ticker: str) -> List[dict]:
    """Последовательные интервалы назначения стратегии (ТЗ: при смене стратегии
    уже открытый цикл остаётся за стратегией входа)."""
    return storage.assignment_history(ticker)
