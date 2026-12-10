"""Библиотека знаний (гипотез) — ТЗ раздел 4 и «Библиотека знаний» 2.2.

Каждая карточка — это БУДУЩИЙ признак / исследовательская гипотеза, а не
автоматическое обещание прибыли. У каждой записи: источники, дата/версия и
маркировка уровня доказательности (evidence level).

Уровни доказательности:
  research   — опубликовано исследование на ограниченной выборке, перенос на MOEX не доказан
  concept    — рабочая идея/гипотеза, требует вневыборочной проверки на целевых данных
  conflicting— источники противоречат друг другу; поддержка не считается установленной
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List

KNOWLEDGE_VERSION = "0.8.0"

SOURCES = {
    "osler2000": "Osler C.L. (2000) Support for Resistance: Technical Analysis and Intraday "
                 "Exchange Rates. NY Fed Economic Policy Review. "
                 "https://www.newyorkfed.org/research/epr/00v06n2/0007osle.html",
    "osler2002": "Osler C.L. (2002) Currency Orders and Exchange-Rate Dynamics. NY Fed Staff Report 125. "
                 "https://www.newyorkfed.org/medialibrary/media/research/staff_reports/sr125.pdf",
    "cont2014": "Cont R., Kukanov A., Stoikov S. (2014) The Price Impact of Order Book Events. "
                "Journal of Financial Econometrics, 12(1), 47–88. arXiv:1011.6402",
    "xu2020": "Xu K., Gould M.D., Howison S.D. (2020) Multi-Level Order-Flow Imbalance in a Limit "
              "Order Book. Market Microstructure and Liquidity. arXiv:1907.06230",
    "do2023": "Do B.L., Putniņš T.J. (2023) Detecting Layering and Spoofing in Markets. SSRN 4525036",
    "hasbrouck2013": "Hasbrouck J., Saar G. (2013) Low-Latency Trading. Journal of Financial Markets, "
                     "16(4), 646–679.",
    "bailey2017": "Bailey D.H. et al. (2017) The Probability of Backtest Overfitting. "
                  "Journal of Computational Finance, 20(4).",
    "bcs_docs": "Документация БКС Trade API: https://trade-api.bcs.ru/ (проверено описательно 10.12.2026)",
}


@dataclass
class KnowledgeCard:
    key: str
    title: str
    summary: str
    detail: str
    evidence: str          # research | concept | conflicting
    sources: List[str]
    version: str = KNOWLEDGE_VERSION
    transfer_caveat: str = ""


CARDS: List[KnowledgeCard] = [
    KnowledgeCard(
        key="support_resistance",
        title="Уровни поддержки/сопротивления",
        summary="Зоны, а не точные линии: swing high/low, экстремумы сессии, исторические реакции.",
        detail=("Строим кандидатные зоны и нормируем ширину на минимальный шаг цены и волатильность. "
                "Оценку зоны формируем из давности, независимых реакций, поведения цены после касаний, "
                "оборота/потока в зоне и совпадения с другими масштабами. Не используем будущие данные; "
                "уровни могут ослабевать, исчезать или менять функцию."),
        evidence="research",
        sources=["osler2000", "osler2002"],
        transfer_caveat=("Osler нашла информацию об остановках тренда на минутных котировках валют "
                         "1996–1998; качество различалось между фирмами/валютами. На российских акциях "
                         "эффект не доказан — нужен отдельный тест."),
    ),
    KnowledgeCard(
        key="orderbook_imbalance",
        title="Дисбаланс стакана и OFI/MLOFI",
        summary="OBI=(bidQty−askQty)/(bidQty+askQty); OFI учитывает изменение очередей и цен bid/ask.",
        detail=("Snapshot imbalance — приближение; явно указываем глубину/ценовой диапазон и время снимка. "
                "Order Flow Imbalance требует упорядоченного потока событий; при агрегированном snapshot "
                "признак приближённый и помечается в UI. Multi-level OFI — отдельная гипотеза (Xu et al.): "
                "добавление уровней улучшило вневыборочное качество на 6 ликвидных акциях Nasdaq; "
                "глубину и регуляризацию надо проверить на бумагах MOEX."),
        evidence="research",
        sources=["cont2014", "xu2020"],
        transfer_caveat=("Cont/Kukanov/Stoikov: краткосрочное изменение mid-price связано с OFI, но это не "
                         "гарантия будущей доходности. Перенос коэффициентов на MOEX — отдельная проверка."),
    ),
    KnowledgeCard(
        key="large_volume_absorption",
        title="Крупный объём и поглощение",
        summary="Нормируем размер на типичную активность бумаги/время, глубину и волатильность.",
        detail=("Абсолютный порог в лотах не подходит всем инструментам. Раздельно считаем одиночный "
                "крупный принт и серию. Кандидат поглощения: агрессивный объём у зоны, но цена мало "
                "продвигается; встречная очередь исполняется/восстанавливается; дальнейшая цена "
                "подтверждает отбой. Чувствительно к частоте снимков и скрытой ликвидности. "
                "Сам крупный принт не показывает личность участника, мотив или направление."),
        evidence="concept",
        sources=["hasbrouck2013"],
        transfer_caveat="Гипотеза, чувствительная к частоте снимков и скрытой ликвидности; требует теста на MOEX.",
    ),
    KnowledgeCard(
        key="approach_speed",
        title="Скорость подхода к уровню",
        summary="Расстояние до границы зоны, скорость/ускорение цены, темп принтов, спред, глубина.",
        detail=("Измеряем нормированно на тик, волатильность и типичную активность инструмента для "
                "времени сессии. Быстрый подход + устойчивый направленный поток + истощение встречной "
                "глубины может повышать риск пробоя; быстрый подход в пополняемую ликвидность при слабом "
                "продвижении может соответствовать поглощению. Ни одна трактовка не универсальна."),
        evidence="concept",
        sources=["hasbrouck2013"],
        transfer_caveat="Фиксированные пороги сначала калибруются, затем проверяются вне выборки.",
    ),
    KnowledgeCard(
        key="breakout_falsebreak",
        title="Пробой и ложный пробой",
        summary="Требуется прохождение буфера, удержание/закрепление либо ретест и подтверждение потоком.",
        detail=("Одного касания, тени свечи или единичного объёмного принта недостаточно. Быстрый возврат "
                "внутрь зоны, разворот потока, исчезновение видимой ликвидности, широкий спред или "
                "просроченные данные — основания не подтверждать/отменить гипотезу. Правило задаётся ДО "
                "теста и не меняется задним числом под известный результат."),
        evidence="concept",
        sources=["bcs_docs"],
        transfer_caveat="Чувствительно к порогам и качеству данных; требует walk-forward проверки.",
    ),
    KnowledgeCard(
        key="bounce",
        title="Отбой",
        summary="Цена взаимодействует с зоной; агрессивный поток встречает ликвидность; продвижение замедляется.",
        detail=("Затем — отдаление от зоны и подтверждение потоком. Одну видимую «стену» не считаем "
                "доказательством. Инвалидация сценария определяется отдельно и заранее."),
        evidence="concept",
        sources=["osler2000", "osler2002"],
        transfer_caveat="Отдельно формализовать сценарий отбоя и пробоя с закреплением/ретестом на MOEX.",
    ),
    KnowledgeCard(
        key="htf_4h_10m_micro",
        title="Сочетание 4ч, 10м и микроструктуры",
        summary="H4 — контекст тренда/крупные зоны; M10 — внутридневной сетап; стакан/сделки — триггер.",
        detail=("Стартовая схема проектирования, а не установленная иерархия значимости. Система должна "
                "сравнивать H4, M10, L2 и их сочетание на последовательных вневыборочных данных по каждому "
                "инструменту, временному режиму и волатильности. M10 — локальная агрегация из M1, не "
                "штатный таймфрейм БКС."),
        evidence="concept",
        sources=["xu2020", "bcs_docs"],
        transfer_caveat="Приоритет таймфреймов должен подтверждаться данными, а не задаваться априори.",
    ),
    KnowledgeCard(
        key="liquidity_spoofing",
        title="Устойчивость ликвидности и распознавание spoofing",
        summary="Показываем длительность сохранения объёма, пополнение, частоту смены дисбаланса.",
        detail=("Если feed не раскрывает отдельные add/cancel/execute и ID заявок, классифицируем только "
                "«ликвидность быстро меняется/низкая надёжность», а не намерение участника. Даже богатые "
                "академические методы spoofing используют комбинации метрик и имеют ложные срабатывания; "
                "подозрительный паттерн ≠ доказательство манипуляции."),
        evidence="research",
        sources=["do2023", "hasbrouck2013"],
        transfer_caveat=("Методы layering/spoofing имеют ложные срабатывания; на MOEX нужна собственная "
                         "калибровка. Подозрение ≠ доказательство манипуляции."),
    ),
    KnowledgeCard(
        key="backtest_overfit",
        title="Переобучение бэктеста",
        summary="Подбор порогов на всей истории даёт ложную уверенность; нужен out-of-sample тест.",
        detail=("Фиксируем варианты параметров до теста и проверяем walk-forward/out-of-sample с комиссией, "
                "очередью, частичными исполнениями и задержками. Нельзя менять правило задним числом под "
                "известный результат."),
        evidence="research",
        sources=["bailey2017"],
        transfer_caveat="Относится ко всем стратегиям: никаких порогов «подогнанных» под всю историю.",
    ),
]


def get_cards() -> List[KnowledgeCard]:
    return CARDS


def get_card(key: str) -> KnowledgeCard | None:
    for c in CARDS:
        if c.key == key:
            return c
    return None
