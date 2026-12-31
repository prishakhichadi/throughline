"""Charts painted from the design tokens: score ring, bars, line and trend charts.

No plotting library: a few hundred lines of QPainter keep the app small, match the
theme exactly in light and dark, and use tabular figures so numbers line up.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from throughline.ui.assets import display_font, ui_font
from throughline.ui.motion import Tween, curve, reduced_motion
from throughline.ui.theme import current, manager
from throughline.ui.tokens import MOTION, RADIUS, SPACE, TYPE, Easing

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from PySide6.QtGui import QMouseEvent, QPaintEvent

GOOD_COVERAGE: Final = 0.85


def coverage_tone(ratio: float) -> str:
    """Mint when the talk landed, amber when it needs another pass. Lilac is the
    brand and the controls, so a score never borrows it."""
    return "success" if ratio >= GOOD_COVERAGE else "attention"


class CountUp(QVariantAnimation):
    """Eases a number from 0 to its value once, the first time it's shown."""

    def __init__(self, owner: QWidget, on_value: Callable[[float], None]) -> None:
        super().__init__(owner)
        self.setDuration(MOTION.count_up)
        self.setEasingCurve(curve(Easing.STANDARD))
        self.valueChanged.connect(lambda v: on_value(float(v)))

    def run(self, target: float) -> None:
        self.stop()
        if reduced_motion():
            self.valueChanged.emit(float(target))
            return
        self.setStartValue(0.0)
        self.setEndValue(float(target))
        self.start()


class Ring(QWidget):
    """A circular progress ring with the percentage in the middle."""

    def __init__(
        self,
        value: float = 0.0,
        *,
        size: int = 44,
        thickness: float = 4.0,
        serif: bool = False,
        caption: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._value = value
        self._shown = value
        self._thickness = thickness
        self._serif = serif
        self._caption = caption
        self._count = CountUp(self, self._on_count)
        self.setFixedSize(size, size)
        self.setAccessibleName(f"{round(value * 100)} percent covered")
        manager().changed.connect(self.update)

    def set_value(self, value: float, *, animate: bool = False) -> None:
        self._value = max(0.0, min(1.0, value))
        self.setAccessibleName(f"{round(self._value * 100)} percent covered")
        if animate:
            self._count.run(self._value)
        else:
            self._shown = self._value
            self.update()

    def shown_value(self) -> float:
        return self._shown

    def _on_count(self, value: float) -> None:
        self._shown = value
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        p = current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = self._thickness
        rect = QRectF(self.rect()).adjusted(t / 2 + 1, t / 2 + 1, -t / 2 - 1, -t / 2 - 1)
        track = QColor(p.text)
        track.setAlphaF(0.08)
        painter.setPen(QPen(track, t, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawEllipse(rect)
        tone = p.success if self._value >= GOOD_COVERAGE else p.attention
        painter.setPen(QPen(QColor(tone), t, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        span = -round(self._shown * 360 * 16)
        if span:
            painter.drawArc(rect, 90 * 16, span)
        size = self.width()
        if self._serif:
            font = display_font(round(size * 0.3))
        else:
            font = ui_font(max(10, round(size * 0.27)), QFont.Weight.DemiBold, tabular=True)
        painter.setFont(font)
        painter.setPen(QColor(p.text))
        number = f"{round(self._shown * 100)}"
        inner = QRectF(self.rect())
        if self._caption:
            inner.adjust(0, -size * 0.06, 0, -size * 0.06)
        metrics = QFontMetricsF(font)
        percent_font = ui_font(
            max(9, round(size * (0.12 if self._serif else 0.17))), QFont.Weight.Medium
        )
        percent_w = QFontMetricsF(percent_font).horizontalAdvance("%")
        number_w = metrics.horizontalAdvance(number)
        x = inner.center().x() - (number_w + percent_w) / 2
        baseline = inner.center().y() + metrics.capHeight() / 2
        painter.drawText(QPointF(x, baseline), number)
        painter.setFont(percent_font)
        painter.setPen(QColor(p.text_secondary))
        painter.drawText(QPointF(x + number_w + 1, baseline), "%")
        if self._caption:
            painter.setFont(ui_font(TYPE.caption))
            painter.setPen(QColor(p.text_secondary))
            painter.drawText(
                QRectF(0, baseline + size * 0.06, size, 20),
                Qt.AlignmentFlag.AlignHCenter,
                self._caption,
            )


@dataclass(frozen=True, slots=True)
class BarRow:
    label: str
    value: float
    """0..1 fill."""
    trailing: str
    tone: str = "accent"
    detail: str = ""


class BarList(QWidget):
    """Labelled horizontal bars, one per row. Rows can be clicked (``row_clicked``)."""

    row_clicked = Signal(int)
    ROW_H: Final = 34

    def __init__(
        self,
        rows: Sequence[BarRow] = (),
        *,
        clickable: bool = False,
        label_width: int = 200,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._rows = list(rows)
        self._clickable = clickable
        self._label_width = label_width
        self._hover = -1
        self._grow = Tween(self, MOTION.count_up, value=1.0)
        self._grow.changed.connect(self.update)
        self.setMouseTracking(clickable)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        manager().changed.connect(self.update)

    def set_rows(self, rows: Sequence[BarRow], *, animate: bool = False) -> None:
        self._rows = list(rows)
        self.setFixedHeight(max(1, len(self._rows)) * self.ROW_H)
        if animate:
            self._grow.jump(0.0)
            self._grow.to(1.0)
        self.update()

    def rows(self) -> list[BarRow]:
        return list(self._rows)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(480, max(1, len(self._rows)) * self.ROW_H)

    def _row_at(self, y: float) -> int:
        index = int(y // self.ROW_H)
        return index if 0 <= index < len(self._rows) else -1

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        row = self._row_at(event.position().y())
        if row != self._hover:
            self._hover = row
            self.setCursor(
                Qt.CursorShape.PointingHandCursor if row >= 0 else Qt.CursorShape.ArrowCursor
            )
            self.update()

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        self._hover = -1
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if self._clickable:
            row = self._row_at(event.position().y())
            if row >= 0:
                self.row_clicked.emit(row)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        p = current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        label_font = ui_font(TYPE.small)
        number_font = ui_font(TYPE.small, QFont.Weight.Medium, tabular=True)
        trailing_w = 64
        for i, row in enumerate(self._rows):
            top = i * self.ROW_H
            if self._clickable and i == self._hover:
                fill = QColor(p.text)
                fill.setAlphaF(0.045)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(fill)
                painter.drawRoundedRect(
                    QRectF(-4, top + 2, self.width() + 8, self.ROW_H - 4), RADIUS.sm, RADIUS.sm
                )
            painter.setFont(label_font)
            painter.setPen(QColor(p.text))
            metrics = QFontMetricsF(label_font)
            text = metrics.elidedText(
                row.label, Qt.TextElideMode.ElideRight, self._label_width - SPACE.md
            )
            painter.drawText(
                QRectF(0, top, self._label_width, self.ROW_H), Qt.AlignmentFlag.AlignVCenter, text
            )
            bar_left = self._label_width
            bar_w = max(10.0, self.width() - bar_left - trailing_w - SPACE.md)
            track = QRectF(bar_left, top + self.ROW_H / 2 - 4, bar_w, 8)
            track_color = QColor(p.text)
            track_color.setAlphaF(0.07)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(track_color)
            painter.drawRoundedRect(track, 4, 4)
            filled = QRectF(track)
            filled.setWidth(max(0.0, track.width() * row.value * self._grow.value))
            tone = {
                "accent": p.accent,
                "success": p.success,
                "attention": p.attention,
                "neutral": p.text_secondary,
            }.get(row.tone, p.accent)
            painter.setBrush(QColor(tone))
            if filled.width() >= 1:
                painter.drawRoundedRect(filled, 4, 4)
            painter.setFont(number_font)
            painter.setPen(QColor(p.text_secondary))
            painter.drawText(
                QRectF(self.width() - trailing_w, top, trailing_w, self.ROW_H),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                row.trailing,
            )


@dataclass(frozen=True, slots=True)
class Series:
    xs: tuple[float, ...]
    ys: tuple[float, ...]


class LineChart(QWidget):
    """A smooth line with a soft area fill, an optional shaded band and dots.

    ``x_label`` and ``y_label`` format axis ticks; ``band`` shades a target range
    (e.g. a comfortable speaking pace) so the line reads at a glance.
    """

    def __init__(
        self,
        *,
        x_label: Callable[[float], str] = lambda v: f"{v:.0f}",
        y_label: Callable[[float], str] = lambda v: f"{v:.0f}",
        band: tuple[float, float] | None = None,
        band_label: str = "",
        dots: bool = False,
        y_floor: float | None = None,
        y_ceiling: float | None = None,
        height: int = 180,
        x_ticks: Callable[[float, float], list[float]] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._series = Series((), ())
        self._x_label = x_label
        self._x_ticks = x_ticks
        self._y_label = y_label
        self._band = band
        self._band_label = band_label
        self._dots = dots
        self._floor = y_floor
        self._ceiling = y_ceiling
        self._reveal = Tween(self, MOTION.count_up, value=1.0)
        self._reveal.changed.connect(self.update)
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        manager().changed.connect(self.update)

    def set_series(
        self, xs: Sequence[float], ys: Sequence[float], *, animate: bool = False
    ) -> None:
        self._series = Series(tuple(xs), tuple(ys))
        if animate:
            self._reveal.jump(0.0)
            self._reveal.to(1.0)
        self.update()

    def _y_range(self) -> tuple[float, float]:
        ys = list(self._series.ys) + (list(self._band) if self._band else [])
        low = min(ys) if ys else 0.0
        high = max(ys) if ys else 1.0
        if self._floor is not None:
            low = min(low, self._floor) if self._floor < low else self._floor
        if self._ceiling is not None:
            high = self._ceiling
        if high - low < 1e-6:
            high = low + 1
        pad = (high - low) * 0.12
        return (
            low - pad if self._floor is None else low,
            high + pad if self._ceiling is None else high,
        )

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        p = current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        tick_font = ui_font(TYPE.caption, tabular=True)
        painter.setFont(tick_font)
        metrics = QFontMetricsF(tick_font)
        low, high = self._y_range()
        ticks = _nice_ticks(low, high, 5)
        left = (
            max(metrics.horizontalAdvance(self._y_label(t)) for t in ticks) + SPACE.sm
            if ticks
            else 24
        )
        # Inset by a dot's radius so the first and last points are never clipped.
        plot = QRectF(left, SPACE.sm, self.width() - left - SPACE.sm, self.height() - SPACE.sm - 24)

        def to_y(v: float) -> float:
            return plot.bottom() - (v - low) / (high - low) * plot.height()

        grid = QColor(p.text)
        grid.setAlphaF(0.07)
        for t in ticks:
            y = to_y(t)
            if plot.top() - 1 <= y <= plot.bottom() + 1:
                painter.setPen(QPen(grid, 1))
                painter.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
                painter.setPen(QColor(p.text_muted))
                painter.drawText(
                    QRectF(0, y - 8, left - SPACE.sm, 16),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    self._y_label(t),
                )
        self._paint_band(painter, plot, to_y)
        if not self._series.xs:
            return
        self._paint_series(painter, plot, to_y, metrics)

    def _paint_band(self, painter: QPainter, plot: QRectF, to_y: Callable[[float], float]) -> None:
        p = current()
        if self._band:
            band_top, band_bottom = to_y(self._band[1]), to_y(self._band[0])
            shade = QColor(p.accent)
            shade.setAlphaF(0.08)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(shade)
            painter.drawRect(QRectF(plot.left(), band_top, plot.width(), band_bottom - band_top))
            if self._band_label:
                painter.setPen(QColor(p.accent))
                painter.drawText(
                    QRectF(plot.left() + SPACE.sm, band_top + 2, plot.width(), 16),
                    Qt.AlignmentFlag.AlignLeft,
                    self._band_label,
                )

    def _paint_series(
        self,
        painter: QPainter,
        plot: QRectF,
        to_y: Callable[[float], float],
        metrics: QFontMetricsF,
    ) -> None:
        xs, ys = self._series.xs, self._series.ys
        x_low, x_high = min(xs), max(xs)
        span = (x_high - x_low) or 1.0

        def to_x(v: float) -> float:
            return (
                plot.left() + (v - x_low) / span * plot.width()
                if len(xs) > 1
                else plot.center().x()
            )

        points = [QPointF(to_x(x), to_y(y)) for x, y in zip(xs, ys, strict=True)]
        if self._x_ticks is not None and len(xs) > 1:
            ticks = [t for t in self._x_ticks(x_low, x_high) if x_low <= t <= x_high]
            anchors = [(to_x(t), self._x_label(t)) for t in ticks]
        else:
            anchors = self._data_anchors(points)
        self._paint_x_labels(painter, anchors, plot, metrics)
        self._paint_line(painter, points, plot)

    def _data_anchors(self, points: list[QPointF]) -> list[tuple[float, str]]:
        xs = self._series.xs
        count = min(len(xs), 6)
        indexes = sorted({round(i * (len(xs) - 1) / max(1, count - 1)) for i in range(count)})
        return [(points[i].x(), self._x_label(xs[i])) for i in indexes]

    def _paint_x_labels(
        self,
        painter: QPainter,
        anchors: list[tuple[float, str]],
        plot: QRectF,
        metrics: QFontMetricsF,
    ) -> None:
        painter.setPen(QColor(current().text_muted))
        for anchor, text in anchors:
            width = metrics.horizontalAdvance(text)
            x = max(plot.left(), min(plot.right() - width, anchor - width / 2))
            painter.drawText(QPointF(x, self.height() - 6), text)

    def _paint_line(self, painter: QPainter, points: list[QPointF], plot: QRectF) -> None:
        p = current()
        painter.save()
        painter.setClipRect(
            QRectF(0, 0, plot.left() + plot.width() * self._reveal.value + 1, self.height())
        )
        line = _smooth_path(points)
        area = QPainterPath(line)
        area.lineTo(points[-1].x(), plot.bottom())
        area.lineTo(points[0].x(), plot.bottom())
        area.closeSubpath()
        gradient = QLinearGradient(0, plot.top(), 0, plot.bottom())
        top = QColor(p.accent)
        top.setAlphaF(0.22)
        bottom = QColor(p.accent)
        bottom.setAlphaF(0.0)
        gradient.setColorAt(0, top)
        gradient.setColorAt(1, bottom)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        painter.drawPath(area)
        painter.setPen(
            QPen(
                QColor(p.accent),
                2,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(line)
        if self._dots or len(points) == 1:
            for point in points:
                painter.setPen(QPen(QColor(p.surface), 2))
                painter.setBrush(QColor(p.accent))
                painter.drawEllipse(point, 4, 4)
        painter.restore()


def _smooth_path(points: Sequence[QPointF]) -> QPainterPath:
    """A gentle monotone-ish curve through the points (Catmull-Rom, low tension)."""
    path = QPainterPath(points[0])
    if len(points) == 1:
        return path
    tension = 0.18
    for i in range(len(points) - 1):
        p0 = points[i - 1] if i > 0 else points[i]
        p1, p2 = points[i], points[i + 1]
        p3 = points[i + 2] if i + 2 < len(points) else p2
        c1 = QPointF(p1.x() + (p2.x() - p0.x()) * tension, p1.y() + (p2.y() - p0.y()) * tension)
        c2 = QPointF(p2.x() - (p3.x() - p1.x()) * tension, p2.y() - (p3.y() - p1.y()) * tension)
        path.cubicTo(c1, c2, p2)
    return path


def minute_ticks(low: float, high: float, most: int = 6) -> list[float]:
    """Ticks on whole minutes (1, 2, 5, 10 … apart) for an axis in seconds."""
    minutes = max(1.0, (high - low) / 60)
    step = next((m for m in (1, 2, 5, 10, 15, 30, 60) if minutes / m <= most), 60)
    first = math.ceil(low / (60 * step)) * step
    return [m * 60.0 for m in range(int(first), int(high // 60) + 1, step)]


def _nice_ticks(low: float, high: float, count: int) -> list[float]:
    span = high - low
    if span <= 0:
        return [low]
    raw = span / max(1, count)
    magnitude = 10 ** math.floor(math.log10(raw))
    step = next(m * magnitude for m in (1, 2, 2.5, 5, 10) if m * magnitude >= raw)
    start = math.ceil(low / step) * step
    ticks = []
    value = start
    while value <= high + 1e-9:
        ticks.append(round(value, 6))
        value += step
    return ticks
