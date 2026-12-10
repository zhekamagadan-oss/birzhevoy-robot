"""Определения стратегий и конвейер стратегий/исполнения (ТЗ раздел 5 и Приложение A).

Ключевая идея ТЗ: сигнал — КАНДИДАТ, а не приказ. Оркестратор пропускает кандидата
через одинаковые жёсткие запреты (hard veto) и возвращает понятное состояние:
NO_SIGNAL | WAIT_CONFIRMATION | BLOCK_DATA | BLOCK_SESSION | BLOCK_LIQUIDITY |
BLOCK_RISK | BLOCK_BROKER_STATE | READY_PAPER.

Никакая стратегия не содержит методов отправки ордеров. Пороги не проверены на MOEX.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, List

from . import config, indicators


class PipelineState(str, Enum):
    NO_SIGNAL = "NO_SIGNAL"
    WAIT_CONFIRMATION = "WAIT_CONFIRMATION"
    BLOCK_DATA = "BLOCK_DATA"
    BLOCK_SESSION = "BLOCK_SESSION"
    BLOCK_LIQUIDITY = "BLOCK_LIQUIDITY"
    BLOCK_RISK = "BLOCK_RISK"
    BLOCK_BROKER_STATE = "BLOCK_BROKER_STATE"
    READY_PAPER = "READY_PAPER"


# ---------------- Определения трёх стратегий ----------------

@dataclass
class StrategyDef:
    name: str
    version: str
    description: str
    parameters: dict
    parameters_status: str = "не утверждены"  # см. ТЗ 9.1 / 5


STRATEGY_DEFS = {
    "По стакану": StrategyDef(
        name="По стакану",
        version="0.1-concept",
        description=("Кандидатные входы на основе нормированного imbalance/OFI (если детализации API "
                     "хватает), изменений глубины, времени жизни видимой ликвидности, исполнения/"
                     "пополнения очереди и сопоставленного потока сделок. Крупный объём и поглощение — "
                     "признаки этого семейства, не отдельный четвёртый выбор."),
        parameters={
            "depth_levels": 10,
            "imbalance_window": "snapshot",
            "queue_lifetime_thresh": "не задано",
            "ofi_depth": "проверить на MOEX",
        },
        parameters_status="концепт; пороги не калиброваны",
    ),
    "По каналу": StrategyDef(
        name="По каналу",
        version="0.1-concept",
        description=("ATR/Keltner с пробоем/закреплением за границей. Центральная EMA и границы "
                     "EMA ± k·ATR. Кандидат — прохождение внешней границы с буфером, закрепление/"
                     "закрытие снаружи и подтверждение направленным потоком. Одна тень/касание недостаточны."),
        parameters={
            "ema_period": 20,
            "atr_period": 14,
            "k": 2.0,
            "buffer_ticks": 0.0,
            "confirm_bars": 1,
            "stop": "не задано",
            "exit": "не задано",
        },
        parameters_status=("НЕ УТВЕРЖДЕНЫ (ТЗ 9.1/9.5): таймфрейм, N_ema, N_atr, k, буфер, подтверждение, "
                          "стоп/выход, пороги spread/depth/slippage — подлежат калибровке и walk-forward."),
    ),
    "По уровням": StrategyDef(
        name="По уровням",
        version="0.1-concept",
        description=("Размеченные зоны поддержки/сопротивления; отдельно формализуются сценарии отбоя и "
                     "пробоя с закреплением/ретестом. H4 задаёт контекст, M10 — внутридневной сетап, "
                     "стакан/сделки — краткосрочная реакция; приоритет ТФ подтверждается данными."),
        parameters={
            "zone_method": "swing/high-low + session extremes",
            "zone_width_norm": "на tick и волатильность",
            "bounce_rule": "не задано",
            "breakout_confirm": "не задано",
        },
        parameters_status="концепт; правила не формализованы",
    ),
}


def get_strategy_def(name: str) -> Optional[StrategyDef]:
    return STRATEGY_DEFS.get(name)


# ---------------- Контекст и конвейер ----------------

@dataclass
class MarketContext:
    data_fresh: bool = False          # свежесть WS/снимка
    book_synced: bool = False         # стакан resync после переподключения
    candle_complete: bool = False     # закрытая свеча полна
    session_ok: bool = False          # торговая фаза/аукцион/пауза/остановка бумаги
    tick_lot_ok: bool = False         # верный шаг цены/лота
    spread_ok: bool = False           # спред в допуске
    depth_ok: bool = False            # глубина достаточна
    slippage_ok: bool = False         # ожидаемое проскальзывание в лимите
    broker_state_known: bool = False  # состояние брокера/счёта известно
    has_candles: bool = False         # есть исторические свечи для анализа (пользовательские)
    notes: List[str] = field(default_factory=list)


@dataclass
class PipelineResult:
    state: PipelineState
    direction: Optional[str] = None     # LONG/SHORT/None
    reasons: List[str] = field(default_factory=list)
    context_flags: List[str] = field(default_factory=list)
    explain_no_entry: str = ""


def run_orchestrator(ctx: MarketContext, strategy: Optional[str] = None,
                     automation: str = "Только сигналы") -> PipelineResult:
    """Единый конвейер: качество данных → сессия → исполнимость → стратегия →
    контекст/конфликт → риск → поручение. Жёсткое veto раньше score/сигнала."""
    reasons: List[str] = []

    # 1. Качество данных
    if not ctx.data_fresh:
        reasons.append("данные несвежие (нет live-потока в alpha)")
        return PipelineResult(PipelineState.BLOCK_DATA, reasons=reasons,
                              explain_no_entry="Нет свежего рыночного потока — новый торговый шаг запрещён.")
    if not ctx.book_synced:
        reasons.append("стакан не синхронизирован после переподключения")
        return PipelineResult(PipelineState.BLOCK_DATA, reasons=reasons,
                              explain_no_entry="Стакан после переподключения не resync — торговля заблокирована.")
    if not ctx.candle_complete:
        reasons.append("последняя свеча неполна")
        return PipelineResult(PipelineState.BLOCK_DATA, reasons=reasons,
                              explain_no_entry="Неполная свеча — нельзя формировать вход.")

    # 2. Состояние инструмента/сессии
    if not ctx.session_ok:
        reasons.append("неподдерживаемая торговая фаза/пауза/остановка бумаги")
        return PipelineResult(PipelineState.BLOCK_SESSION, reasons=reasons,
                              explain_no_entry="Бумага вне торговой фазы — вход запрещён.")
    if not ctx.tick_lot_ok:
        reasons.append("неверный шаг цены/лота")
        return PipelineResult(PipelineState.BLOCK_SESSION, reasons=reasons,
                              explain_no_entry="Некорректный tick/lot — исполнение невозможно.")

    # 3. Исполнимость
    if not (ctx.spread_ok and ctx.depth_ok and ctx.slippage_ok):
        reasons.append("спред/глубина/проскальзывание вне допуска")
        return PipelineResult(PipelineState.BLOCK_LIQUIDITY, reasons=reasons,
                              explain_no_entry="Сигнал хорош «на бумаге», но не исполняется в пределах риска.")

    # 4. Стратегия (если назначена и включена)
    direction = None
    if strategy and strategy in STRATEGY_DEFS:
        if strategy == "По каналу" and ctx.has_candles:
            # концептуальный кандидат пробоя на пользовательских свечах (без ордеров)
            direction = _channel_candidate(ctx)
            if direction:
                reasons.append(f"кандидат канала: {direction}")
        else:
            reasons.append(f"стратегия '{strategy}' назначена, но live-признаки недоступны в alpha")

    # 5. Контекст/конфликт — мягкие флаги (не меняют сторону молча)
    ctx_flags: List[str] = []
    if ctx.has_candles:
        ctx_flags.append("MIXED_HTF_CONTEXT (помечается, не блокирует)")

    # 6. Риск портфеля — в alpha нет реального счёта
    if not ctx.broker_state_known:
        reasons.append("состояние брокера/счёта неизвестно")
        return PipelineResult(PipelineState.BLOCK_BROKER_STATE, reasons=reasons,
                              explain_no_entry="Неизвестное состояние брокера — не считаем безопасным.")

    # Итог
    if direction:
        if automation == "Реальный счёт":
            # реальный счёт закрыт по умолчанию (ТЗ 2.3); здесь до него не доходим иначе
            reasons.append("реальный счёт требует явного подтверждения и проверок")
            return PipelineResult(PipelineState.BLOCK_RISK, reasons=reasons,
                                  explain_no_entry="Реальный счёт закрыт по умолчанию.")
        return PipelineResult(PipelineState.READY_PAPER, direction=direction, reasons=reasons,
                              context_flags=ctx_flags,
                              explain_no_entry="Кандидат сформирован как сигнал (только бумажный/наблюдение).")
    return PipelineResult(PipelineState.NO_SIGNAL, direction=None, reasons=reasons,
                          context_flags=ctx_flags,
                          explain_no_entry="Нет кандидата входа при текущих данных/фильтрах.")


def _channel_candidate(ctx: MarketContext) -> Optional[str]:
    """Возвращает 'LONG'/'SHORT' при кандидате пробоя канала на имеющихся свечах.
    Использует последний бар; это демонстрация объяснимого сигнала, не поручение."""
    candles = getattr(ctx, "_candles", None)
    if not candles or len(candles) < 3:
        return None
    params = STRATEGY_DEFS["По каналу"].parameters
    chans = indicators.keltner_channel(
        candles, ema_period=params["ema_period"],
        atr_period=params["atr_period"], k=params["k"])
    cands = indicators.detect_channel_breakout(
        candles, chans, buffer_ticks=params["buffer_ticks"],
        confirm_bars=params["confirm_bars"])
    if cands:
        last = cands[-1]
        if last.confirmed:
            return last.direction
    return None
