"""Модель рыночных данных и честное поведение при отсутствии потока (ТЗ 2.1/3/10.7).

В alpha live-котировки/стакан/лента НЕ подключены к API. Приложение показывает
отсутствие данных, а не фиктивные цены. Пользователь МОЖЕТ загрузить свои
исторические свечи из CSV (помечаются source='user_csv') для офлайн-анализа и
построения объяснимых кандидатов стратегии «По каналу».
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

# Штатные интервалы БКС
BCS_INTERVALS = ["M1", "M5", "M15", "M30", "H1", "H4", "D", "W", "MN"]
# M10 — локальная агрегация из M1, НЕ штатный таймфрейм БКС (ТЗ 2.3/8)
LOCAL_INTERVALS = ["M10"]


@dataclass
class Candle:
    ts: str
    o: float
    h: float
    l: float
    c: float
    v: float = 0.0


@dataclass
class Quote:
    ticker: str
    last: Optional[float] = None
    bid: Optional[float] = None
    ask: Optional[float] = None
    timestamp: Optional[str] = None
    fresh: bool = False


class MarketDataHub:
    """Заглушка рыночного хаба. В alpha не имеет live-подключения."""

    def __init__(self):
        self.connected = False
        self.last_update: Optional[str] = None

    def status(self) -> str:
        return "подключено (demo)" if self.connected else "НЕ ПОДКЛЮЧЕНО: нет live-потока БКС (alpha)"


def load_candles_csv(path: Path, tf: str = "M5") -> List[Candle]:
    """Загрузить исторические свечи из CSV (колонки: ts,o,h,l,c,v).
    Помечаются как пользовательские; это не брокерский feed."""
    candles: List[Candle] = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for row in reader:
            candles.append(Candle(
                ts=row.get("ts") or row.get("time") or "",
                o=float(row["o"]), h=float(row["h"]),
                l=float(row["l"]), c=float(row["c"]),
                v=float(row.get("v", 0) or 0)))
    return candles


def candles_to_dicts(candles: List[Candle]) -> List[dict]:
    return [{"ts": c.ts, "o": c.o, "h": c.h, "l": c.l, "c": c.c, "v": c.v} for c in candles]


def generate_demo_candles(ticker: str, tf: str = "M5", n: int = 140,
                          base: float = 100.0, seed: Optional[int] = None) -> List[Candle]:
    """Синтетические свечи ДЛЯ ДЕМОНСТРАЦИИ UI (не брокерский feed).
    Явно помечаются как демо в интерфейсе. Не используются для торговых решений."""
    import random
    from datetime import datetime, timedelta, timezone
    rng = random.Random(seed if seed is not None else abs(hash(ticker)) % 100000)
    step_sec = {"M1": 60, "M5": 300, "M10": 600, "M15": 900,
                "M30": 1800, "H1": 3600, "H4": 14400, "D": 86400}.get(tf, 300)
    start = datetime(2026, 6, 1, 10, 0, 0, tzinfo=timezone.utc)
    price = base
    out: List[Candle] = []
    for i in range(n):
        drift = rng.uniform(-1, 1) * 0.5
        price = max(1.0, price * (1 + drift / 100.0))
        o = price
        c = price * (1 + rng.uniform(-0.35, 0.35) / 100.0)
        h = max(o, c) * (1 + rng.uniform(0, 0.3) / 100.0)
        l = min(o, c) * (1 - rng.uniform(0, 0.3) / 100.0)
        v = rng.uniform(100, 1200)
        out.append(Candle(
            ts=(start + timedelta(seconds=step_sec * i)).isoformat(),
            o=round(o, 2), h=round(h, 2), l=round(l, 2), c=round(c, 2), v=round(v, 1)))
    return out
