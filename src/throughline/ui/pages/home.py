"""Home: your presentations as cards, recent rehearsals, and a first-run empty state."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from throughline.ui.assets import mono_font, ui_font
from throughline.ui.charts import Ring, coverage_tone
from throughline.ui.kit.buttons import Button
from throughline.ui.kit.surfaces import (
    Card,
    EmptyState,
    IconTile,
    ListRow,
    ScrollPage,
    SectionHeader,
)
from throughline.ui.kit.text import label
from throughline.ui.motion import Tween
from throughline.ui.shell import PageHeader
from throughline.ui.theme import current, manager
from throughline.ui.thumbs import ASPECT, deck_tint, paint_slide
from throughline.ui.tokens import MOTION, RADIUS, SPACE, TYPE, ThemeMode

if TYPE_CHECKING:
    from collections.abc import Sequence

    from PySide6.QtGui import QKeyEvent, QMouseEvent, QPaintEvent, QResizeEvent

    from throughline.services.history import HistoryEntry

MAX_DECKS: Final = 9
MAX_RECENT: Final = 6
WIDE_PX: Final = 820
TIMESTAMP: Final = "%Y-%m-%d %H:%M"


@dataclass(frozen=True, slots=True)
class DeckSummary:
    title: str
    path: str
    slide_count: int
    sessions: int
    last_started: str
    last_coverage: float


def summarize(entries: Sequence[HistoryEntry]) -> list[DeckSummary]:
    """One summary per deck, most recently rehearsed first."""
    by_deck: dict[str, list[HistoryEntry]] = {}
    for entry in entries:
        by_deck.setdefault(entry.deck_title, []).append(entry)
    summaries = []
    for title, sessions in by_deck.items():
        last = max(sessions, key=lambda e: e.started)
        path = next((e.deck_path for e in reversed(sessions) if e.deck_path), "")
        summaries.append(
            DeckSummary(
                title, path, last.slide_count, len(sessions), last.started, last.coverage_ratio
            )
        )
    return sorted(summaries, key=lambda s: s.last_started, reverse=True)


def friendly_date(started: str, *, with_time: bool = False) -> str:
    try:
        moment = datetime.strptime(started, TIMESTAMP)
    except ValueError:
        return started
    text = f"{moment:%b} {moment.day}"
    return f"{text}, {moment:%H:%M}" if with_time else text


def duration_text(seconds: float) -> str:
    minutes, secs = divmod(round(seconds), 60)
    return f"{minutes}:{secs:02d}"


class DeckThumb(QWidget):
    """The 16:9 cover at the top of a deck card."""

    def __init__(self, title: str, slides: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._title = title
        self._slides = slides
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        manager().changed.connect(self.update)

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt override
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt override
        return round(width * ASPECT)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt override
        self.setFixedHeight(self.heightForWidth(event.size().width()))

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(240, self.heightForWidth(240))

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        p = current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        paint_slide(
            painter,
            rect,
            title=self._title,
            lines=3,
            tint=deck_tint(self._title),
            p=p,
            dark=manager().mode is ThemeMode.DARK,
            title_px=max(16.0, rect.width() * 0.075),
        )
        if self._slides:
            text = f"{self._slides} slides"
            font = ui_font(TYPE.caption, QFont.Weight.Medium)
            painter.setFont(font)
            width = painter.fontMetrics().horizontalAdvance(text) + 14
            pill = QRectF(rect.right() - width - 10, rect.bottom() - 30, width, 20)
            fill = QColor(p.canvas)
            fill.setAlphaF(0.85)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(pill, 10, 10)
            painter.setPen(QColor(p.text_secondary))
            painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, text)


class DeckCard(Card):
    """A deck you've rehearsed: cover, title, how often and how well."""

    def __init__(self, summary: DeckSummary, parent: QWidget | None = None) -> None:
        super().__init__(parent, interactive=True, padding=SPACE.md, spacing=SPACE.md)
        self.summary = summary
        self.setAccessibleName(f"Open {summary.title}")
        self.body.addWidget(DeckThumb(summary.title, summary.slide_count))
        row = QHBoxLayout()
        row.setContentsMargins(SPACE.xs, 0, SPACE.xs, SPACE.xs)
        row.setSpacing(SPACE.md)
        text = QVBoxLayout()
        text.setSpacing(2)
        title = label(summary.title, "strong", wrap=True)
        title.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        title.setMaximumHeight(42)
        text.addWidget(title)
        times = "once" if summary.sessions == 1 else f"{summary.sessions} times"
        meta = label(f"Rehearsed {times} · {friendly_date(summary.last_started)}", "caption")
        meta.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        text.addWidget(meta)
        row.addLayout(text, 1)
        ring = Ring(summary.last_coverage, size=40, thickness=3.5)
        ring.setToolTip(f"Last time you covered {summary.last_coverage:.0%} of your points")
        row.addWidget(ring, 0, Qt.AlignmentFlag.AlignVCenter)
        self.body.addLayout(row)


class NewDeckCard(QWidget):
    """A dashed card that opens the file picker (files can also be dropped anywhere)."""

    clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._hover = Tween(self, MOTION.fast)
        self._hover.changed.connect(self.update)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("New presentation")
        self.setMinimumHeight(180)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE.xl, SPACE.xl, SPACE.xl, SPACE.xl)
        layout.setSpacing(SPACE.sm)
        layout.addStretch(1)
        layout.addWidget(IconTile("plus", "accent", 40), 0, Qt.AlignmentFlag.AlignHCenter)
        title = label("New presentation", "strong")
        title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(title)
        hint = label("Drop a file here, or click to browse", "caption")
        hint.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(hint)
        layout.addStretch(1)
        manager().changed.connect(self.update)

    def enterEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        self._hover.to(1.0)

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        self._hover.to(0.0)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt override
        if event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space}:
            self.clicked.emit()
            return
        super().keyPressEvent(event)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        p = current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        color = QColor(
            p.accent if (self.hasFocus() or self._hover.value > 0.5) else p.border_strong
        )
        pen = QPen(color, 1.5, Qt.PenStyle.DashLine)
        pen.setDashPattern([4, 4])
        painter.setPen(pen)
        fill = QColor(p.accent)
        fill.setAlphaF(0.04 * self._hover.value)
        painter.setBrush(fill)
        painter.drawRoundedRect(rect, RADIUS.xl, RADIUS.xl)


class _Feature(QWidget):
    def __init__(self, icon: str, title: str, body: str) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE.sm)
        layout.addWidget(IconTile(icon, "accent", 32))
        layout.addWidget(label(title, "strong"))
        layout.addWidget(label(body, "caption", wrap=True))
        layout.addStretch(1)


class _Grid(QWidget):
    """Cards in two or three columns depending on the available width."""

    def __init__(self) -> None:
        super().__init__()
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(SPACE.lg)
        self._grid.setVerticalSpacing(SPACE.lg)
        self._cards: list[QWidget] = []
        self._columns = 0

    def set_cards(self, cards: list[QWidget]) -> None:
        for card in self._cards:
            card.setParent(None)
            card.hide()
            card.deleteLater()
        self._cards = cards
        self._columns = 0
        self._place()

    def cards(self) -> list[QWidget]:
        return list(self._cards)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._place()

    def _place(self) -> None:
        columns = 3 if self.width() >= WIDE_PX else 2
        if columns == self._columns and all(self._grid.indexOf(c) >= 0 for c in self._cards):
            return
        self._columns = columns
        for card in self._cards:
            self._grid.removeWidget(card)
        for i, card in enumerate(self._cards):
            self._grid.addWidget(card, i // columns, i % columns, Qt.AlignmentFlag.AlignTop)
        for column in range(3):
            self._grid.setColumnStretch(column, 1 if column < columns else 0)


class HomePage(ScrollPage):
    """Signals ask the window to act; the page itself only displays history."""

    new_requested = Signal()
    sample_requested = Signal()
    deck_requested = Signal(str, str)
    """(path, title) of a deck card that was clicked."""

    def __init__(self) -> None:
        super().__init__(1080)
        self._header_actions: list[QWidget] = [
            Button("Try the sample deck", self.sample_requested.emit, icon="play"),
            Button(
                "New presentation",
                self.new_requested.emit,
                variant="primary",
                icon="plus",
                hint="Ctrl+O",
            ),
        ]
        self.header = PageHeader(
            "Presentations",
            "Rehearse any deck. Throughline keeps your place while you speak.",
            eyebrow="Library",
            actions=self._header_actions,
        )
        self.body.addWidget(self.header)
        self._empty = self._build_empty()
        self.body.addWidget(self._empty)
        self._decks_header = SectionHeader("Your decks")
        self.body.addWidget(self._decks_header)
        self.grid = _Grid()
        self.body.addWidget(self.grid)
        self._recent_header = SectionHeader("Recent rehearsals")
        self.body.addSpacing(SPACE.sm)
        self.body.addWidget(self._recent_header)
        self._recent = QVBoxLayout()
        self._recent.setSpacing(0)
        recent_box = QWidget()
        recent_box.setLayout(self._recent)
        self.recent_card = Card(padding=SPACE.sm, spacing=0)
        self.recent_card.body.addWidget(recent_box)
        self.body.addWidget(self.recent_card)
        self.body.addStretch(1)

    def _build_empty(self) -> QWidget:
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, SPACE.xl, 0, 0)
        layout.setSpacing(SPACE.xxl)
        self.empty_state = EmptyState(
            "presentation",
            "Your stage is set.",
            "Open a PowerPoint, PDF, Word file or plain script. Throughline follows along as "
            "you speak, even when you paraphrase.",
            [
                Button(
                    "Open a presentation",
                    self.new_requested.emit,
                    variant="primary",
                    size="lg",
                    icon="folder-open",
                ),
                Button("Try the sample deck", self.sample_requested.emit, size="lg"),
            ],
        )
        layout.addWidget(self.empty_state)
        features = QHBoxLayout()
        features.setSpacing(SPACE.xxl)
        for icon, title, body in (
            (
                "audio-lines",
                "Follows your words",
                "Matches what you mean, not just the exact lines.",
            ),
            ("flag", "Catches what you skip", "A quiet nudge on screen, never an alarm."),
            (
                "shield-check",
                "Stays on this computer",
                "Your voice is transcribed here and never uploaded.",
            ),
        ):
            features.addWidget(_Feature(icon, title, body), 1)
        card = Card(padding=SPACE.xl)
        card.body.addLayout(features)
        layout.addWidget(card)
        return box

    def refresh(self, entries: Sequence[HistoryEntry]) -> None:
        decks = summarize(entries)[:MAX_DECKS]
        has_history = bool(entries)
        self._empty.setVisible(not has_history)
        for widget in (
            self._decks_header,
            self.grid,
            self._recent_header,
            self.recent_card,
            *self._header_actions,
        ):
            widget.setVisible(has_history)
        self.header.set_subtitle(
            "Pick up where you left off, or start something new."
            if has_history
            else "Rehearse any deck. Throughline keeps your place while you speak."
        )
        cards: list[QWidget] = []
        for summary in decks:
            card = DeckCard(summary)
            card.clicked.connect(lambda s=summary: self.deck_requested.emit(s.path, s.title))
            cards.append(card)
        new_card = NewDeckCard()
        new_card.clicked.connect(self.new_requested.emit)
        cards.append(new_card)
        self.grid.set_cards(cards)
        while self._recent.count():
            item = self._recent.takeAt(0)
            if item is not None and item.widget() is not None:
                item.widget().hide()  # type: ignore[union-attr]
                item.widget().deleteLater()  # type: ignore[union-attr]
        for entry in sorted(entries, key=lambda e: e.started, reverse=True)[:MAX_RECENT]:
            self._recent.addWidget(_session_row(entry))

    def deck_cards(self) -> list[DeckCard]:
        return [c for c in self.grid.cards() if isinstance(c, DeckCard)]


def _session_row(entry: HistoryEntry) -> ListRow:
    mode = "Rehearsal" if entry.mode == "rehearsal" else "Live"
    trailing = QWidget()
    layout = QHBoxLayout(trailing)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(SPACE.lg)
    pace = QLabel(f"{entry.average_wpm:.0f} WPM")
    pace.setFont(mono_font(TYPE.caption))
    pace.setProperty("tone", "secondary")
    coverage = QLabel(f"{entry.coverage_ratio:.0%}")
    coverage.setFont(ui_font(TYPE.body, QFont.Weight.DemiBold, tabular=True))
    coverage.setProperty("tone", coverage_tone(entry.coverage_ratio))
    coverage.setMinimumWidth(40)
    coverage.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    layout.addWidget(pace)
    layout.addWidget(coverage)
    row = ListRow(
        entry.deck_title,
        f"{mode} · {friendly_date(entry.started, with_time=True)} · "
        f"{duration_text(entry.duration_s)}",
        icon="mic" if entry.mode == "rehearsal" else "presentation",
        tone="accent",
        trailing=trailing,
        interactive=False,
    )
    row.setAccessibleName(
        f"{entry.deck_title}, {mode.lower()} on {friendly_date(entry.started, with_time=True)}: "
        f"{entry.coverage_ratio:.0%} covered at {entry.average_wpm:.0f} words per minute"
    )
    return row


def file_exists(path: str) -> bool:
    return bool(path) and Path(path).is_file()
