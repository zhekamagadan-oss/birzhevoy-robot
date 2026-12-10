"""Адреса BCS Trade API и расположение локальных данных."""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "Биржевой робот"
APP_VERSION = "2.0.0"
BASE_URL = os.environ.get("BIRZHEVOY_API_BASE", "https://be.broker.ru").rstrip("/")
TOKEN_URL = (
    f"{BASE_URL}/trade-api-keycloak/realms/tradeapi/protocol/openid-connect/token"
)
PORTFOLIO_URL = f"{BASE_URL}/trade-api-bff-portfolio/api/v1/portfolio"
LIMITS_URL = f"{BASE_URL}/trade-api-bff-limit/api/v1/limits"
MARKET_URL = f"{BASE_URL}/trade-api-market-data-connector/api/v1"
INFO_URL = f"{BASE_URL}/trade-api-information-service/api/v1"
OPERATIONS_URL = f"{BASE_URL}/trade-api-bff-operations/api/v1"
WS_URL = os.environ.get(
    "BIRZHEVOY_WS_URL",
    "wss://ws.broker.ru/trade-api-market-data-connector/api/v1/market-data/ws",
)
DISABLE_WS = os.environ.get("BIRZHEVOY_DISABLE_WS", "0") == "1"

_data_root = os.environ.get("BIRZHEVOY_HOME")
DATA_DIR = (
    Path(_data_root).expanduser()
    if _data_root
    else Path.home() / ".local/share/birzhevoy-robot"
)
DATABASE_FILE = DATA_DIR / "terminal.sqlite3"

DEFAULT_CLASS_CODE = "TQBR"
DEFAULT_TIMEFRAME = "M5"
TIMEFRAMES = ("M1", "M5", "M15", "M30", "H1", "H4", "D")
