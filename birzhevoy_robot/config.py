"""Конфигурация: адреса BCS, пути к данным, значения по умолчанию.

Все адреса сверены с официальной документацией https://trade-api.bcs.ru/.
Хост торгового API — https://be.broker.ru.
"""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "Биржевой робот"
APP_VERSION = "2.0.0"

# --- BCS Trade API -----------------------------------------------------------
# BIRZHEVOY_API_BASE переопределяется для локального мока (tools/mock_api.py).
BASE_URL = ""
TOKEN_URL = ""
CLIENT_WRITE = "trade-api-write"     # торговля и чтение
CLIENT_READ = "trade-api-read"       # только чтение

PORTFOLIO_URL = ""
LIMITS_URL = ""
MARKET_URL = ""
INFO_URL = ""
ORDERS_URL = ""


def bind_base(url: str) -> None:
    """Переключить все адреса API на другой хост (демо-режим, локальный мок)."""
    global BASE_URL, TOKEN_URL, PORTFOLIO_URL, LIMITS_URL, MARKET_URL, INFO_URL, ORDERS_URL
    BASE_URL = url.rstrip("/")
    TOKEN_URL = f"{BASE_URL}/trade-api-keycloak/realms/tradeapi/protocol/openid-connect/token"
    PORTFOLIO_URL = f"{BASE_URL}/trade-api-bff-portfolio/api/v1/portfolio"
    LIMITS_URL = f"{BASE_URL}/trade-api-bff-limit/api/v1/limits"
    MARKET_URL = f"{BASE_URL}/trade-api-market-data-connector/api/v1"
    INFO_URL = f"{BASE_URL}/trade-api-information-service/api/v1"
    ORDERS_URL = f"{BASE_URL}/trade-api-bff-operations/api/v1"

WS_URL = os.environ.get(
    "BIRZHEVOY_WS_URL",
    "wss://ws.broker.ru/trade-api-market-data-connector/api/v1/market-data/ws",
)
DISABLE_WS = os.environ.get("BIRZHEVOY_DISABLE_WS", "") not in ("", "0")


bind_base(os.environ.get("BIRZHEVOY_API_BASE", "https://be.broker.ru"))

# Ограничения BCS: 10 запросов в секунду на HTTP-API
HTTP_RPS = 8.0
REQUEST_TIMEOUT = 15.0

# демо-режим выставляется флагом --demo; по умолчанию его нет
DEMO_MODE = False

# --- локальные данные --------------------------------------------------------
def data_dir() -> Path:
    env = os.environ.get("BIRZHEVOY_HOME")
    return Path(env).expanduser() if env else Path.home() / ".local/share/birzhevoy-robot"


DATA_DIR = data_dir()
SETTINGS_FILE = DATA_DIR / "settings.json"
JOURNAL_FILE = DATA_DIR / "journal.sqlite3"
TRADE_LOG_FILE = DATA_DIR / "trade.log"

# --- торговые значения по умолчанию -----------------------------------------
DEFAULT_TICKER = "SBER"
DEFAULT_CLASS = "TQBR"
COMMISSION_RATE = 0.0004
CONFIRM_ORDERS = True

TIMEFRAMES = {
    "M1": 1, "M5": 5, "M15": 15, "M30": 30,
    "H1": 60, "H4": 240, "D": 1440, "W": 10080,
}
DEFAULT_TIMEFRAME = "M5"

DEFAULT_WATCHLIST = [
    ("SBER", "Сбербанк", "TQBR"),
    ("GAZP", "Газпром", "TQBR"),
    ("LKOH", "Лукойл", "TQBR"),
    ("GMKN", "ГМК Норникель", "TQBR"),
    ("ROSN", "Роснефть", "TQBR"),
    ("NVTK", "Новатэк", "TQBR"),
    ("TATN", "Татнефть", "TQBR"),
    ("MTSS", "МТС", "TQBR"),
    ("MGNT", "Магнит", "TQBR"),
    ("VTBR", "ВТБ", "TQBR"),
]
