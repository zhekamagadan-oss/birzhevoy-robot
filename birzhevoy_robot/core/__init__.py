"""Ядро: правила торговли без сети и без интерфейса.

Модуль ничего не знает про Qt и BCS — поэтому его легко проверить тестами,
и именно он задаёт поведение всему остальному приложению.
"""

from .account import Account, Holding, add_money, merged_holdings
from .book import ExitSignal, TradeBook
from .checks import Verdict, check_order, describe_status, is_filled, is_rejected
from .direction import Direction, distances, stop_for, take_for, valid_levels
from .trade import Trade, TradeStatus, TransitionError

__all__ = [
    "Account", "Holding", "add_money", "merged_holdings",
    "ExitSignal", "TradeBook",
    "Verdict", "check_order", "describe_status", "is_filled", "is_rejected",
    "Direction", "distances", "stop_for", "take_for", "valid_levels",
    "Trade", "TradeStatus", "TransitionError",
]
