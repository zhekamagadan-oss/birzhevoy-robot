"""Конфигурация приложения «Биржевой робот».

Здесь собраны константы версии, путей и базовые настройки безопасности.
Значения, помеченные как «проектные/не подтверждены», должны быть согласованы
пользователем перед включением реальной торговли (см. ТЗ, раздел 9 и 10).
"""

import os
from pathlib import Path

APP_NAME = "Биржевой робот"
APP_VERSION = "0.8.2-alpha"
APP_VERSION_CODE = 10  # монотонный номер сборки для anti-rollback
BUILD_DATE = "2026-12-10"

# Целевая среда
TARGET_OS = "Kali Linux (desktop)"

# Брокер / рынок
BROKER_NAME = "БКС"
MARKET_NAME = "Московская биржа (MOEX)"
DEFAULT_BOARD = "TQBR"  # основной класс инструментов для прототипа

# Базовые URL БКС Trade API (проверить по актуальной документации перед интеграцией).
# Источник: https://trade-api.bcs.ru/  (проверено описательно 10.12.2026)
BCS_API_BASE = "https://trade-api.bcs.ru"
BCS_TOKEN_URL = "https://trade-api.bcs.ru/api/v1/oauth/token"   # обмен refresh -> access (проверить)
BCS_PORTFOLIO_URL = "https://trade-api.bcs.ru/api/v1/portfolio"  # чтение портфеля (проверить)
BCS_AUTH_SCOPE_DEFAULT = "trade-api"  # read-only по умолчанию; write — отдельным подтверждением

# Лимиты API БКС (значения опубликованной таблицы; повторно сверить перед кодированием):
WS_MAX_CONNECTIONS = 20
WS_MAX_MESSAGES_PER_SEC = 10
WS_MAX_INSTRUMENTS = 100
HTTP_MAX_REQUESTS_PER_SEC = 10
HISTORY_MAX_BARS_PER_REQUEST = 1440
TRADES_SEARCH_MIN_DATE = "2026-01-26"  # данные начиная с этой даты
TRADES_SEARCH_MAX_RECORDS = 1000

# Часовой пояс биржи
EXCHANGE_TZ = "Europe/Moscow"  # UTC+3

# Директории данных (runtime-хранилище внутри каталога проекта)
BASE_DIR = Path(__file__).resolve().parent.parent  # .../birzhevoy_robot
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "robot.sqlite"
LOG_DIR = DATA_DIR / "logs"
STAGING_DIR = DATA_DIR / "staging"
BACKUP_DIR = DATA_DIR / "backups"

# Состояния автоматизации (ТЗ 2.3)
AUTOMATION_STATES = ["Только сигналы", "Paper trading", "Реальный счёт"]

# Типы стратегий (ТЗ 2.2 / 5)
STRATEGY_TYPES = ["По стакану", "По каналу", "По уровням"]

# Режимы мониторинга
MONITORING_MODES = ["Приоритетный", "Фоновый", "Выключен"]

# Состояния конвейера стратегий/исполнения (ТЗ, Приложение A)
PIPELINE_STATES = [
    "NO_SIGNAL",          # нет сигнала
    "WAIT_CONFIRMATION",  # есть кандидат, ждём подтверждения
    "BLOCK_DATA",         # блок: качество/свежесть данных
    "BLOCK_SESSION",      # блок: фаза сессии/бумага
    "BLOCK_LIQUIDITY",    # блок: спред/глубина/исполнимость
    "BLOCK_RISK",         # блок: риск/капитал/лимиты
    "BLOCK_BROKER_STATE", # блок: неизвестное состояние брокера/счёта
    "READY_PAPER",        # готов к бумажному (не к live) действию
]

# Проектные (не подтверждённые) значения retention/quota для UI «Журнал работы»
LOG_RETENTION_DAYS_OPTIONS = [7, 30, 90]
LOG_QUOTA_GB_DEFAULT = 2.0

# Доверенный публичный ключ обновлений (Ed25519).
# Приватный ключ НЕ входит в репозиторий/приложение; он хранится отдельно у владельца
# релизов (см. tools/build_release.py и birzhevoy_keys/ вне репозитория). Приватный ключ
# из этого демо-набора — только для примера; для продакшена сгенерируйте свой и замените
# публичный ключ ниже, а старый отзовите.
UPDATE_TRUSTED_PUBLIC_KEY_PEM = """-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAGDbrIjPYV3aZ+UmLB51ei0JHE9R0EVEm4t/CEKBFhI0=
-----END PUBLIC KEY-----
"""

# Индикатор «демо» для всех экранов, не подключённых к брокеру/бирже
DEMO_BANNER = ("ДЕМО / НЕ ПОДКЛЮЧЕНО К БКС: данные не являются биржевыми. "
               "Кнопки не открывают порты и не отправляют поручений.")

# Состояния сервера Android-связи
ANDROID_SERVER_STATES = ["выключен", "запускается", "работает", "ошибка"]


def ensure_dirs() -> None:
    """Создать runtime-директории, если их нет."""
    for d in (DATA_DIR, LOG_DIR, STAGING_DIR, BACKUP_DIR):
        d.mkdir(parents=True, exist_ok=True)


# Тикеры-примеры для списка наблюдения (все ВЫКЛ по умолчанию, см. ТЗ 2.2)
DEFAULT_WATCHLIST = [
    "SBER", "GAZP", "LKOH", "MGNT", "TATN",
    "ROSN", "VTBR", "SBERP", "CHMF", "NVTK",
    "PLZL", "MOEX", "ALRS", "PHOR", "AFKS",
]
