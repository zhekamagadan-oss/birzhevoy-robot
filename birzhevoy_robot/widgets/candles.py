"""График японских свечей (QWidget, только QtGui — без сторонних библиотек).

Возможности:
- свечи OHLCV, зелёные/красные тела, фитили;
- сетка и подписи цены/времени;
- гистограмма объёмов снизу, окрашена по направлению свечи;
- объёмный профиль (гистограмма по ценовым уровням) справа;
- уровни цены: вход, стоп-лосс, тейк-профит;
- перекрестие с подсказкой OHLCV по свече под курсором;
- прокрутка колесом и перетаскивание для истории.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from PyQt5.QtCore import QPoint, QPointF, QRectF, Qt, pyqtSignal
from PyQt5.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPen, QPolygonF
from PyQt5.QtWidgets import QWidget

from ..bcs import Candle
from ..theme import BORDER, GRID, MUTED, PANEL, TEXT
from ..theme import mono_font

UP = QColor("#16c784")
DOWN = QColor("#f6465d")
UP_SOFT = QColor(22, 199, 132, 70)
DOWN_SOFT = QColor(246, 70, 93, 70)
PROFILE = QColor(59, 130, 246, 46)
PROFILE_EDGE = QColor(59, 130, 246, 120)
CROSS = QColor(137, 150, 171, 150)
PRICE_LINE = QColor(59, 130, 246, 220)
STOP_LINE = QColor(246, 70, 93, 230)
TAKE_LINE = QColor(22, 199, 132, 230)


@dataclass
class PriceLevels:
    """Уровни будущей/текущей сделки.

    side — направление: строка BUY/SELL. От неё зависит подпись и цвет уровней,
    чтобы на графике было видно, чего ждём: роста (покупка) или падения (продажа).
    """

    entry: Optional[float] = None
    stop: Optional[float] = None
    take: Optional[float] = None
    side: str = "BUY"


class CandlesChart(QWidget):
    candle_hovered = pyqtSignal(object)  # Candle | None

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(340, 230)
        self.setMouseTracking(True)
        self._candles: list[Candle] = []
        self._timeframe = "M5"
        self._levels = PriceLevels()
        self._offset = 0          # сколько баров «назад» прокручено
        self._hover_index: Optional[int] = None
        self._hover_pos: Optional[QPoint] = None
        self._drag_origin: Optional[QPoint] = None
        self._drag_offset0 = 0
        self._price_font = mono_font(8)
        self._label_font = mono_font(8)

    # --- данные --------------------------------------------------------------
    def set_candles(self, candles: list[Candle], timeframe: str) -> None:
        self._candles = list(candles)
        self._timeframe = timeframe
        self._offset = 0
        self.update()

    def _entry_color(self):
        """Цвет входа: зелёный для покупки, красный для продажи — видно направление."""
        return QColor("#22c55e") if str(self._levels.side).upper() != "SELL" else QColor("#f6465d")

    def set_levels(self, levels: PriceLevels) -> None:
        self._levels = levels
        self.update()

    @property
    def candles(self) -> list[Candle]:
        return self._candles

    def update_last_price(self, price: float) -> None:
        """Тянуть последнюю свечу за ценой из потока: high/low/close меняются вживую."""
        if not self._candles or not price or price <= 0:
            return
        last = self._candles[-1]
        changed = False
        if price > last.high:
            last.high = price
            changed = True
        if price < last.low:
            last.low = price
            changed = True
        if last.close != price:
            last.close = price
            changed = True
        if changed:
            self.update()

    # --- геометрия -----------------------------------------------------------
    def _plot_rects(self) -> tuple[QRectF, QRectF, QRectF, int]:
        w, h = self.width(), self.height()
        left, right, top, bottom = 8.0, 64.0, 10.0, 22.0
        volume_h = max(48.0, (h - top - bottom) * 0.2)
        price_h = h - top - bottom - volume_h - 8
        profile_w = 62.0 if w > 560 else 0.0
        inner_w = w - left - right - profile_w
        price_rect = QRectF(left, top, inner_w, price_h)
        volume_rect = QRectF(left, price_rect.bottom() + 8, inner_w, volume_h)
        profile_rect = QRectF(left + inner_w, top, profile_w, price_h)
        return price_rect, volume_rect, profile_rect, int(profile_w)

    def _visible_candles(self, price_rect: QRectF) -> list[Candle]:
        if not self._candles:
            return []
        bar_w = 9.0
        count = max(10, int(price_rect.width() // bar_w))
        end = len(self._candles) - self._offset
        start = max(0, end - count)
        end = max(0, end)
        return self._candles[start:end]

    @staticmethod
    def _price_range(candles: list[Candle], levels: PriceLevels) -> tuple[float, float]:
        """Диапазон шкалы — по свечам.

        Уровень (вход/SL/TP) учитывается только если он рядом с рынком: иначе один
        «чужой» стоп-лосс от другого инструмента сплющивал свечи в линию
        (шкала 52…100 при цене 54.8). Далёкие уровни рисуются стрелкой у края.
        """
        highs = [c.high for c in candles if c.high > 0]
        lows = [c.low for c in candles if c.low > 0]
        if not highs or not lows:
            return 0.0, 1.0
        hi, lo = max(highs), min(lows)
        span = (hi - lo) or (hi * 0.01) or 0.5
        # насколько уровень может выйти за свечи: не меньше 3% цены, чтобы
        # «нормальные» SL/TP (1–2%) всегда попадали в шкалу
        margin = max(span, hi * 0.03)
        for value in (levels.entry, levels.stop, levels.take):
            if value and lo - margin <= value <= hi + margin:
                hi, lo = max(hi, value), min(lo, value)
        pad = ((hi - lo) * 0.06) or (hi * 0.01) or 0.5
        return lo - pad, hi + pad

    @staticmethod
    def _level_in_range(value: float, lo: float, hi: float) -> bool:
        return bool(value) and lo <= value <= hi

    # --- отрисовка -----------------------------------------------------------
    def paintEvent(self, event) -> None:  # noqa: N802 (Qt API)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, False)
        painter.fillRect(self.rect(), QColor(PANEL))

        price_rect, volume_rect, profile_rect, profile_w = self._plot_rects()
        right_margin = 64.0
        candles = self._visible_candles(price_rect)

        if not candles:
            painter.setPen(QColor(MUTED))
            painter.drawText(self.rect(), Qt.AlignCenter, "Нет данных свечей.\nПодключитесь к счёту БКС и выберите бумагу.")
            return

        lo, hi = self._price_range(candles, self._levels)
        span = (hi - lo) or 1.0

        def y_of(price: float) -> float:
            return price_rect.bottom() - (price - lo) / span * price_rect.height()

        def x_of(index: int, count: int, bar_w: float) -> float:
            return price_rect.left() + index * bar_w + bar_w / 2

        count = len(candles)
        bar_w = price_rect.width() / count
        body_w = max(1.5, min(bar_w * 0.66, 12.0))

        # --- сетка и подписи цены
        grid_pen = QPen(QColor(GRID))
        grid_pen.setWidth(1)
        painter.setFont(self._price_font)
        fm = QFontMetrics(self._price_font)
        steps = 6
        for i in range(steps + 1):
            price = lo + span * i / steps
            y = y_of(price)
            painter.setPen(grid_pen)
            painter.drawLine(QPointF(price_rect.left(), y), QPointF(price_rect.right(), y))
            label = _fmt_price(price)
            painter.setPen(QColor(MUTED))
            painter.drawText(QRectF(self.width() - right_margin + 4, y - fm.height() / 2,
                                    right_margin - 6, fm.height()),
                             Qt.AlignLeft | Qt.AlignVCenter, label)

        # --- подписи времени
        painter.setPen(grid_pen)
        painter.drawLine(QPointF(price_rect.left(), price_rect.bottom()),
                         QPointF(price_rect.right(), price_rect.bottom()))
        label_every = max(1, count // 6)
        for i in range(0, count, label_every):
            x = x_of(i, count, bar_w)
            painter.setPen(QColor(MUTED))
            painter.drawText(QRectF(x - 34, volume_rect.bottom() + 3, 68, 16),
                             Qt.AlignCenter, self._format_time(candles[i].time))

        # --- объёмы
        max_vol = max((c.volume for c in candles), default=0) or 1.0
        for i, candle in enumerate(candles):
            x = x_of(i, count, bar_w)
            h = (candle.volume / max_vol) * (volume_rect.height() - 4)
            color = UP_SOFT if candle.close >= candle.open else DOWN_SOFT
            painter.fillRect(QRectF(x - body_w / 2, volume_rect.bottom() - h, body_w, h), color)

        # --- объёмный профиль
        if profile_w > 0:
            self._paint_profile(painter, candles, profile_rect, lo, hi)

        # --- уровни (стоп/тейк/вход); далёкие — стрелкой у верхнего/нижнего края
        for value, color, caption in (
            (self._levels.take, TAKE_LINE, "Тейк"),
            (self._levels.stop, STOP_LINE, "Стоп"),
            (self._levels.entry, self._entry_color(),
             "Продажа" if str(self._levels.side).upper() == "SELL" else "Покупка"),
        ):
            if not value:
                continue
            text = f"{caption} {_fmt_price(value)}"
            if lo <= value <= hi:
                y = y_of(value)
                pen = QPen(color)
                pen.setStyle(Qt.DashLine)
                painter.setPen(pen)
                painter.drawLine(QPointF(price_rect.left(), y), QPointF(price_rect.right(), y))
                painter.setPen(color)
                painter.drawText(QRectF(price_rect.left() + 4, y - 14, 170, 13),
                                 Qt.AlignLeft | Qt.AlignVCenter, text)
                continue
            # уровень вне шкалы: не растягиваем график, а показываем у края
            above = value > hi
            y = price_rect.top() + 7 if above else price_rect.bottom() - 7
            arrow = "▲" if above else "▼"
            painter.setPen(color)
            painter.drawText(QRectF(price_rect.left() + 4, y - 7, 200, 14),
                             Qt.AlignLeft | Qt.AlignVCenter, f"{arrow} {text}")

        # --- свечи
        for i, candle in enumerate(candles):
            x = x_of(i, count, bar_w)
            rising = candle.close >= candle.open
            color = UP if rising else DOWN
            painter.setPen(QPen(color))
            painter.drawLine(QPointF(x, y_of(candle.high)), QPointF(x, y_of(candle.low)))
            body_top = y_of(max(candle.open, candle.close))
            body_bottom = y_of(min(candle.open, candle.close))
            height = max(1.0, body_bottom - body_top)
            rect = QRectF(x - body_w / 2, body_top, body_w, height)
            painter.fillRect(rect, QBrush(color))

        # --- последняя цена
        last = candles[-1]
        y = y_of(last.close)
        pen = QPen(QColor(TEXT))
        pen.setStyle(Qt.DotLine)
        painter.setPen(pen)
        painter.drawLine(QPointF(price_rect.left(), y), QPointF(price_rect.right(), y))
        tag = QRectF(self.width() - right_margin + 2, y - 9, right_margin - 4, 18)
        painter.fillRect(tag, UP if last.close >= last.open else DOWN)
        painter.setPen(QColor("#0b0f14"))
        painter.drawText(tag, Qt.AlignCenter, _fmt_price(last.close))

        # --- перекрестие и подсказка
        if self._hover_index is not None and 0 <= self._hover_index < len(candles) and self._hover_pos:
            self._paint_crosshair(painter, candles, price_rect, lo, hi, bar_w, count)

    def _paint_profile(self, painter: QPainter, candles: list[Candle], rect: QRectF,
                       lo: float, hi: float) -> None:
        if rect.width() < 20:
            return
        bins = 24
        span = (hi - lo) or 1.0
        buckets = [0.0] * bins
        for candle in candles:
            # объём раскладываем по диапазону свечи, а не только точкой:
            # иначе профиль рисует случайные пики по одной цене
            low_idx = int((candle.low - lo) / span * bins)
            high_idx = int((candle.high - lo) / span * bins)
            low_idx = min(max(low_idx, 0), bins - 1)
            high_idx = min(max(high_idx, 0), bins - 1)
            touched = max(1, high_idx - low_idx + 1)
            share = max(candle.volume, 1.0) / touched
            for idx in range(low_idx, high_idx + 1):
                buckets[idx] += share
        # чуть сглаживаем, чтобы профиль читался как зона, а не как шум
        smooth = list(buckets)
        for i in range(1, bins - 1):
            smooth[i] = (buckets[i - 1] + buckets[i] * 2 + buckets[i + 1]) / 4
        buckets = smooth
        top = max(buckets) or 1.0
        h = rect.height() / bins
        painter.setPen(QPen(PROFILE_EDGE))
        for i, value in enumerate(buckets):
            y = rect.bottom() - (i + 1) * h
            w = (value / top) * (rect.width() - 6)
            if w <= 0.3:
                continue
            painter.fillRect(QRectF(rect.right() - w, y + 0.5, w, max(1.0, h - 1.0)), PROFILE)
        painter.setPen(QPen(QColor(GRID)))
        painter.drawLine(QPointF(rect.left(), rect.top()), QPointF(rect.left(), rect.bottom()))

    def _paint_crosshair(self, painter: QPainter, candles: list[Candle], price_rect: QRectF,
                         lo: float, hi: float, bar_w: float, count: int) -> None:
        pos = self._hover_pos
        index = self._hover_index
        if pos is None:
            return
        if not price_rect.contains(QPointF(pos.x(), pos.y())):
            return
        painter.setPen(QPen(CROSS, 1, Qt.DashLine))
        painter.drawLine(QPointF(pos.x(), price_rect.top()), QPointF(pos.x(), price_rect.bottom()))
        painter.drawLine(QPointF(price_rect.left(), pos.y()), QPointF(price_rect.right(), pos.y()))
        price = hi - (pos.y() - price_rect.top()) / max(price_rect.height(), 1) * (hi - lo)
        painter.setPen(QColor(MUTED))
        painter.drawText(QRectF(price_rect.left() + 4, pos.y() - 16, 90, 14),
                         Qt.AlignLeft | Qt.AlignVCenter, _fmt_price(price))

        candle = candles[index]
        lines = [
            f"{candle.time:%d.%m.%Y %H:%M}  {self._timeframe}",
            f"O {_fmt_price(candle.open)}   H {_fmt_price(candle.high)}",
            f"L {_fmt_price(candle.low)}   C {_fmt_price(candle.close)}",
            f"V {_fmt_volume(candle.volume)}",
        ]
        painter.setFont(self._price_font)
        fm = QFontMetrics(self._price_font)
        box_w = max(fm.horizontalAdvance(line) for line in lines) + 16
        box_h = fm.height() * len(lines) + 12
        x = pos.x() + 14
        if x + box_w > price_rect.right():
            x = pos.x() - box_w - 14
        y = price_rect.top() + 8
        box = QRectF(x, y, box_w, box_h)
        painter.fillRect(box, QColor(18, 21, 28, 235))
        painter.setPen(QPen(QColor(BORDER)))
        painter.drawRect(box)
        painter.setPen(QColor(TEXT))
        for i, line in enumerate(lines):
            painter.drawText(QRectF(box.left() + 8, box.top() + 6 + i * fm.height(),
                                    box_w - 16, fm.height()),
                             Qt.AlignLeft | Qt.AlignVCenter, line)

    def _format_time(self, dt: datetime) -> str:
        minutes = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240}.get(
            self._timeframe.upper(), 5)
        if minutes >= 1440:
            return dt.strftime("%d.%m")
        return dt.strftime("%H:%M")

    # --- взаимодействие ------------------------------------------------------
    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        price_rect, _, _, _ = self._plot_rects()
        candles = self._visible_candles(price_rect)
        self._hover_pos = event.pos()
        if candles and price_rect.contains(QPointF(event.pos())):
            bar_w = price_rect.width() / len(candles)
            index = int((event.pos().x() - price_rect.left()) / max(bar_w, 1))
            if 0 <= index < len(candles):
                if index != self._hover_index:
                    self._hover_index = index
                    self.candle_hovered.emit(candles[index])
            else:
                self._hover_index = None
                self.candle_hovered.emit(None)
        else:
            self._hover_index = None
        if self._drag_origin is not None:
            delta = event.pos().x() - self._drag_origin.x()
            bar_w = max(price_rect.width() / max(len(candles), 1), 1)
            shift = int(delta // bar_w)
            self._offset = max(0, min(self._drag_offset0 + shift,
                                      max(0, len(self._candles) - 10)))
        self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover_index = None
        self._hover_pos = None
        self.candle_hovered.emit(None)
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._drag_origin = event.pos()
            self._drag_offset0 = self._offset

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_origin = None

    def wheelEvent(self, event) -> None:  # noqa: N802
        steps = event.angleDelta().y() // 120
        self._offset = max(0, min(self._offset - steps * 3,
                                  max(0, len(self._candles) - 10)))
        self.update()


def _fmt_price(value: float) -> str:
    if value >= 1000:
        return f"{value:,.2f}".replace(",", " ")
    if value >= 10:
        return f"{value:.2f}"
    return f"{value:.3f}".rstrip("0").rstrip(".")


def _fmt_volume(value: float) -> str:
    if value >= 1_000_000:
        return f"{value / 1_000_000:.2f}M"
    if value >= 1000:
        return f"{value / 1000:.1f}K"
    return f"{value:.0f}"
