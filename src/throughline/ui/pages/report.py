"""The report after a session: one headline number, then the detail behind it."""

from __future__ import annotations

from itertools import zip_longest
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from throughline.domain.analytics import COMFORTABLE_WPM
from throughline.report import clock
from throughline.ui.assets import display_font, ui_font
from throughline.ui.charts import (
    GOOD_COVERAGE,
    BarList,
    BarRow,
    CountUp,
    LineChart,
    Ring,
    coverage_tone,
    minute_ticks,
)
from throughline.ui.kit.buttons import Button
from throughline.ui.kit.surfaces import Card, IconTile, ScrollPage, StatusBadge
from throughline.ui.kit.text import label
from throughline.ui.pages.home import friendly_date
from throughline.ui.shell import PageHeader
from throughline.ui.tokens import SPACE, TYPE

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from PySide6.QtGui import QResizeEvent

    from throughline.domain.analytics import SessionReport
    from throughline.services.history import HistoryEntry

TWO_COLUMN_PX: Final = 760
STATS_ONE_ROW_PX: Final = 520


def headline(report: SessionReport) -> tuple[str, str]:
    """A plain-language summary of the session: (headline, supporting line)."""
    covered = sum(s.covered for s in report.slides)
    total = sum(s.total for s in report.slides)
    title = f"You covered {covered} of {total} points." if total else "Session complete."
    must = len(report.missed_must_say)
    key = len(report.missed_key)
    if must:
        detail = (
            f"{must} must-say point{'s' if must != 1 else ''} slipped through. "
            "They're listed below, so you can practise them next time."
        )
    elif key:
        detail = (
            f"{'One key point' if key == 1 else f'{key} key points'} slipped. "
            "Everything else landed."
        )
    elif report.coverage_ratio >= GOOD_COVERAGE:
        detail = "Every key point landed. That's a talk you can give with confidence."
    else:
        detail = "A few points slipped. The slides that need another pass are below."
    return title, detail


class StatTile(QWidget):
    """A small labelled number that counts up when the report appears."""

    def __init__(
        self,
        caption: str,
        fmt: Callable[[float], str],
        *,
        note: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._fmt = fmt
        self._target = 0.0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        top = label(caption, "micro")
        top.setProperty("tone", "muted")
        layout.addWidget(top)
        self.value = QLabel(fmt(0))
        self.value.setFont(ui_font(TYPE.title, QFont.Weight.DemiBold, tabular=True))
        layout.addWidget(self.value)
        self.note = label(note, "caption")
        self.note.setVisible(bool(note))
        layout.addWidget(self.note)
        self._count = CountUp(self, lambda v: self.value.setText(self._fmt(v)))

    def set_value(self, value: float, *, note: str = "", tone: str = "", animate: bool) -> None:
        self._target = value
        self.note.setText(note)
        self.note.setVisible(bool(note))
        self.note.setProperty("tone", tone)
        self.note.style().unpolish(self.note)
        self.note.style().polish(self.note)
        if animate:
            self._count.run(value)
        else:
            self.value.setText(self._fmt(value))


class _StatGrid(QWidget):
    """Stat tiles in one row, or two rows of two when the card is narrow."""

    def __init__(self, tiles: list[StatTile]) -> None:
        super().__init__()
        self._tiles = tiles
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(SPACE.xxl)
        self._grid.setVerticalSpacing(SPACE.lg)
        self._columns = 0
        self._place(4)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._place(4 if event.size().width() >= STATS_ONE_ROW_PX else 2)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        widest = max(t.sizeHint().width() for t in self._tiles)
        return QSize(widest * 2 + SPACE.xxl, super().minimumSizeHint().height())

    def _place(self, columns: int) -> None:
        if columns == self._columns:
            return
        self._columns = columns
        for tile in self._tiles:
            self._grid.removeWidget(tile)
        for i, tile in enumerate(self._tiles):
            self._grid.addWidget(tile, i // columns, i % columns)
        for column in range(4):
            self._grid.setColumnStretch(column, 0)
        self._grid.setColumnStretch(columns, 1)


class _Columns(QWidget):
    """Cards in two columns that each stack at their own heights, so a short card
    never stretches to match its neighbour. Below ``TWO_COLUMN_PX`` they form
    one column, alternating left and right so the reading order holds."""

    def __init__(self, left: Sequence[QWidget], right: Sequence[QWidget]) -> None:
        super().__init__()
        self._left, self._right = list(left), list(right)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(SPACE.lg)
        self._holders: list[QWidget] = []
        self._columns: list[QVBoxLayout] = []
        for _ in range(2):
            holder = QWidget()
            column = QVBoxLayout(holder)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(SPACE.lg)
            row.addWidget(holder, 1, Qt.AlignmentFlag.AlignTop)
            self._holders.append(holder)
            self._columns.append(column)
        self._wide: bool | None = None
        self._place(True)

    @property
    def is_wide(self) -> bool:
        return bool(self._wide)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._place(event.size().width() >= TWO_COLUMN_PX)

    def _place(self, wide: bool) -> None:
        if wide == self._wide:
            return
        self._wide = wide
        for column in self._columns:
            while column.count():
                column.takeAt(0)
        if wide:
            groups = [self._left, self._right]
        else:
            pairs = zip_longest(self._left, self._right)
            groups = [[card for pair in pairs for card in pair if card is not None], []]
        for column, cards in zip(self._columns, groups, strict=True):
            for card in cards:
                column.addWidget(card)
        self._holders[1].setVisible(wide)


def _section(title: str, subtitle: str = "") -> tuple[Card, QVBoxLayout]:
    card = Card(padding=SPACE.xl, spacing=SPACE.md)
    head = QVBoxLayout()
    head.setSpacing(2)
    head.addWidget(label(title, "heading"))
    note = label(subtitle, "caption", wrap=True)
    note.setVisible(bool(subtitle))
    head.addWidget(note)
    card.body.addLayout(head)
    card.body.addSpacing(SPACE.xs)
    return card, card.body


class MissedRow(QWidget):
    """A point that slipped, the slide it belongs to and a jump button."""

    def __init__(self, text: str, slide_index: int, slide_title: str, must_say: bool) -> None:
        super().__init__()
        self.slide_index = slide_index
        row = QHBoxLayout(self)
        row.setContentsMargins(0, SPACE.sm, 0, SPACE.sm)
        row.setSpacing(SPACE.md)
        row.addWidget(IconTile("flag", "attention", 28), 0, Qt.AlignmentFlag.AlignTop)
        text_box = QVBoxLayout()
        text_box.setSpacing(2)
        body = label(f"“{text}”", "body", wrap=True)
        text_box.addWidget(body)
        meta = QHBoxLayout()
        meta.setSpacing(SPACE.sm)
        meta.addWidget(label(f"Slide {slide_index + 1} · {slide_title or 'Untitled'}", "caption"))
        if must_say:
            meta.addWidget(StatusBadge("Must say", "attention", dot=False))
        meta.addStretch(1)
        text_box.addLayout(meta)
        row.addLayout(text_box, 1)
        self.jump = Button("Jump to slide", variant="ghost", size="sm", icon="arrow-right")
        row.addWidget(self.jump, 0, Qt.AlignmentFlag.AlignTop)


class ReportPage(ScrollPage):
    """Signals ask the window to act; the page only shows a report."""

    rehearse_requested = Signal()
    export_markdown_requested = Signal()
    export_pdf_requested = Signal()
    jump_requested = Signal(int)

    def __init__(self) -> None:
        super().__init__(1080)
        export = Button("Export", icon="download")
        menu = QMenu(export)
        menu.addAction("Markdown…", self.export_markdown_requested.emit)
        menu.addAction("PDF…", self.export_pdf_requested.emit)
        export.setMenu(menu)
        self.export = export
        self.again = Button(
            "Rehearse again", self.rehearse_requested.emit, variant="primary", icon="rotate-ccw"
        )
        self.header = PageHeader("", "", eyebrow="Report", actions=[export, self.again])
        self.body.addWidget(self.header)
        self.body.addWidget(self._build_hero())

        self.coverage_card, coverage = _section(
            "Coverage by slide", "Click a slide to open it in the script."
        )
        self.coverage = BarList(clickable=True, label_width=220)
        self.coverage.row_clicked.connect(self._on_coverage_clicked)
        coverage.addWidget(self.coverage)
        coverage.addStretch(1)
        self.missed_card, missed = _section("Points to revisit")
        self.missed_list = QVBoxLayout()
        self.missed_list.setSpacing(0)
        missed.addLayout(self.missed_list)
        self.missed_empty = label("Nothing slipped. Every point landed.", "secondary")
        missed.addWidget(self.missed_empty)
        missed.addStretch(1)

        self.pace_card, pace = _section(
            "Pace",
            f"Words per minute over the talk. The shaded band ({COMFORTABLE_WPM[0]}–"
            f"{COMFORTABLE_WPM[1]}) is easy for an audience to follow.",
        )
        self.pace = LineChart(
            x_label=clock,
            x_ticks=minute_ticks,
            band=(float(COMFORTABLE_WPM[0]), float(COMFORTABLE_WPM[1])),
            y_floor=80.0,
            height=200,
        )
        pace.addWidget(self.pace)
        pace.addStretch(1)
        self.fillers_card, fillers = _section("Filler words")
        self.fillers = BarList(label_width=120)
        fillers.addWidget(self.fillers)
        self.fillers_empty = label("No filler words. Clean delivery.", "secondary")
        fillers.addWidget(self.fillers_empty)
        fillers.addStretch(1)

        self.tips_card, tips = _section("For next time")
        self.tips_list = QVBoxLayout()
        self.tips_list.setSpacing(SPACE.sm)
        tips.addLayout(self.tips_list)
        tips.addStretch(1)
        self.trend_card, trend = _section(
            "Your progress", "Coverage across your rehearsals of this deck."
        )
        self.trend = LineChart(
            x_label=lambda v: f"#{int(v) + 1}",
            y_label=lambda v: f"{v:.0%}",
            dots=True,
            y_floor=0.0,
            y_ceiling=1.0,
            height=180,
        )
        trend.addWidget(self.trend)
        trend.addStretch(1)
        self.columns = _Columns(
            [self.coverage_card, self.pace_card, self.tips_card],
            [self.missed_card, self.fillers_card, self.trend_card],
        )
        self.body.addWidget(self.columns)
        self.body.addStretch(1)
        self._report: SessionReport | None = None

    def _build_hero(self) -> Card:
        hero = Card(padding=SPACE.xxl, spacing=SPACE.xl)
        row = QHBoxLayout()
        row.setSpacing(SPACE.xxl)
        self.ring = Ring(0.0, size=148, thickness=9, serif=True, caption="covered")
        row.addWidget(self.ring, 0, Qt.AlignmentFlag.AlignVCenter)
        text = QVBoxLayout()
        text.setSpacing(SPACE.sm)
        self.headline = QLabel()
        self.headline.setFont(display_font(TYPE.title + 12))
        self.headline.setWordWrap(True)
        text.addStretch(1)
        text.addWidget(self.headline)
        self.subline = label("", "secondary", wrap=True)
        text.addWidget(self.subline)
        text.addSpacing(SPACE.lg)
        self.duration = StatTile("Duration", clock)
        self.wpm = StatTile("Pace", lambda v: f"{v:.0f} wpm")
        self.filler_rate = StatTile("Fillers", lambda v: f"{v:.1f}/min")
        self.pauses = StatTile("Long pauses", lambda v: f"{v:.0f}")
        self.stats = _StatGrid([self.duration, self.wpm, self.filler_rate, self.pauses])
        text.addWidget(self.stats)
        text.addStretch(1)
        row.addLayout(text, 1)
        hero.body.addLayout(row)
        # The headline and the stats wrap when narrow, so the card needs the height
        # its contents ask for at the current width. A Fixed policy capped it at
        # the wide height and cut the second row of stats off.
        hero.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        return hero

    # ------------------------------------------------------------------ public API

    def show_report(
        self,
        report: SessionReport,
        history: Sequence[HistoryEntry],
        *,
        mode: str,
        started: str = "",
        animate: bool = True,
    ) -> None:
        self._report = report
        eyebrow = "Rehearsal report" if mode == "rehearsal" else "Live session report"
        if started:
            eyebrow += f" · {friendly_date(started, with_time=True)}"
        self.header.set_eyebrow(eyebrow)
        self.header.set_title(report.deck_title)
        title, detail = headline(report)
        self.headline.setText(title)
        self.subline.setText(detail)
        self.ring.set_value(report.coverage_ratio, animate=animate)
        low, high = COMFORTABLE_WPM
        pace_note, pace_tone = (
            ("A little fast", "attention")
            if report.average_wpm > high
            else ("A little slow", "attention")
            if 0 < report.average_wpm < low
            else ("Comfortable", "accent")
        )
        self.duration.set_value(
            report.duration_s, note=f"{report.word_count:,} words", animate=animate
        )
        self.wpm.set_value(report.average_wpm, note=pace_note, tone=pace_tone, animate=animate)
        self.filler_rate.set_value(
            report.fillers_per_minute, note=f"{report.filler_total} in total", animate=animate
        )
        self.pauses.set_value(len(report.long_pauses), note="over 3 seconds", animate=animate)
        self._fill_coverage(report, animate)
        self._fill_missed(report)
        self.pace.set_series(
            [p.at for p in report.pace], [p.wpm for p in report.pace], animate=animate
        )
        self.pace_card.setVisible(bool(report.pace))
        self._fill_fillers(report, animate)
        self._fill_tips(report)
        ordered = sorted(history, key=lambda e: e.started)
        self.trend.set_series(
            list(range(len(ordered))), [e.coverage_ratio for e in ordered], animate=animate
        )
        self.trend_card.setVisible(len(ordered) >= 2)
        self.verticalScrollBar().setValue(0)

    def missed_rows(self) -> list[MissedRow]:
        rows = []
        for i in range(self.missed_list.count()):
            item = self.missed_list.itemAt(i)
            widget = item.widget() if item is not None else None
            if isinstance(widget, MissedRow):
                rows.append(widget)
        return rows

    # ------------------------------------------------------------------ internals

    def _on_coverage_clicked(self, row: int) -> None:
        if self._report is not None and 0 <= row < len(self._report.slides):
            self.jump_requested.emit(self._report.slides[row].slide_index)

    def _fill_coverage(self, report: SessionReport, animate: bool) -> None:
        self.coverage.set_rows(
            [
                BarRow(
                    f"{s.slide_index + 1}. {s.title or 'Untitled'}",
                    s.ratio,
                    f"{s.covered}/{s.total}",
                    coverage_tone(s.ratio),
                )
                for s in report.slides
            ],
            animate=animate,
        )

    def _fill_missed(self, report: SessionReport) -> None:
        _clear(self.missed_list)
        must = set(report.missed_must_say)
        count = 0
        for slide in report.slides:
            for text in slide.missed_texts:
                row = MissedRow(text, slide.slide_index, slide.title, text in must)
                row.jump.clicked.connect(
                    lambda _=False, i=slide.slide_index: self.jump_requested.emit(i)
                )
                self.missed_list.addWidget(row)
                count += 1
        self.missed_empty.setVisible(count == 0)

    def _fill_fillers(self, report: SessionReport, animate: bool) -> None:
        ranked = sorted(report.fillers.items(), key=lambda kv: kv[1], reverse=True)
        top = ranked[0][1] if ranked else 1
        self.fillers.set_rows(
            [BarRow(f"“{word}”", count / top, str(count), "neutral") for word, count in ranked],
            animate=animate,
        )
        self.fillers.setVisible(bool(ranked))
        self.fillers_empty.setVisible(not ranked)

    def _fill_tips(self, report: SessionReport) -> None:
        _clear(self.tips_list)
        tips = report.tips or ("Nothing to change. Run it once more to lock it in.",)
        for tip in tips:
            row = QHBoxLayout()
            row.setSpacing(SPACE.md)
            row.addWidget(IconTile("target", "accent", 28), 0, Qt.AlignmentFlag.AlignTop)
            row.addWidget(label(tip, "body", wrap=True), 1)
            holder = QWidget()
            holder.setLayout(row)
            row.setContentsMargins(0, 0, 0, 0)
            self.tips_list.addWidget(holder)


def _clear(layout: QVBoxLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget() if item is not None else None
        if widget is not None:
            widget.hide()
            widget.deleteLater()
