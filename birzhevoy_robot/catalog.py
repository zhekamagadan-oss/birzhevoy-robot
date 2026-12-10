"""Начальный список инструментов. Цены в DEMO — синтетические."""

from decimal import Decimal

from .domain import Instrument


WATCHLIST = [
    Instrument("SBER", "Сбербанк", 10, tick_size=Decimal("0.01")),
    Instrument("GAZP", "Газпром", 10, tick_size=Decimal("0.01")),
    Instrument("LKOH", "ЛУКОЙЛ", 1, tick_size=Decimal("0.1")),
    Instrument("GMKN", "Норникель", 1, tick_size=Decimal("0.1")),
    Instrument("ROSN", "Роснефть", 1, tick_size=Decimal("0.01")),
    Instrument("NVTK", "НОВАТЭК", 1, tick_size=Decimal("0.1")),
    Instrument("TATN", "Татнефть", 1, tick_size=Decimal("0.1")),
    Instrument("MTSS", "МТС", 10, tick_size=Decimal("0.01")),
    Instrument("MGNT", "Магнит", 1, tick_size=Decimal("1")),
    Instrument("VTBR", "ВТБ", 1000, tick_size=Decimal("0.0001")),
    Instrument("ALRS", "АЛРОСА", 10, tick_size=Decimal("0.01")),
    Instrument("SNGS", "Сургутнефтегаз", 10, tick_size=Decimal("0.01")),
    Instrument("PLZL", "Полюс", 1, tick_size=Decimal("1")),
    Instrument("YDEX", "Яндекс", 1, tick_size=Decimal("1")),
    Instrument("MOEX", "Московская биржа", 10, tick_size=Decimal("0.01")),
    Instrument("AFLT", "Аэрофлот", 10, tick_size=Decimal("0.01")),
    Instrument("FEES", "Россети", 1000, tick_size=Decimal("0.0001")),
    Instrument("CHMF", "Северсталь", 1, tick_size=Decimal("0.1")),
]

DEMO_PRICES = {
    "SBER": Decimal("286.40"),
    "GAZP": Decimal("139.82"),
    "LKOH": Decimal("6235.0"),
    "GMKN": Decimal("142.15"),
    "ROSN": Decimal("317.80"),
    "NVTK": Decimal("1123.5"),
    "TATN": Decimal("712.4"),
    "MTSS": Decimal("232.80"),
    "MGNT": Decimal("6210"),
    "VTBR": Decimal("0.0258"),
    "ALRS": Decimal("49.81"),
    "SNGS": Decimal("25.41"),
    "PLZL": Decimal("16650"),
    "YDEX": Decimal("4510"),
    "MOEX": Decimal("198.72"),
    "AFLT": Decimal("58.31"),
    "FEES": Decimal("0.0942"),
    "CHMF": Decimal("1214.0"),
}

BY_TICKER = {instrument.ticker: instrument for instrument in WATCHLIST}
