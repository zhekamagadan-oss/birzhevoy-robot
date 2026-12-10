"""Технические индикаторы (EMA, ATR) для стратегии «По каналу» (ATR/Keltner).

Реализованы без внешних зависимостей. Используются ИСКЛЮЧИТЕЛЬНО для построения
кандидатного сигнала на исторических/пользовательских данных и его объяснения.
Не являются торговой рекомендацией; пороги не проверены на MOEX вне выборки.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence


def ema(values: Sequence[float], period: int) -> list[float]:
    """Скользящее среднее экспоненциальное. Возвращает список той же длины
    (первые значения — SMA-инициализация)."""
    if period <= 0:
        raise ValueError("period must be > 0")
    out: list[float] = []
    if not values:
        return out
    k = 2.0 / (period + 1)
    # инициализация простым средним первых period точек
    seed = sum(values[:period]) / period if len(values) >= period else sum(values) / len(values)
    prev = seed
    for i, v in enumerate(values):
        if i < period - 1:
            out.append(seed if i == period - 2 else (sum(values[:i + 1]) / (i + 1)))
        else:
            prev = v * k + prev * (1 - k)
            out.append(prev)
    # нормализуем первые period-1 значений до простых средних для стабильности
    for i in range(min(period - 1, len(values))):
        out[i] = sum(values[:i + 1]) / (i + 1)
    return out


def atr(candles: Sequence[dict], period: int = 14) -> list[float]:
    """Average True Range по списку баров {h, l, c} (c — закрытие предыдущего для TR)."""
    if not candles:
        return []
    trs: list[float] = []
    prev_close = candles[0]["c"]
    for c in candles:
        high, low = c["h"], c["l"]
        tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        trs.append(tr)
        prev_close = c["c"]
    out = ema(trs, period)
    return out


@dataclass
class ChannelResult:
    mid: float
    upper: float
    lower: float
    ema_period: int
    atr_period: int
    k: float


def keltner_channel(candles: Sequence[dict], ema_period: int = 20,
                    atr_period: int = 14, k: float = 2.0) -> list[ChannelResult]:
    """Канал EMA ± k·ATR (рабочая гипотеза из ТЗ, Приложение A)."""
    closes = [c["c"] for c in candles]
    mids = ema(closes, ema_period)
    atrs = atr(candles, atr_period)
    out: list[ChannelResult] = []
    for i in range(len(candles)):
        a = atrs[i] if i < len(atrs) else 0.0
        out.append(ChannelResult(
            mid=mids[i], upper=mids[i] + k * a, lower=mids[i] - k * a,
            ema_period=ema_period, atr_period=atr_period, k=k))
    return out


@dataclass
class BreakoutCandidate:
    index: int
    direction: str            # LONG | SHORT
    price: float
    upper: float
    lower: float
    mid: float
    buffer_ticks: float
    confirmed: bool           # закрепление/закрытие снаружи (по текущему бару)
    note: str


def detect_channel_breakout(candles: Sequence[dict], channels: Sequence[ChannelResult],
                            buffer_ticks: float = 0.0,
                            confirm_bars: int = 1) -> list[BreakoutCandidate]:
    """Кандидат пробоя канала (сценарий «пробой/закрепление за границей»).

    Параметры НЕ утверждены (ТЗ 9.1): ema_period/atr_period/k/buffer/confirm_bars
    должны калиброваться и проверяться walk-forward. Здесь — только концепт.
    """
    candidates: list[BreakoutCandidate] = []
    for i in range(1, len(candles)):
        ch = channels[i]
        c = candles[i]["c"]
        # длинный пробой: закрытие выше верхней границы + буфер
        if c > ch.upper + buffer_ticks:
            # подтверждение закреплением: на следующих confirm_bars цена остаётся снаружи
            confirmed = all(
                candles[j]["c"] > channels[j].upper for j in range(i, min(i + confirm_bars, len(candles)))
            ) if confirm_bars > 0 else True
            note = ("закрытие вне верхней границы канала"
                    + (", закрепление подтверждено" if confirmed else ", закрепление не подтверждено"))
            candidates.append(BreakoutCandidate(
                index=i, direction="LONG", price=c, upper=ch.upper, lower=ch.lower,
                mid=ch.mid, buffer_ticks=buffer_ticks, confirmed=confirmed, note=note))
        elif c < ch.lower - buffer_ticks:
            confirmed = all(
                candles[j]["c"] < channels[j].lower for j in range(i, min(i + confirm_bars, len(candles)))
            ) if confirm_bars > 0 else True
            note = ("закрытие ниже нижней границы канала"
                    + (", закрепление подтверждено" if confirmed else ", закрепление не подтверждено"))
            candidates.append(BreakoutCandidate(
                index=i, direction="SHORT", price=c, upper=ch.upper, lower=ch.lower,
                mid=ch.mid, buffer_ticks=buffer_ticks, confirmed=confirmed, note=note))
    return candidates
