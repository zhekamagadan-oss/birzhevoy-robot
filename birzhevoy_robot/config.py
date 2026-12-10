"""Конфигурация приложения: пути, адреса BCS Trade API, параметры по умолчанию.

Все адреса сверены с официальной документацией https://trade-api.bcs.ru/.
Базовый хост API: https://be.broker.ru
"""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "Биржевой робот"
APP_VERSION = "1.0.0"

# --- BCS Trade API (официальные адреса) -------------------------------------
# BIRZHEVOY_API_BASE можно переопределить (например, для локального демо-сервера
# tools/mock_api.py: BIRZHEVOY_API_BASE=http://127.0.0.1:8099).
BCS_BASE_URL = os.environ.get("BIRZHEVOY_API_BASE", "https://be.broker.ru").rstrip("/")

# OAuth2: обмен refresh-токена на access-токен (живёт 24 часа)
BCS_TOKEN_URL = (
    f"{BCS_BASE_URL}/trade-api-keycloak/realms/tradeapi/protocol/openid-connect/token"
)
# client_id задаёт права: trade-api-read (только чтение) / trade-api-write (торговля)
BCS_CLIENT_ID_WRITE = "trade-api-write"
BCS_CLIENT_ID_READ = "trade-api-read"

# Сервисы
BCS_PORTFOLIO_URL = f"{BCS_BASE_URL}/trade-api-bff-portfolio/api/v1/portfolio"
BCS_LIMITS_URL = f"{BCS_BASE_URL}/trade-api-bff-limit/api/v1/limits"
BCS_MARKET_DATA_URL = f"{BCS_BASE_URL}/trade-api-market-data-connector/api/v1"
BCS_INFORMATION_URL = f"{BCS_BASE_URL}/trade-api-information-service/api/v1"
BCS_OPERATIONS_URL = f"{BCS_BASE_URL}/trade-api-bff-operations/api/v1"

# WebSocket рыночных данных (котировки, стакан, лента сделок)
BCS_WS_MARKET_DATA_URL = os.environ.get(
    "BIRZHEVOY_WS_URL",
    "wss://ws.broker.ru/trade-api-market-data-connector/api/v1/market-data/ws",
)
# Для демо/офлайна можно отключить WS и работать опросом по REST:
DISABLE_WS = os.environ.get("BIRZHEVOY_DISABLE_WS", "") not in ("", "0")

# --- Локальные данные --------------------------------------------------------
def _data_dir() -> Path:
    """Каталог данных: $BIRZHEVOY_HOME, иначе ~/.local/share/birzhevoy-robot."""
    env = os.environ.get("BIRZHEVOY_HOME")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".local" / "share" / "birzhevoy-robot"


DATA_DIR = _data_dir()
SETTINGS_FILE = DATA_DIR / "settings.json"
DB_FILE = DATA_DIR / "birzhevoy.sqlite3"

# --- Торговые настройки по умолчанию ----------------------------------------
DEFAULT_CLASS_CODE = "TQBR"          # акции MOEX, основной режим
DEFAULT_TICKER = "SBER"
DEFAULT_TIMEFRAME = "M5"
DEFAULT_LOTS = 1
CONFIRM_ORDERS = True                 # переспрашивать перед реальной заявкой
COMMISSION_RATE = 0.0004              # ~0.04% брокерская комиссия (ориентир для расчётов)

# Таймфреймы BCS -> минут в баре
TIMEFRAMES = {
    "M1": 1,
    "M5": 5,
    "M15": 15,
    "M30": 30,
    "H1": 60,
    "H4": 240,
    "D": 1440,
    "W": 10080,
    "MN": 43200,
}
DEFAULT_TIMEFRAME_MINUTES = 5

# Список акций по умолчанию (популярные бумаги MOEX, режим TQBR).
# Список можно менять в приложении: он сохраняется в settings.json.
DEFAULT_WATCHLIST = [
    {"ticker": "SBER", "classCode": "TQBR", "name": "Сбербанк", "lotSize": 10},
    {"ticker": "GAZP", "classCode": "TQBR", "name": "Газпром", "lotSize": 10},
    {"ticker": "LKOH", "classCode": "TQBR", "name": "Лукойл", "lotSize": 1},
    {"ticker": "GMKN", "classCode": "TQBR", "name": "ГМК Норникель", "lotSize": 1},
    {"ticker": "ROSN", "classCode": "TQBR", "name": "Роснефть", "lotSize": 1},
    {"ticker": "NVTK", "classCode": "TQBR", "name": "Новатэк", "lotSize": 1},
    {"ticker": "TATN", "classCode": "TQBR", "name": "Татнефть", "lotSize": 1},
    {"ticker": "MTSS", "classCode": "TQBR", "name": "МТС", "lotSize": 10},
    {"ticker": "MGNT", "classCode": "TQBR", "name": "Магнит", "lotSize": 1},
    {"ticker": "VTBR", "classCode": "TQBR", "name": "ВТБ", "lotSize": 1},
    {"ticker": "ALRS", "classCode": "TQBR", "name": "Алроса", "lotSize": 10},
    {"ticker": "SNGS", "classCode": "TQBR", "name": "Сургутнефтегаз ап", "lotSize": 10},
    {"ticker": "PLZL", "classCode": "TQBR", "name": "Полюс", "lotSize": 1},
    {"ticker": "YDEX", "classCode": "TQBR", "name": "Яндекс", "lotSize": 1},
    {"ticker": "MOEX", "classCode": "TQBR", "name": "Московская биржа", "lotSize": 10},
    {"ticker": "AFLT", "classCode": "TQBR", "name": "Аэрофлот", "lotSize": 10},
    {"ticker": "FEES", "classCode": "TQBR", "name": "Россети", "lotSize": 1000},
    {"ticker": "CHMF", "classCode": "TQBR", "name": "Северсталь", "lotSize": 1},
    {"ticker": "NLMK", "classCode": "TQBR", "name": "НЛМК", "lotSize": 10},
    {"ticker": "MAGN", "classCode": "TQBR", "name": "ММК", "lotSize": 1},
]
