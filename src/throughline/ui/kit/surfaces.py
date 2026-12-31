"""Surfaces and status: cards, list rows, badges, empty states, skeletons, progress."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from throughline.ui.assets import paint_icon, ui_font
from throughline.ui.components import label
from throughline.ui.motion import Tween, reduced_motion
from throughline.ui.theme import current, manager
from throughline.ui.tokens import MOTION, RADIUS, SPACE, TYPE, ThemeMode, mix

if TYPE_CHECKING:
    from PySide6.QtGui import QKeyEvent, QMouseEvent, QPaintEvent

    from throughline.ui.tokens import Palette


def tone_color(tone: str, p: Palette) -> str:
    return {
        "accent": p.accent,
        "attention": p.attention,
        "success": p.success,
        "danger": p.danger,
    }.get(tone, p.text_secondary)


class Card(QFrame):
    """A rounded surface. ``interactive`` cards lift on hover and act like buttons."""

    clicked = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        interactive: bool = False,
        padding: int = SPACE.xl,
        spacing: int = SPACE.md,
    ) -> None:
        super().__init__(parent)
        self._interactive = interactive
        self._hover = Tween(self, MOTION.fast)
        self._hover.changed.connect(self.update)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(padding, padding, padding, padding)
        self.body.setSpacing(spacing)
        if interactive:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        manager().changed.connect(self.update)

    def enterEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        if self._interactive:
            self._hover.to(1.0)

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        if self._interactive:
            self._hover.to(0.0)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if self._interactive and event.button() == Qt.MouseButton.LeftButton:
            if self.rect().contains(event.position().toPoint()):
                self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt override
        if self._interactive and event.key() in {
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
            Qt.Key.Key_Space,
        }:
            self.clicked.emit()
            return
        super().keyPressEvent(event)

    def focusInEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        super().focusInEvent(event)  # type: ignore[arg-type]
        self.update()

    def focusOutEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        super().focusOutEvent(event)  # type: ignore[arg-type]
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        p = current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        t = self._hover.value
        if t > 0:
            for i in range(1, 7):
                shadow = QColor(p.shadow)
                shadow.setAlphaF(
                    0.018 * t * (7 - i) / 6 * (2.2 if manager().mode is ThemeMode.DARK else 1)
                )
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(shadow)
                painter.drawRoundedRect(
                    rect.adjusted(-i, -i + 3, i, i + 3), RADIUS.xl + i, RADIUS.xl + i
                )
        border = mix(p.border_strong, p.border, t) if self._interactive else p.border
        if self.hasFocus():
            border = p.accent
        painter.setPen(QPen(QColor(border), 1.5 if self.hasFocus() else 1))
        painter.setBrush(QColor(mix(p.elevated, p.surface, t) if self._interactive else p.surface))
        painter.drawRoundedRect(rect, RADIUS.xl, RADIUS.xl)


class StatusBadge(QWidget):
    """A pill with a coloured dot and a short label: "● Local only"."""

    def __init__(
        self,
        text: str = "",
        tone: str = "neutral",
        *,
        dot: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._text = text
        self._tone = tone
        self._dot = dot
        self._font = ui_font(TYPE.caption, QFont.Weight.Medium)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(text)
        manager().changed.connect(self.update)

    def text(self) -> str:
        return self._text

    def set_text(self, text: str, tone: str | None = None) -> None:
        self._text = text
        if tone:
            self._tone = tone
        self.setAccessibleName(text)
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        width = QFontMetricsF(self._font).horizontalAdvance(self._text)
        return QSize(round(width + 2 * SPACE.sm + (12 if self._dot else 0) + 1), 22)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        p = current()
        color = QColor(tone_color(self._tone, p))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QColor(color)
        fill.setAlphaF(0.13 if self._tone != "neutral" else 0.08)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(QRectF(self.rect()), self.height() / 2, self.height() / 2)
        x = SPACE.sm
        if self._dot:
            painter.setBrush(color)
            painter.drawEllipse(QRectF(x, self.height() / 2 - 3, 6, 6))
            x += 12
        painter.setPen(color if self._tone != "neutral" else QColor(p.text_secondary))
        painter.setFont(self._font)
        painter.drawText(
            QRectF(x, 0, self.width() - x, self.height()), Qt.AlignmentFlag.AlignVCenter, self._text
        )


class IconTile(QWidget):
    """An icon in a soft rounded square, used in rows, empty states and stats."""

    def __init__(
        self, icon: str, tone: str = "accent", size: int = 36, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._icon = icon
        self._tone = tone
        self.setFixedSize(size, size)
        manager().changed.connect(self.update)

    def set_icon(self, icon: str, tone: str | None = None) -> None:
        self._icon = icon
        if tone:
            self._tone = tone
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        p = current()
        color = tone_color(self._tone, p)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QColor(color)
        fill.setAlphaF(0.12)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        side = self.width()
        radius = side * 0.3 if side < 56 else side / 2
        painter.drawRoundedRect(QRectF(self.rect()), radius, radius)
        icon = side * 0.46
        paint_icon(
            painter, self._icon, color, QRectF((side - icon) / 2, (side - icon) / 2, icon, icon)
        )


class ListRow(QWidget):
    """Icon, title, optional subtitle and trailing widget; hover highlight; clickable."""

    clicked = Signal()

    def __init__(
        self,
        title: str,
        subtitle: str = "",
        *,
        icon: str | None = None,
        tone: str = "neutral",
        trailing: QWidget | None = None,
        interactive: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._interactive = interactive
        self._hover = Tween(self, MOTION.fast)
        self._hover.changed.connect(self.update)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(SPACE.md, SPACE.sm + 2, SPACE.md, SPACE.sm + 2)
        layout.setSpacing(SPACE.md)
        if icon:
            layout.addWidget(IconTile(icon, tone, 32))
        text = QVBoxLayout()
        text.setSpacing(2)
        self.title = label(title, "strong", wrap=True)
        text.addWidget(self.title)
        self.subtitle = label(subtitle, "caption", wrap=True)
        self.subtitle.setVisible(bool(subtitle))
        text.addWidget(self.subtitle)
        layout.addLayout(text, 1)
        if trailing is not None:
            layout.addWidget(trailing, 0, Qt.AlignmentFlag.AlignVCenter)
        if interactive:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        manager().changed.connect(self.update)

    def enterEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        if self._interactive:
            self._hover.to(1.0)

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        self._hover.to(0.0)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if self._interactive and event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt override
        if self._interactive and event.key() in {
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
            Qt.Key.Key_Space,
        }:
            self.clicked.emit()
            return
        super().keyPressEvent(event)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        if self._hover.value <= 0 and not self.hasFocus():
            return
        p = current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QColor(p.text)
        fill.setAlphaF(0.05 * self._hover.value)
        painter.setBrush(fill)
        painter.setPen(QPen(QColor(p.accent), 1.5) if self.hasFocus() else Qt.PenStyle.NoPen)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), RADIUS.lg, RADIUS.lg)


class SectionHeader(QWidget):
    """A tracked-out uppercase label with an optional trailing widget."""

    def __init__(
        self, text: str, trailing: QWidget | None = None, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE.md)
        self.label = label(text, "micro")
        self.label.setProperty("tone", "muted")
        layout.addWidget(self.label)
        # A hairline runs from the label to the edge, like an annotation's leader line.
        rule = QFrame()
        rule.setProperty("role", "divider")
        rule.setFixedHeight(1)
        layout.addWidget(rule, 1, Qt.AlignmentFlag.AlignVCenter)
        if trailing is not None:
            layout.addWidget(trailing)


def divider(vertical: bool = False) -> QFrame:
    line = QFrame()
    line.setProperty("role", "vdivider" if vertical else "divider")
    if vertical:
        line.setFixedWidth(1)
    else:
        line.setFixedHeight(1)
    return line


class EmptyState(QWidget):
    """A calm, centred empty state: icon, serif headline, one sentence, actions."""

    def __init__(
        self,
        icon: str,
        title: str,
        body: str,
        actions: list[QWidget] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE.xl, SPACE.xxl, SPACE.xl, SPACE.xxl)
        layout.setSpacing(SPACE.md)
        layout.addWidget(IconTile(icon, "accent", 64), 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(SPACE.sm)
        self.title = label(title, "display")
        self.title.setFont(_with_size(self.title, 32))
        self.title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.title)
        self.body = label(body, "secondary", wrap=True)
        self.body.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.body.setMaximumWidth(440)
        # An alignment flag would pin the label to its one-line size hint and clip
        # wrapped text, so centre it with stretches instead.
        body_row = QHBoxLayout()
        body_row.addStretch(1)
        body_row.addWidget(self.body, 100)
        body_row.addStretch(1)
        layout.addLayout(body_row)
        if actions:
            row = QHBoxLayout()
            row.setSpacing(SPACE.sm)
            row.addStretch(1)
            for action in actions:
                row.addWidget(action)
            row.addStretch(1)
            layout.addSpacing(SPACE.sm)
            layout.addLayout(row)


def _with_size(widget: QWidget, px: int) -> QFont:
    font = widget.font()
    font.setPixelSize(px)
    return font


class Skeleton(QWidget):
    """A placeholder block with a slow shimmer while content loads."""

    def __init__(
        self, height: int = 14, *, radius: int = RADIUS.sm, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self._radius = radius
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._phase = 0.0
        self._animation = QVariantAnimation(self)
        self._animation.setStartValue(-0.4)
        self._animation.setEndValue(1.4)
        self._animation.setDuration(1400)
        self._animation.setLoopCount(-1)
        self._animation.valueChanged.connect(self._on_phase)
        manager().changed.connect(self.update)

    def showEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        if not reduced_motion():
            self._animation.start()

    def hideEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        self._animation.stop()

    def _on_phase(self, value: object) -> None:
        self._phase = float(value)  # type: ignore[arg-type]
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        p = current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        base = QColor(p.text)
        base.setAlphaF(0.07)
        rect = QRectF(self.rect())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(base)
        painter.drawRoundedRect(rect, self._radius, self._radius)
        if self._animation.state() == QVariantAnimation.State.Running:
            gradient = QLinearGradient(rect.left(), 0, rect.right(), 0)
            shine = QColor(p.text)
            shine.setAlphaF(0.06)
            clear = QColor(p.text)
            clear.setAlphaF(0.0)
            centre = self._phase
            gradient.setColorAt(max(0.0, min(1.0, centre - 0.2)), clear)
            gradient.setColorAt(max(0.0, min(1.0, centre)), shine)
            gradient.setColorAt(max(0.0, min(1.0, centre + 0.2)), clear)
            painter.setBrush(gradient)
            painter.drawRoundedRect(rect, self._radius, self._radius)


class ProgressBar(QWidget):
    """A thin progress bar. ``set_value(None)`` shows an indeterminate sweep."""

    def __init__(
        self, parent: QWidget | None = None, *, height: int = 6, tone: str = "accent"
    ) -> None:
        super().__init__(parent)
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._tone = tone
        self._value: float | None = 0.0
        self._shown = Tween(self, MOTION.slow)
        self._shown.changed.connect(self.update)
        self._sweep = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._advance)
        self.setAccessibleName("Progress")
        manager().changed.connect(self.update)

    def value(self) -> float | None:
        return self._value

    def set_value(self, value: float | None) -> None:
        self._value = None if value is None else max(0.0, min(1.0, value))
        if value is None:
            if not self._timer.isActive() and not reduced_motion():
                self._timer.start()
        else:
            self._timer.stop()
            self._shown.to(self._value or 0.0)
        self.setAccessibleDescription(
            "Working" if value is None else f"{round(value * 100)} percent"
        )
        self.update()

    def set_tone(self, tone: str) -> None:
        self._tone = tone
        self.update()

    def _advance(self) -> None:
        self._sweep = (self._sweep + 0.012) % 1.4
        self.update()

    def hideEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        self._timer.stop()

    def showEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        if self._value is None and not reduced_motion():
            self._timer.start()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        p = current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect())
        radius = rect.height() / 2
        track = QColor(p.text)
        track.setAlphaF(0.08)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track)
        painter.drawRoundedRect(rect, radius, radius)
        painter.setBrush(QColor(tone_color(self._tone, p)))
        if self._value is None:
            width = rect.width() * 0.32
            x = rect.left() + (self._sweep - 0.4) * rect.width()
            bar = QRectF(x, rect.top(), width, rect.height()).intersected(rect)
            if reduced_motion():
                bar = QRectF(rect.left(), rect.top(), rect.width() * 0.4, rect.height())
            painter.drawRoundedRect(bar, radius, radius)
            return
        filled = QRectF(rect.left(), rect.top(), rect.width() * self._shown.value, rect.height())
        if filled.width() > 0.5:
            painter.drawRoundedRect(filled, radius, radius)


class ScrollPage(QScrollArea):
    """A vertically scrolling page whose content is centred up to ``max_width``."""

    def __init__(
        self, max_width: int = 960, *, margins: tuple[int, int, int, int] | None = None
    ) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer = QWidget()
        outer.setObjectName("scroll-body")
        row = QHBoxLayout(outer)
        left, top, right, bottom = margins or (SPACE.xxl, SPACE.xxl, SPACE.xxl, SPACE.xxl)
        row.setContentsMargins(left, top, right, bottom)
        row.addStretch(0)
        self.content = QWidget()
        self.content.setMaximumWidth(max_width)
        self.content.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(SPACE.xl)
        row.addWidget(self.content, 1)
        row.addStretch(0)
        self.setWidget(outer)
        self.viewport().setAutoFillBackground(False)
        outer.setAutoFillBackground(False)
