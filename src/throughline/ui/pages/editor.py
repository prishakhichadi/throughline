"""Script editor: a slide rail on the left, each slide's script on the right.

Points are shown as the presenter will say them. A star marks a point as
must-say; must-say points get a soft amber highlight so they stand out when
you skim the script before a talk.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from throughline.domain.model import Importance
from throughline.ui.assets import paint_icon, ui_font
from throughline.ui.components import label
from throughline.ui.kit.buttons import Button
from throughline.ui.kit.controls import SegmentedControl
from throughline.ui.kit.feedback import Dialog
from throughline.ui.kit.inputs import TextArea
from throughline.ui.kit.surfaces import EmptyState, StatusBadge, divider
from throughline.ui.motion import Tween, animate_property, reduced_motion
from throughline.ui.shell import PageHeader
from throughline.ui.theme import current, manager
from throughline.ui.thumbs import SlideThumb, deck_tint
from throughline.ui.tokens import MOTION, RADIUS, SPACE, TYPE

if TYPE_CHECKING:
    from PySide6.QtGui import QKeyEvent, QMouseEvent, QPaintEvent

    from throughline.domain.model import Deck, Point

LONG_SCRIPT_POINTS: Final = 400
RAIL_WIDTH: Final = 212
SCRIPT_HINT: Final = (
    "Separate slides with a blank line, or start a block with “Slide 3:” to place it. "
    "Leave it empty to go back to your speaker notes."
)


def importance_label(tier: Importance) -> str:
    return {Importance.KEY: "Key", Importance.NORMAL: "Normal", Importance.LOW: "Minor"}[tier]


class StarToggle(QWidget):
    """A star that marks a point as must-say."""

    toggled = Signal(bool)

    def __init__(self, checked: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._checked = checked
        self._hover = Tween(self, MOTION.fast)
        self._hover.changed.connect(self.update)
        self.setFixedSize(28, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._sync_text()
        manager().changed.connect(self.update)

    def is_checked(self) -> bool:
        return self._checked

    def set_checked(self, checked: bool) -> None:
        if checked != self._checked:
            self._checked = checked
            self._sync_text()
            self.update()
            self.toggled.emit(checked)

    def _sync_text(self) -> None:
        self.setAccessibleName("Must say" if self._checked else "Mark as must say")
        self.setToolTip(
            "Must say: always flagged if you skip it"
            if self._checked
            else "Mark as must say so it's always flagged if you skip it"
        )

    def enterEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        self._hover.to(1.0)

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        self._hover.to(0.0)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            self.set_checked(not self._checked)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt override
        if event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space}:
            self.set_checked(not self._checked)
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
        rect = QRectF(self.rect())
        if self._hover.value > 0 or self.hasFocus():
            fill = QColor(p.text)
            fill.setAlphaF(0.06 * max(self._hover.value, 1.0 if self.hasFocus() else 0.0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(rect, RADIUS.sm, RADIUS.sm)
        if self.hasFocus():
            painter.setPen(QColor(p.accent))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), RADIUS.sm, RADIUS.sm)
        icon = "star-filled" if self._checked else "star"
        color = p.attention if self._checked else p.text_muted
        paint_icon(painter, icon, color, rect.adjusted(6, 6, -6, -6))


class PointRow(QFrame):
    """One point of the script with its must-say star and importance badge."""

    must_say_changed = Signal(str, bool)

    def __init__(self, point: Point, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.point_id = point.id
        self._base_tier = point.tier
        layout = QHBoxLayout(self)
        layout.setContentsMargins(SPACE.xs, SPACE.sm, SPACE.md, SPACE.sm)
        layout.setSpacing(SPACE.sm)
        self.star = StarToggle(point.must_say)
        self.star.toggled.connect(self._on_toggled)
        layout.addWidget(self.star, 0, Qt.AlignmentFlag.AlignTop)
        self.text = QLabel(point.text)
        self.text.setWordWrap(True)
        self.text.setFont(ui_font(TYPE.body_large))
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.text.setContentsMargins(0, 4, 0, 0)
        layout.addWidget(self.text, 1)
        self.badge = StatusBadge("", "neutral", dot=False)
        layout.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignTop)
        self._apply(point.must_say, point.tier)
        manager().changed.connect(self.update)

    def must_say(self) -> bool:
        return self.star.is_checked()

    def badge_text(self) -> str:
        return self.badge.text()

    def _on_toggled(self, checked: bool) -> None:
        self._apply(checked, self._base_tier)
        self.must_say_changed.emit(self.point_id, checked)

    def _apply(self, must_say: bool, tier: Importance) -> None:
        if must_say:
            self.badge.set_text("Must say", "attention")
        else:
            tone = {"Key": "accent", "Normal": "neutral", "Minor": "neutral"}
            text = importance_label(tier)
            self.badge.set_text(text, tone[text])
        self.badge.setVisible(must_say or tier is not Importance.NORMAL)
        self.text.setProperty("tone", "muted" if tier is Importance.LOW and not must_say else "")
        self.text.style().unpolish(self.text)
        self.text.style().polish(self.text)
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        if not self.must_say():
            return
        p = current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QColor(p.attention)
        fill.setAlphaF(0.09)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(QRectF(self.rect()), RADIUS.md, RADIUS.md)
        bar = QColor(p.attention)
        painter.setBrush(bar)
        painter.drawRoundedRect(QRectF(0, 6, 3, self.height() - 12), 1.5, 1.5)


class SlideSection(QWidget):
    """A slide's heading and its points."""

    def __init__(self, deck: Deck, slide_index: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        slide = deck.slides[slide_index]
        self.slide_index = slide_index
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE.sm)
        eyebrow = label(f"Slide {slide.number}", "micro")
        eyebrow.setProperty("tone", "muted")
        layout.addWidget(eyebrow)
        title = label(slide.title or "Untitled slide", "heading", wrap=True)
        layout.addWidget(title)
        layout.addSpacing(SPACE.xs)
        self.rows: list[PointRow] = []
        points = deck.script_points_on(slide_index)
        if not points:
            empty = label("Nothing to follow on this slide yet.", "secondary")
            empty.setContentsMargins(SPACE.sm, SPACE.xs, 0, SPACE.xs)
            layout.addWidget(empty)
        for point in points:
            row = PointRow(point)
            self.rows.append(row)
            layout.addWidget(row)


class _Rail(QScrollArea):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedWidth(RAIL_WIDTH)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("scroll-body")
        self.list = QVBoxLayout(body)
        self.list.setContentsMargins(SPACE.md, SPACE.lg, SPACE.lg, SPACE.lg)
        self.list.setSpacing(SPACE.md)
        self.setWidget(body)
        self.viewport().setAutoFillBackground(False)
        body.setAutoFillBackground(False)
        self.setAccessibleName("Slides")


class EditorPage(QWidget):
    """Shows a deck's script. The window owns the deck and reacts to the signals."""

    start_requested = Signal()
    must_say_changed = Signal(str, bool)
    script_submitted = Signal(str)
    mode_changed = Signal(int)

    def __init__(self, mode_index: int = 0, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        top = QWidget()
        top_layout = QVBoxLayout(top)
        top_layout.setContentsMargins(SPACE.xxl, SPACE.xl, SPACE.xxl, SPACE.lg)
        self.mode = SegmentedControl(
            ["Rehearse", "Present"],
            mode_index,
            icons=["mic", "presentation"],
            accessible_name="Mode",
        )
        self.mode.changed.connect(self._on_mode)
        self.start = Button(
            "Start rehearsal",
            self.start_requested.emit,
            variant="primary",
            icon="play",
            hint="Ctrl+Return",
        )
        self.paste = Button("Paste a script…", self.open_script_dialog, icon="clipboard-paste")
        self.header = PageHeader("", "", eyebrow="Script", title_px=TYPE.title + 10)
        top_layout.setSpacing(SPACE.lg)
        top_layout.addWidget(self.header)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(SPACE.sm)
        toolbar.addWidget(self.paste)
        toolbar.addStretch(1)
        toolbar.addWidget(self.mode)
        toolbar.addSpacing(SPACE.xs)
        toolbar.addWidget(self.start)
        top_layout.addLayout(toolbar)
        outer.addWidget(top)
        rule = divider()
        outer.addWidget(rule)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.rail = _Rail()
        body.addWidget(self.rail)
        rail_rule = divider(vertical=True)
        body.addWidget(rail_rule)
        self.script_scroll = QScrollArea()
        self.script_scroll.setWidgetResizable(True)
        self.script_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.script_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.script_scroll.viewport().setAutoFillBackground(False)
        self.script_scroll.verticalScrollBar().valueChanged.connect(self._sync_rail)
        self.script_scroll.setAccessibleName("Script points by slide")
        body.addWidget(self.script_scroll, 1)
        outer.addLayout(body, 1)

        self._thumbs: list[SlideThumb] = []
        self._sections: list[SlideSection] = []
        self._script_text = ""
        self._scrolling_to = False
        self._deck: Deck | None = None
        self._on_mode(mode_index, emit=False)

    # ------------------------------------------------------------------ public API

    def show_deck(self, deck: Deck) -> None:
        self._deck = deck
        self.header.set_title(deck.title)
        lines = deck.script_points
        notes = sum(1 for p in lines if p.source.value != "slide")
        must = sum(1 for p in lines if p.must_say)
        parts = [
            f"{len(deck.slides)} slides",
            f"{len(lines)} points to follow",
            f"{notes} from your notes" if notes else "taken from slide text",
        ]
        if must:
            parts.append(f"{must} must-say")
        self.header.set_subtitle(" · ".join(parts))
        self._fill(deck)

    def rows(self) -> list[PointRow]:
        return [row for section in self._sections for row in section.rows]

    def thumbs(self) -> list[SlideThumb]:
        return list(self._thumbs)

    def selected_slide(self) -> int:
        return next((t.index for t in self._thumbs if t.is_selected()), 0)

    def open_script_dialog(self) -> None:
        editor = TextArea(
            "Slide 1: Good morning, everyone…\n\nSlide 2: Here's the problem we're solving…"
        )
        editor.setPlainText(self._script_text)
        editor.setMinimumHeight(260)
        editor.setAccessibleName("Separate script")
        dialog = Dialog(
            self,
            "Paste a separate script",
            SCRIPT_HINT,
            icon="clipboard-paste",
            confirm="Use this script",
            cancel="Cancel",
            details=editor,
        )
        dialog.setFixedWidth(620)
        if dialog.exec():
            self._script_text = editor.toPlainText().strip()
            self.script_submitted.emit(self._script_text)

    def scroll_to_slide(self, index: int) -> None:
        if not 0 <= index < len(self._sections):
            return
        section = self._sections[index]
        target = max(0, section.y() - SPACE.xl)
        bar = self.script_scroll.verticalScrollBar()
        self._select_thumb(index)
        self._scrolling_to = True
        if reduced_motion() or not self.isVisible():
            bar.setValue(target)
            self._scrolling_to = False
            return
        animation = animate_property(bar, b"value", target, MOTION.slow, start=bar.value())
        if animation is None:
            self._scrolling_to = False
        else:
            animation.finished.connect(self._end_scroll)

    # ------------------------------------------------------------------ internals

    def _end_scroll(self) -> None:
        self._scrolling_to = False

    def _on_mode(self, index: int, *, emit: bool = True) -> None:
        self.start.setText("Start rehearsal" if index == 0 else "Start presenting")
        if emit:
            self.mode_changed.emit(index)

    def _fill(self, deck: Deck) -> None:
        for thumb in self._thumbs:
            thumb.hide()  # deletion waits for the event loop; never paint a stale rail
            thumb.deleteLater()
        self._thumbs = []
        while self.rail.list.count():
            self.rail.list.takeAt(0)
        tint = deck_tint(deck.title)
        for slide in deck.slides:
            lines = len(slide.bullets) or min(3, len(deck.script_points_on(slide.index)))
            thumb = SlideThumb(slide.index, slide.title, max(1, lines), tint)
            thumb.clicked.connect(self.scroll_to_slide)
            self._thumbs.append(thumb)
            self.rail.list.addWidget(thumb)
        self.rail.list.addStretch(1)

        content = QWidget()
        content.setObjectName("scroll-body")
        column = QVBoxLayout(content)
        column.setContentsMargins(SPACE.xxl, SPACE.xl, SPACE.xxl, SPACE.huge)
        column.setSpacing(SPACE.xxl)
        self._sections = []
        if len(deck.script_points) > LONG_SCRIPT_POINTS:
            column.addWidget(_long_script_note(len(deck.script_points)))
        if deck.is_empty:
            column.addWidget(
                EmptyState(
                    "file-text",
                    "Nothing to follow yet",
                    "This deck has no speaker notes or slide text. Paste your script and "
                    "Throughline will follow along as you speak.",
                    [Button("Paste a script…", self.open_script_dialog, variant="primary")],
                )
            )
        for slide in deck.slides:
            section = SlideSection(deck, slide.index)
            for row in section.rows:
                row.must_say_changed.connect(self.must_say_changed)
            self._sections.append(section)
            column.addWidget(section)
        column.addStretch(1)
        wrapper = QWidget()
        wrapper.setObjectName("scroll-body")
        centred = QHBoxLayout(wrapper)
        centred.setContentsMargins(0, 0, 0, 0)
        content.setMaximumWidth(780)
        centred.addWidget(content, 1)
        centred.addStretch(0)
        self.script_scroll.setWidget(wrapper)
        self._select_thumb(0)

    def _select_thumb(self, index: int) -> None:
        for thumb in self._thumbs:
            thumb.set_selected(thumb.index == index)

    def _sync_rail(self, value: int) -> None:
        if self._scrolling_to or not self._sections:
            return
        index = 0
        for section in self._sections:
            if section.y() - SPACE.xxxl <= value:
                index = section.slide_index
        bar = self.script_scroll.verticalScrollBar()
        if value >= bar.maximum() and bar.maximum() > 0:
            index = self._sections[-1].slide_index
        self._select_thumb(index)
        thumb = self._thumbs[index] if index < len(self._thumbs) else None
        if thumb is not None:
            self.rail.ensureWidgetVisible(thumb, 0, SPACE.xl)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(960, 640)


def _long_script_note(count: int) -> QWidget:
    note = QFrame()
    note.setProperty("role", "panel")
    layout = QHBoxLayout(note)
    layout.setContentsMargins(SPACE.lg, SPACE.md, SPACE.lg, SPACE.md)
    layout.setSpacing(SPACE.md)
    layout.addWidget(StatusBadge("Long script", "attention"), 0, Qt.AlignmentFlag.AlignTop)
    text = label(
        f"{count} points is a lot to keep track of. Star the ones you can't skip, so the "
        "nudges on stage stay focused on what matters.",
        "secondary",
        wrap=True,
    )
    layout.addWidget(text, 1)
    return note
