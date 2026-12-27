"""The presenter overlay: glanceable, calm, and out of the way.

* A smoked-glass card with a soft shadow, drawn inside a transparent window.
  Opacity applies to the card only, so text stays crisp at any setting.
* The current point in large type that shrinks to fit; the next point as one
  quiet line. Text changes immediately and eases in, so nothing jumps.
* A breathing dot shows Throughline is listening and swells a little with
  your voice. Slide progress sits along the bottom as thin segments.
* Missed points appear as a small amber pill ("2 to revisit"), never a red
  flash, and are listed in an amber panel until they are covered: the five most
  important when presenting, the ten newest in rehearsal,
  so the presenter never has to touch the laptop to see them. The card grows
  to fit the list and shrinks back afterwards. Hovering the pill lists
  the points the card has no room for. Rehearsal mode also shows the
  transcript.
* For a skipped section a cloud summary leads the panel for ~25 s, or until
  the presenter covers the points. A local summary only repeats the points, so
  the list stays instead.
* Drag to move, corner grip (shown on hover) to resize, snaps to screen edges,
  remembers its place. Double-click toggles compact. Click-through mode lets
  clicks fall through to the slides.
"""

from __future__ import annotations

import html
from dataclasses import dataclass, replace
from functools import partial
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QSizeGrip,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from throughline.settings.model import OverlayCorner
from throughline.ui.assets import ui_font
from throughline.ui.components import FitLabel
from throughline.ui.kit.meters import BreathingDot, rms_to_level
from throughline.ui.motion import animate_property
from throughline.ui.overlay_model import (
    GHOST_VISIBLE_S,
    Indicator,
    MissedItem,
    OverlayState,
    order_missed,
    panel_content,
    revisit_limit,
)
from throughline.ui.platform import float_over_full_screen
from throughline.ui.tokens import MOTION, OVERLAY, RADIUS, SPACE, TYPE

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from PySide6.QtGui import QEnterEvent, QKeyEvent, QMouseEvent, QPaintEvent

SNAP_DISTANCE_PX: Final = 24
DEFAULT_SIZE: Final = QSize(640, 240)
RESIZE_SETTLE_MS: Final = 400
SHADOW_PX: Final = 18
"""Transparent margin around the card where its shadow is drawn."""
MIN_CARD_ALPHA: Final = 0.7
"""Even at the lowest opacity setting the card stays dark enough to read text on."""
MAX_SEGMENTS: Final = 24

_DOT_TONES: Final = {
    "listening": OVERLAY.accent,
    "attention": OVERLAY.attention,
    "paused": OVERLAY.text_muted,
    "idle": OVERLAY.text_muted,
}
_INDICATOR_DOT: Final = {
    Indicator.PREPARING: "idle",
    Indicator.LISTENING: "listening",
    Indicator.PAUSED: "paused",
    Indicator.UNSURE: "attention",
    Indicator.OFF_SCRIPT: "paused",
    Indicator.ERROR: "attention",
}


@dataclass(frozen=True, slots=True)
class OverlayOptions:
    opacity: float = 0.92
    compact: bool = False
    click_through: bool = False
    text_scale: float = 1.0
    rehearsal: bool = True
    reduced_motion: bool = False
    privacy_label: str = "Local only"


def card_alpha(opacity: float) -> float:
    """Map the opacity setting (0.3..1) to the card's alpha, keeping text readable."""
    opacity = max(0.0, min(1.0, opacity))
    return MIN_CARD_ALPHA + (1 - MIN_CARD_ALPHA) * opacity


def _alpha(color: str, alpha: float) -> QColor:
    tinted = QColor(color)
    tinted.setAlphaF(alpha)
    return tinted


def _tinted(widget: QWidget, color: str, extra: str = "") -> None:
    """Set a widget's text colour.

    The app stylesheet colours every label, which beats a palette, so this uses a
    widget stylesheet. It must never set a font: setFont keeps control of sizes.
    """
    widget.setStyleSheet(f"color: {color}; background: transparent; {extra}")


class _Text(QLabel):
    """Plain, word-wrapped overlay text in a given colour and size."""

    def __init__(self, color: str, px: int, weight: QFont.Weight = QFont.Weight.Normal) -> None:
        super().__init__()
        self.setTextFormat(Qt.TextFormat.PlainText)  # script text is never markup
        self.setFont(ui_font(px, weight))
        _tinted(self, color)


class ElidedText(QLabel):
    """One line that ends in "…" when it doesn't fit, so its height never changes."""

    def __init__(self, color: str, px: int) -> None:
        super().__init__()
        self._full = ""
        self.setFont(ui_font(px))
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        _tinted(self, color)

    def full_text(self) -> str:
        return self._full

    def setText(self, text: str) -> None:  # noqa: N802 - Qt override
        self._full = text
        self.setToolTip(text)
        self._elide()

    def text(self) -> str:
        return self._full

    def resizeEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)  # type: ignore[arg-type]
        self._elide()

    def _elide(self) -> None:
        metrics = QFontMetricsF(self.font())
        super().setText(
            metrics.elidedText(self._full, Qt.TextElideMode.ElideRight, max(1, self.width()))
        )


class MissedPill(QWidget):
    """Amber "N to revisit" pill. Hovering it lists the points the card doesn't."""

    def __init__(self, px: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._text = ""
        self._items: tuple[MissedItem, ...] = ()
        self._listed = 0
        self._font = ui_font(px, QFont.Weight.DemiBold)
        self._popup: MissedPopup | None = None
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def text(self) -> str:
        return self._text

    def items(self) -> tuple[MissedItem, ...]:
        return self._items

    def set_items(self, items: tuple[MissedItem, ...]) -> None:
        self._items = items
        count = len(items)
        self._text = f"{count} to revisit" if count else ""
        self.setAccessibleName(f"{count} points to revisit")
        self.setAccessibleDescription("; ".join(m.text for m in items))
        self.updateGeometry()
        self.update()
        if self._popup is not None and self._popup.isVisible():
            self.show_popup()

    def set_px(self, px: int) -> None:
        self._font = ui_font(px, QFont.Weight.DemiBold)
        self.updateGeometry()

    def popup(self) -> MissedPopup | None:
        return self._popup

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        metrics = QFontMetricsF(self._font)
        return QSize(round(metrics.horizontalAdvance(self._text) + 22), round(metrics.height() + 8))

    def set_listed(self, count: int) -> None:
        """How many points, from the first, the card lists itself, in full."""
        self._listed = count
        if self._popup is not None and self._popup.isVisible():
            self.show_popup()

    def unlisted(self) -> tuple[MissedItem, ...]:
        """The points hovering should reveal, in the same order as on the card."""
        return self._items[self._listed :]

    def enterEvent(self, event: QEnterEvent) -> None:  # noqa: N802 - Qt override
        self.show_popup()

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        if self._popup is not None:
            self._popup.hide()

    def show_popup(self) -> None:
        items = self.unlisted()
        if not items:
            if self._popup is not None:
                self._popup.hide()
            return
        if self._popup is None:
            self._popup = MissedPopup(self._font.pixelSize())
        popup = self._popup
        area = (self.screen() or QGuiApplication.primaryScreen()).availableGeometry()
        popup.set_items(items, "Also to revisit" if self._listed else "To revisit", area.height())
        anchor = self.mapToGlobal(QPoint(self.width(), self.height() + 6))
        lowest = area.bottom() + 1 - popup.height()
        y = max(area.top(), min(anchor.y() - SHADOW_PX // 2, lowest))
        popup.move(anchor.x() - popup.width() + SHADOW_PX, y)
        if not popup.isVisible():
            popup.show()
            float_over_full_screen(popup)  # or it would open underneath the overlay

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        if not self._text:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(_alpha(OVERLAY.attention, 0.35), 1))
        painter.setBrush(_alpha(OVERLAY.attention, 0.14))
        painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        painter.setFont(self._font)
        painter.setPen(QColor(OVERLAY.attention))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._text)


class MissedPopup(QWidget):
    """The list that opens from the missed pill: slide number and point text."""

    WIDTH: Final = 340

    def __init__(self, px: int) -> None:
        super().__init__(
            None,
            Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._px = px
        self._content: tuple[tuple[MissedItem, ...], str, int] | None = None
        self._layout = QVBoxLayout(self)
        m = SHADOW_PX // 2
        self._layout.setContentsMargins(m + SPACE.lg, m + SPACE.md, m + SPACE.lg, m + SPACE.md)
        self._layout.setSpacing(SPACE.sm)
        self.setFixedWidth(self.WIDTH)

    def set_items(self, items: Sequence[MissedItem], title: str, max_height: int) -> None:
        """List ``items`` in order, as many as fit in ``max_height``."""
        content = (tuple(items), title, max_height)
        if content == self._content:
            return
        self._content = content
        shown = len(items)
        self._fill(items, shown, title)
        while self.height() > max_height and shown > 1:
            shown -= 1
            self._fill(items, shown, title)

    def _fill(self, items: Sequence[MissedItem], shown: int, title: str) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            widget = item.widget() if item is not None else None
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        heading = _Text(OVERLAY.attention, self._px, QFont.Weight.DemiBold)
        heading.setText(title)
        self._layout.addWidget(heading)
        for missed in items[:shown]:
            row = _Text(OVERLAY.text, self._px + 1)
            row.setWordWrap(True)
            row.setText(f"Slide {missed.slide_number}  ·  {missed.text}")
            self._layout.addWidget(row)
        hidden = len(items) - shown
        if hidden > 0:
            more = _Text(OVERLAY.text_muted, self._px)
            more.setText(f"and {hidden} more in your report")
            self._layout.addWidget(more)
        self._fit_height()

    def _fit_height(self) -> None:
        """Tall enough for every wrapped row.

        A layout ignores rows that aren't shown yet, and the window's size hint
        doesn't know how far text wraps, so either would squash the rows.
        """
        for i in range(self._layout.count()):
            item = self._layout.itemAt(i)
            row = item.widget() if item is not None else None
            if row is not None:
                row.show()
        self._layout.invalidate()
        self.setFixedHeight(self._layout.totalHeightForWidth(self.WIDTH))

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        card = QRectF(self.rect()).adjusted(
            SHADOW_PX / 2, SHADOW_PX / 2, -SHADOW_PX / 2, -SHADOW_PX / 2
        )
        _paint_card(painter, card, 0.98, RADIUS.lg, SHADOW_PX / 2)


def _paint_card(
    painter: QPainter, card: QRectF, opacity: float, radius: float, shadow: float
) -> None:
    """A soft layered shadow, then the smoked-glass card with a faint top highlight."""
    painter.setPen(Qt.PenStyle.NoPen)
    steps = 6
    for i in range(steps, 0, -1):
        spread = shadow * i / steps
        color = QColor(0, 0, 0)
        color.setAlphaF(0.045 * (steps - i + 1) / steps * min(1.0, opacity + 0.2))
        painter.setBrush(color)
        painter.drawRoundedRect(
            card.adjusted(-spread * 0.6, -spread * 0.3, spread * 0.6, spread),
            radius + spread * 0.6,
            radius + spread * 0.6,
        )
    fill = QColor(OVERLAY.card)
    fill.setAlphaF(card_alpha(opacity))
    painter.setBrush(fill)
    painter.setPen(QPen(QColor(255, 255, 255, 26), 1))
    painter.drawRoundedRect(card, radius, radius)


class GhostCard(QWidget):
    """The recovery summary: a soft amber panel with a bar down its left edge.

    It wraps its lines when the overlay has room. When it doesn't, the overlay
    asks for at most ``max_lines`` lines, each cut to one row with an ellipsis,
    and the source line says how many more there are.
    """

    def __init__(self, px: int) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE.md + 3, SPACE.sm, SPACE.md, SPACE.sm)
        layout.setSpacing(2)
        self.body = QLabel()
        self.body.setTextFormat(Qt.TextFormat.RichText)  # lines are escaped here
        self.body.setWordWrap(True)
        _tinted(self.body, OVERLAY.text)
        layout.addWidget(self.body)
        self.source = _Text(OVERLAY.text_muted, px)
        layout.addWidget(self.source)
        self._lines: tuple[str, ...] = ()
        self._source = ""
        self._max_lines: int | None = None
        self.set_px(px)

    def set_px(self, px: int) -> None:
        self.body.setFont(ui_font(px))
        self.source.setFont(ui_font(max(9, px - 3)))

    def set_content(self, lines: Sequence[str], source: str) -> None:
        self._lines = tuple(lines)
        self._source = source
        self._refresh()

    def set_max_lines(self, max_lines: int | None) -> None:
        """None wraps every line; a number shows that many, one row each."""
        self._max_lines = max_lines
        self._refresh()

    @property
    def max_lines(self) -> int | None:
        return self._max_lines

    @property
    def line_count(self) -> int:
        return len(self._lines)

    def height_for(self, width: int) -> int:
        layout = self.layout()
        self._refresh(width)
        if layout is None:
            return 0
        height = layout.totalHeightForWidth(width)
        # Without wrapping nothing depends on the width: the plain hint is exact.
        return height if height >= 0 else layout.totalSizeHint().height()

    def _refresh(self, width: int | None = None) -> None:
        compact = self._max_lines is not None
        shown = self._lines[: self._max_lines] if compact else self._lines
        self.body.setWordWrap(not compact)
        if compact:
            layout = self.layout()
            margins = layout.contentsMargins() if layout is not None else None
            inner = (width or self.width()) - (margins.left() + margins.right() if margins else 0)
            metrics = self.body.fontMetrics()
            rows = [
                metrics.elidedText(f"↩ {line}", Qt.TextElideMode.ElideRight, max(40, inner))
                for line in shown
            ]
        else:
            rows = [f"↩ {line}" for line in shown]
        if compact:
            self.body.setText("<br>".join(html.escape(row) for row in rows))
        else:
            # Wrapped text lines up after the arrow, with a gap between points, so
            # each point reads as one item at a glance.
            indent = self.body.fontMetrics().horizontalAdvance("↩ ")
            style = f"margin: 0 0 {SPACE.xs}px {indent}px; text-indent: -{indent}px"
            self.body.setText("".join(f'<p style="{style}">{html.escape(row)}</p>' for row in rows))
        hidden = len(self._lines) - len(shown)
        self.source.setText(f"{self._source}  ·  {hidden} more" if hidden else self._source)

    def text(self) -> str:
        return f"{self.body.text()} {self.source.text()}"

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_alpha(OVERLAY.attention, 0.12))
        rect = QRectF(self.rect())
        painter.drawRoundedRect(rect, RADIUS.sm, RADIUS.sm)
        painter.setBrush(QColor(OVERLAY.attention))
        painter.drawRoundedRect(QRectF(0, 0, 3, rect.height()), 1.5, 1.5)


class ProgressStrip(QWidget):
    """Thin segments, one per slide: past slides filled, the current one bright.

    Decks with many slides get one continuous line of script progress instead.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._slide = 0
        self._count = 0
        self._progress = 0.0
        self.setFixedHeight(4)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("Progress")

    def set_progress(self, slide_number: int, slide_count: int, script_progress: float) -> None:
        self._slide, self._count, self._progress = slide_number, slide_count, script_progress
        self.setAccessibleDescription(
            f"Slide {slide_number} of {slide_count}, {script_progress:.0%} of the script"
        )
        self.update()

    def segments(self) -> int:
        return self._count if 0 < self._count <= MAX_SEGMENTS else 0

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        if self._count <= 0:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        h = 3.0
        y = (self.height() - h) / 2
        count = self.segments()
        if not count:
            painter.setBrush(QColor(OVERLAY.track))
            painter.drawRoundedRect(QRectF(0, y, self.width(), h), h / 2, h / 2)
            painter.setBrush(QColor(OVERLAY.accent))
            painter.drawRoundedRect(QRectF(0, y, self.width() * self._progress, h), h / 2, h / 2)
            return
        gap = 4.0
        width = (self.width() - gap * (count - 1)) / count
        for i in range(count):
            number = i + 1
            if number < self._slide:
                color = _alpha(OVERLAY.accent, 0.55)
            elif number == self._slide:
                color = QColor(OVERLAY.accent)
            else:
                color = QColor(OVERLAY.track)
            painter.setBrush(color)
            painter.drawRoundedRect(QRectF(i * (width + gap), y, width, h), h / 2, h / 2)


class OverlayWindow(QWidget):
    """Frameless, always-on-top, translucent overlay window."""

    geometry_committed = Signal(QRect, str)
    """Emitted after the user finishes moving or resizing: (home geometry, screen name)."""
    navigate = Signal(int)
    """+1 / -1 from the overlay's own keyboard shortcuts (when it has focus)."""

    def __init__(self, options: OverlayOptions, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._options = options
        self._state = OverlayState()
        self._drag_offset: QPoint | None = None
        self.setWindowTitle("Throughline overlay")
        self.setAccessibleName("Presentation overlay")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        # macOS hides tool windows when their app isn't in front, which is the whole
        # time the presenter's slides are.
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self._apply_flags()
        self.setMinimumSize(300 + 2 * SHADOW_PX, 104 + 2 * SHADOW_PX)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._ghost_timer = QTimer(self)
        self._ghost_timer.setSingleShot(True)
        self._ghost_timer.timeout.connect(self._render)
        self._panel = ""
        """What the amber panel shows: "summary", "revisit" or "" (hidden)."""
        self._growth = 0
        """Height added to the presenter's own size to make room for the panel."""
        self._grows_up = False
        self._build()
        self._resize_commit = QTimer(self)
        self._resize_commit.setSingleShot(True)
        self._resize_commit.setInterval(RESIZE_SETTLE_MS)
        self._resize_commit.timeout.connect(self._commit_geometry)

    # ------------------------------------------------------------------ layout

    def _px(self, size: int) -> int:
        return round(size * self._options.text_scale)

    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(
            SHADOW_PX + SPACE.xl, SHADOW_PX + SPACE.lg, SHADOW_PX + SPACE.xl, SHADOW_PX + SPACE.md
        )
        root.setSpacing(SPACE.sm)

        root.addLayout(self._build_meta())
        self._sync_meta_height()

        self._current = FitLabel(self._px(TYPE.overlay_current), self._px(TYPE.overlay_current_min))
        self._current.setTextFormat(Qt.TextFormat.PlainText)
        self._current.setFont(ui_font(self._px(TYPE.overlay_current), QFont.Weight.DemiBold))
        self._current.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        _tinted(self._current, OVERLAY.text)
        self._current.setText("Start speaking. Throughline will follow along.")
        self._current.setAccessibleName("Current point")
        self._current_fx = QGraphicsOpacityEffect(self._current)
        self._current_fx.setOpacity(1.0)
        self._current_fx.setEnabled(False)
        self._current.setGraphicsEffect(self._current_fx)
        root.addWidget(self._current, 1)

        self._next = ElidedText(OVERLAY.text_secondary, self._px(TYPE.overlay_next))
        self._next.setAccessibleName("Next point")
        root.addWidget(self._next)

        root.addWidget(self._build_ghost())

        self._details = ElidedText(OVERLAY.text_muted, self._px(TYPE.overlay_meta))
        self._details.setVisible(False)
        root.addWidget(self._details)

        bottom = QHBoxLayout()
        bottom.setSpacing(SPACE.md)
        self._progress = ProgressStrip()
        bottom.addWidget(self._progress, 1)
        self._grip = QSizeGrip(self)
        self._grip.setFixedSize(12, 12)
        self._grip.setVisible(False)
        bottom.addWidget(self._grip)
        root.addSpacing(SPACE.xs)
        root.addLayout(bottom)
        self._sync_minimum_height()
        self._render()

    def _build_meta(self) -> QHBoxLayout:
        meta = QHBoxLayout()
        meta.setSpacing(SPACE.sm)
        self._dot = BreathingDot("idle", size=16, tones=_DOT_TONES)
        self._status = _Text(
            OVERLAY.text_secondary, self._px(TYPE.overlay_meta), QFont.Weight.Medium
        )
        self._slide = _Text(OVERLAY.text_muted, self._px(TYPE.overlay_meta))
        self._missed_pill = MissedPill(self._px(TYPE.overlay_meta))
        self._missed_pill.setVisible(False)
        self._privacy = _Text(OVERLAY.text_muted, self._px(TYPE.overlay_meta))
        self._privacy.setText(self._options.privacy_label)
        meta.addWidget(self._dot)
        meta.addWidget(self._status)
        meta.addWidget(self._slide)
        meta.addStretch(1)
        meta.addWidget(self._missed_pill)
        meta.addWidget(self._privacy)
        # A fixed-height row (see _sync_meta_height): the pill coming and going must
        # never nudge the text below.
        return meta

    def _sync_meta_height(self) -> None:
        height = max(self._missed_pill.sizeHint().height(), self._dot.sizeHint().height())
        for widget in (self._dot, self._status, self._slide, self._missed_pill, self._privacy):
            widget.setFixedHeight(height)

    def _sync_minimum_height(self) -> None:
        """Never smaller than the status row, a one-line summary and the progress."""
        root = self.layout()
        if root is None:
            return
        margins = root.contentsMargins()
        self._ghost.set_content(("Sample",), "Local summary")
        self._ghost.set_max_lines(1)
        ghost = self._ghost.height_for(300)
        self._ghost.set_content((), "")
        self._ghost.set_max_lines(None)
        rows = self._dot.height() if self._dot.height() > 0 else self._dot.sizeHint().height()
        height = (
            margins.top()
            + margins.bottom()
            + rows
            + ghost
            + self._progress.height()
            + 2 * root.spacing()
            + SPACE.xs
        )
        self.setMinimumSize(300 + 2 * SHADOW_PX, max(104 + 2 * SHADOW_PX, height))

    def _build_ghost(self) -> GhostCard:
        self._ghost = GhostCard(self._px(TYPE.overlay_next))
        self._ghost.setVisible(False)
        self._ghost_effect = QGraphicsOpacityEffect(self._ghost)
        self._ghost.setGraphicsEffect(self._ghost_effect)
        return self._ghost

    def _apply_flags(self) -> None:
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        if self._options.click_through:
            flags |= Qt.WindowType.WindowTransparentForInput
        self.setWindowFlags(flags)

    def _apply_text_scale(self) -> None:
        meta = self._px(TYPE.overlay_meta)
        self._status.setFont(ui_font(meta, QFont.Weight.Medium))
        self._sync_meta_height()
        for widget in (self._slide, self._privacy, self._details):
            widget.setFont(ui_font(meta))
        self._missed_pill.set_px(meta)
        self._next.setFont(ui_font(self._px(TYPE.overlay_next)))
        self._ghost.set_px(self._px(TYPE.overlay_next))
        self._current.setFont(ui_font(self._px(TYPE.overlay_current), QFont.Weight.DemiBold))
        self._current.set_limits(self._px(TYPE.overlay_current), self._px(TYPE.overlay_current_min))
        self._sync_minimum_height()

    # ------------------------------------------------------------------ public API

    @property
    def state(self) -> OverlayState:
        return self._state

    @property
    def options(self) -> OverlayOptions:
        return self._options

    def card_opacity(self) -> float:
        return card_alpha(self._options.opacity)

    def card_rect(self) -> QRectF:
        return QRectF(self.rect()).adjusted(SHADOW_PX, SHADOW_PX, -SHADOW_PX, -SHADOW_PX)

    def set_state(self, state: OverlayState, now: float) -> None:
        previous = self._state
        self._state = state
        if state.ghost_visible(now) and state.ghost_until != previous.ghost_until:
            seconds = min(state.ghost_until - now, GHOST_VISIBLE_S)
            self._ghost_timer.start(max(1, int(seconds * 1000)))
        elif not state.ghost_lines:
            self._ghost_timer.stop()
        self._render()
        if state.current and state.current != previous.current:
            self._ease_in_current()

    def set_level(self, rms: float) -> None:
        """Microphone level, so the listening dot breathes with the speaker's voice."""
        self._dot.set_level(rms_to_level(rms))

    def set_options(self, options: OverlayOptions) -> None:
        flags_changed = options.click_through != self._options.click_through
        rescale = options.text_scale != self._options.text_scale
        self._options = options
        if flags_changed:
            visible = self.isVisible()
            self._apply_flags()
            if visible:
                self.show()
        if rescale:
            self._apply_text_scale()
        self._privacy.setText(options.privacy_label)
        self._render()
        self.update()

    def place(
        self,
        geometry: QRect | None,
        screen_name: str | None,
        corner: OverlayCorner = OverlayCorner.TOP_RIGHT,
        size: QSize | None = None,
    ) -> None:
        """Restore a saved geometry, or tuck the card into a corner of a screen.

        A corner keeps the overlay off the middle of the slides and the app's own
        window; the card sits a small margin in from the screen edges. ``size``
        is used when there is no saved geometry (or it is off every screen).
        """
        screen = next(
            (s for s in QGuiApplication.screens() if s.name() == screen_name),
            QGuiApplication.primaryScreen(),
        )
        area = screen.availableGeometry()
        self._growth = 0  # what follows is the presenter's size; the panel adds to it
        if geometry is not None and area.intersects(geometry):
            self.setGeometry(geometry)
            self._render()
            return
        size = geometry.size() if geometry is not None else size or DEFAULT_SIZE
        width, height = min(size.width(), area.width()), min(size.height(), area.height())
        # The window (shadow margin included) stays on screen: macOS pushes windows
        # back below the menu bar anyway.
        inset = max(0, SPACE.lg - SHADOW_PX)
        name = corner.value
        if name.endswith("left"):
            x = area.left() + inset
        elif name.endswith("right"):
            x = area.left() + area.width() - width - inset
        else:
            x = area.center().x() - width // 2
        y = area.top() + inset if name.startswith("top") else area.bottom() + 1 - height - inset
        self.setGeometry(x, y, width, height)
        self._render()

    # ------------------------------------------------------------------ rendering

    def _render(self) -> None:
        state, options = self._state, self._options
        self._dot.set_state(_INDICATOR_DOT[state.indicator])
        self._status.setText(state.indicator.label)
        self._slide.setText(f"·  {state.slide_label}" if state.slide_label else "")
        if state.current:
            self._current.setText(state.current)
        paused = state.indicator is Indicator.PAUSED
        _tinted(self._current, OVERLAY.text_secondary if paused else OVERLAY.text)
        self._next.setText(f"Next  ·  {state.upcoming}" if state.upcoming else "")
        self._missed_pill.set_items(order_missed(state.missed, rehearsal=options.rehearsal))
        self._missed_pill.setVisible(state.missed_count > 0)
        self._progress.set_progress(state.slide_number, state.slide_count, state.script_progress)

        detail = ""
        if state.message and state.indicator in {Indicator.ERROR, Indicator.PREPARING}:
            detail = state.message
        elif not options.compact and options.rehearsal and state.transcript:
            detail = f"Heard: “…{state.transcript.strip()}”"
        self._details.setText(detail)
        self._sync_panel()
        self._sync_growth()
        self._fit_rows()

    def home_geometry(self) -> QRect:
        """The presenter's own size and place, without the room added for the panel."""
        home = self.geometry()
        height = max(self.minimumHeight(), home.height() - self._growth)
        if self._grows_up:
            home.setTop(home.bottom() + 1 - height)
        else:
            home.setHeight(height)
        return home

    def _sync_growth(self) -> None:
        """Grow the card by the panel's height, away from the nearest screen edge.

        The points to revisit must be readable without hovering or resizing, and
        the rest of the card stays as it was. It never grows off the screen.
        """
        if self._drag_offset is not None:
            return  # don't change size under the presenter's hand
        home = self.home_geometry()
        area = (self.screen() or QGuiApplication.primaryScreen()).availableGeometry()
        if not self._growth:
            self._grows_up = home.center().y() > area.center().y()
        growth = 0
        if self._panel:
            layout = self.layout()
            spacing = layout.spacing() if layout is not None else 0
            self._ghost.set_max_lines(None)
            wanted = self._ghost.height_for(self._row_width()) + spacing
            room = home.top() - area.top() if self._grows_up else area.bottom() - home.bottom()
            growth = max(0, min(wanted, room))
        self._growth = growth
        up, down = (growth, 0) if self._grows_up else (0, growth)
        target = home.adjusted(0, -up, 0, down)
        if target != self.geometry():
            self.setGeometry(target)

    def _row_width(self) -> int:
        return max(1, round(self.card_rect().width()) - 2 * SPACE.xl)

    def _sync_panel(self) -> None:
        """Fill the amber panel with the points to revisit, or a fresh cloud summary."""
        state = self._state
        panel, lines, source = panel_content(
            state,
            summary_active=self._ghost_timer.isActive(),
            rehearsal=self._options.rehearsal,
        )
        appearing = bool(panel) and not self._panel
        self._panel = panel
        if not panel:
            self._ghost.setVisible(False)
            return
        self._ghost.set_content(lines, source)
        self._ghost.setVisible(True)
        if appearing:
            self._fade_in_panel()

    def _fade_in_panel(self) -> None:
        if self._options.reduced_motion or not self.isVisible():
            self._ghost_effect.setOpacity(1.0)
            return
        animate_property(self._ghost_effect, b"opacity", 1.0, MOTION.slow, start=0.0)

    def _ease_in_current(self) -> None:
        """Set new text at once, then let it rise from soft to full strength."""
        if self._options.reduced_motion or not self.isVisible():
            return
        self._current_fx.setEnabled(True)
        animation = animate_property(self._current_fx, b"opacity", 1.0, MOTION.normal, start=0.35)
        if animation is not None:
            animation.finished.connect(lambda: self._current_fx.setEnabled(False))
        else:
            self._current_fx.setEnabled(False)

    def _fit_rows(self) -> None:
        """Show every row that fits the card, dropping the least useful first.

        The card grows for the panel, but only as far as the screen allows, so
        rows must give way rather than draw over each other: first the "Heard" line, then the next
        point, then the panel narrows to one row per line and drops lines from the
        end until one is left. The current point shrinks its font down to its minimum; in
        the smallest overlay a fresh summary takes its place until it fades,
        while the list of points to revisit gives way to it (the pill still
        counts them).
        """
        self._fit_status_row()
        self._current.setVisible(True)
        self._next.setVisible(not self._options.compact and bool(self._next.full_text()))
        self._details.setVisible(bool(self._details.full_text()))
        width = self._row_width()
        ghost = bool(self._panel)
        self._ghost.setVisible(ghost)  # it may have given way at a smaller size
        if ghost:
            self._ghost.set_max_lines(None)
            self._ghost.setFixedHeight(self._ghost.height_for(width))
        steps: list[Callable[[], None]] = [
            lambda: self._details.setVisible(False),
            lambda: self._next.setVisible(False),
        ]
        if ghost:
            steps += [
                *(
                    partial(self._narrow_ghost, width, lines)
                    for lines in range(self._ghost.line_count, 0, -1)
                ),
                lambda: (
                    self._current.setVisible(False)
                    if self._panel == "summary"
                    else self._ghost.setVisible(False)
                ),
            ]
        for step in steps:
            if self._rows_fit():
                break
            step()
        listed = (
            self._panel == "revisit"
            and not self._ghost.isHidden()
            and self._ghost.max_lines is None
        )
        self._missed_pill.set_listed(
            revisit_limit(rehearsal=self._options.rehearsal) if listed else 0
        )

    def _fit_status_row(self) -> None:
        """Drop "Local only", then the slide number, before anything gets clipped.

        A cloud label is never dropped: sending speech off the machine must
        stay visible.
        """
        cloud = "Cloud" in self._options.privacy_label
        self._privacy.setVisible(not self._options.compact or cloud)
        self._slide.setVisible(True)
        available = round(self.card_rect().width()) - 2 * SPACE.xl

        def needed() -> int:
            shown = [
                w
                for w in (self._dot, self._status, self._slide, self._missed_pill, self._privacy)
                if not w.isHidden()
            ]
            # The dot has a fixed size and no size hint: count its real width.
            widths = (max(w.sizeHint().width(), w.minimumWidth()) for w in shown)
            return sum(widths) + SPACE.sm * (len(shown) - 1)

        if needed() > available and not cloud:
            self._privacy.setVisible(False)
        if needed() > available:
            self._slide.setVisible(False)

    def _narrow_ghost(self, width: int, lines: int) -> None:
        self._ghost.set_max_lines(max(1, lines))
        self._ghost.setFixedHeight(self._ghost.height_for(width))

    def _rows_fit(self) -> bool:
        layout = self.layout()
        if layout is None:
            return True
        layout.invalidate()
        return layout.minimumSize().height() <= self.height()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        _paint_card(painter, self.card_rect(), self._options.opacity, RADIUS.xxl, SHADOW_PX)

    # ------------------------------------------------------------------ interaction

    def enterEvent(self, event: QEnterEvent) -> None:  # noqa: N802 - Qt override
        self._grip.setVisible(True)

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        if not self._grip.underMouse():
            self._grip.setVisible(False)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if self._drag_offset is not None:
            self._drag_offset = None
            self._snap_to_edges()
            area = (self.screen() or QGuiApplication.primaryScreen()).availableGeometry()
            self._grows_up = self.geometry().center().y() > area.center().y()
            self._sync_growth()
            self._fit_rows()
            self._commit_geometry()
            event.accept()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        self.set_options(replace(self._options, compact=not self._options.compact))
        event.accept()

    def resizeEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)  # type: ignore[arg-type]
        self._fit_rows()
        if self.isVisible() and self._grip.underMouse():
            self._resize_commit.start()  # save once the resize settles, not per pixel

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt override
        key = event.key()
        if key in {Qt.Key.Key_Right, Qt.Key.Key_Down, Qt.Key.Key_PageDown}:
            self.navigate.emit(+1)
        elif key in {Qt.Key.Key_Left, Qt.Key.Key_Up, Qt.Key.Key_PageUp}:
            self.navigate.emit(-1)
        elif key == Qt.Key.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(event)

    def showEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)  # type: ignore[arg-type]
        float_over_full_screen(self)

    def hideEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        popup = self._missed_pill.popup()
        if popup is not None:
            popup.hide()
        super().hideEvent(event)  # type: ignore[arg-type]

    def _snap_to_edges(self) -> None:
        """Snap the card (not the shadow margin) to nearby screen edges."""
        screen = self.screen() or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        frame = self.frameGeometry()
        card = frame.adjusted(SHADOW_PX, SHADOW_PX, -SHADOW_PX, -SHADOW_PX)
        x, y = frame.x(), frame.y()
        if abs(card.left() - area.left()) <= SNAP_DISTANCE_PX:
            x = area.left() - SHADOW_PX
        elif abs(card.right() - area.right()) <= SNAP_DISTANCE_PX:
            x = area.right() - frame.width() + 1 + SHADOW_PX
        if abs(card.top() - area.top()) <= SNAP_DISTANCE_PX:
            y = area.top() - SHADOW_PX
        elif abs(card.bottom() - area.bottom()) <= SNAP_DISTANCE_PX:
            y = area.bottom() - frame.height() + 1 + SHADOW_PX
        self.move(x, y)

    def _commit_geometry(self) -> None:
        screen = self.screen() or QGuiApplication.primaryScreen()
        self.geometry_committed.emit(self.home_geometry(), screen.name())
