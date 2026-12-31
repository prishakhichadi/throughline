"""The command palette: press Ctrl/Cmd+K, type a few letters, press Return."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QEvent, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from throughline.ui.assets import paint_icon, ui_font
from throughline.ui.kit.buttons import Keycaps
from throughline.ui.kit.feedback import _Scrim
from throughline.ui.kit.inputs import SearchField
from throughline.ui.kit.text import label
from throughline.ui.theme import current, manager
from throughline.ui.tokens import RADIUS, SPACE, TYPE

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from PySide6.QtGui import QKeyEvent, QMouseEvent, QPaintEvent

MAX_RESULTS: Final = 9
ROW_HEIGHT: Final = 40
MAX_LIST_HEIGHT: Final = 400


@dataclass(frozen=True)
class Command:
    """Something the palette can do. ``keywords`` help matching without being shown."""

    title: str
    action: Callable[[], object]
    icon: str = "command"
    group: str = "Actions"
    shortcut: str = ""
    subtitle: str = ""
    keywords: tuple[str, ...] = field(default=())


def match_score(query: str, command: Command) -> float | None:
    """Higher is better; None means no match.

    Every query character must appear in order (so "nwp" finds "New presentation"),
    mostly at word starts or in runs; letters scattered mid-word don't count.
    Matches in the title score higher than ones in keywords.
    """
    query = query.casefold().strip()
    if not query:
        return 0.0
    best: float | None = None
    for weight, text in (
        (1.0, command.title),
        (0.6, " ".join(command.keywords)),
        (0.5, command.subtitle),
    ):
        haystack = text.casefold()
        if not haystack:
            continue
        score: float | None
        if haystack.startswith(query):
            score = 100.0
        elif f" {query}" in f" {haystack}":
            score = 80.0
        elif query in haystack:
            score = 60.0
        else:
            score = _subsequence(query, haystack)
        if score is None:
            continue
        score *= weight
        best = score if best is None else max(best, score)
    return best


def _subsequence(query: str, haystack: str) -> float | None:
    position = 0
    score = 0.0
    for char in query:
        found = haystack.find(char, position)
        if found < 0:
            return None
        at_word_start = found == 0 or haystack[found - 1] in " -/"
        score += 4.0 if at_word_start else 1.0
        if found == position:
            score += 1.0
        position = found + 1
    if score < 2 * len(query):
        return None  # letters scattered mid-word: more noise than match
    return min(50.0, score * 2)


def rank(query: str, commands: Sequence[Command]) -> list[Command]:
    scored = [(match_score(query, c), i, c) for i, c in enumerate(commands)]
    kept = [(s, i, c) for s, i, c in scored if s is not None]
    kept.sort(key=lambda t: (-(t[0] or 0.0), t[1]))
    return [c for _, _, c in kept[:MAX_RESULTS]]


class _Row(QWidget):
    clicked = Signal()

    def __init__(self, command: Command) -> None:
        super().__init__()
        self.command = command
        self._selected = False
        self.setFixedHeight(ROW_HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(SPACE.md + 16 + SPACE.md, 0, SPACE.md, 0)
        layout.setSpacing(SPACE.sm)
        title = QLabel(command.title)
        title.setFont(ui_font(TYPE.body))
        layout.addWidget(title)
        if command.subtitle:
            sub = label(command.subtitle, "caption")
            layout.addWidget(sub)
        layout.addStretch(1)
        if command.shortcut:
            layout.addWidget(Keycaps(command.shortcut))
        self.setAccessibleName(command.title)

    def set_selected(self, selected: bool) -> None:
        self._selected = selected
        self.update()

    def is_selected(self) -> bool:
        return self._selected

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        p = current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._selected:
            fill = QColor(p.accent)
            fill.setAlphaF(0.12)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(QRectF(self.rect()), RADIUS.md, RADIUS.md)
        color = p.accent if self._selected else p.text_secondary
        paint_icon(
            painter, self.command.icon, color, QRectF(SPACE.md, self.height() / 2 - 8, 16, 16)
        )


class CommandPalette(QDialog):
    """A search box over a short ranked list of commands, centred near the top."""

    WIDTH: Final = 580
    MARGIN: Final = 24

    def __init__(self, parent: QWidget | None, commands: Sequence[Command]) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAccessibleName("Command palette")
        self._commands = list(commands)
        self._rows: list[_Row] = []
        self._headings: dict[int, QLabel] = {}  # first row of a group -> its heading
        self._index = 0
        self._scrim: _Scrim | None = None
        self.chosen: Command | None = None
        m = self.MARGIN
        layout = QVBoxLayout(self)
        layout.setContentsMargins(m + SPACE.sm, m + SPACE.sm, m + SPACE.sm, m + SPACE.sm)
        layout.setSpacing(SPACE.sm)
        self.search = SearchField("Type a command or search…")
        self.search.setMinimumHeight(40)
        self.search.setFont(ui_font(TYPE.body_large))
        self.search.textChanged.connect(self._refresh)
        self.search.installEventFilter(self)
        layout.addWidget(self.search)
        self._list_box = QWidget()
        self._list = QVBoxLayout(self._list_box)
        self._list.setContentsMargins(0, 0, SPACE.sm, 0)  # clear of the scrollbar
        self._list.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self._list_box)
        self._scroll = scroll
        self._list_box.setObjectName("scroll-body")
        layout.addWidget(scroll)
        self.empty = label("Nothing matches. Try fewer letters.", "secondary")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setVisible(False)
        layout.addWidget(self.empty)
        hint = QHBoxLayout()
        hint.setSpacing(SPACE.xs)
        for keys, text in (("Up", "move"), ("Return", "run"), ("Escape", "close")):
            hint.addWidget(Keycaps(keys))
            hint.addWidget(label(text, "caption"))
            hint.addSpacing(SPACE.md)
        hint.addStretch(1)
        layout.addLayout(hint)
        self.setFixedWidth(self.WIDTH + 2 * m)
        manager().changed.connect(self.update)
        self._refresh("")

    # ------------------------------------------------------------------ API

    def results(self) -> list[Command]:
        return [row.command for row in self._rows]

    def selected(self) -> Command | None:
        return self._rows[self._index].command if self._rows else None

    def run_selected(self) -> None:
        command = self.selected()
        if command is None:
            return
        self.chosen = command
        self.accept()

    # ------------------------------------------------------------------ internals

    def _refresh(self, query: str) -> None:
        for row in self._rows:
            row.hide()
            row.deleteLater()
        while self._list.count():
            self._list.takeAt(0)
        self._rows = []
        self._headings = {}
        ranked = rank(query, self._commands)
        group = None
        for command in ranked:
            if not query and command.group != group:
                group = command.group
                heading = label(group, "micro")
                heading.setProperty("tone", "muted")
                heading.setContentsMargins(SPACE.md, SPACE.sm, 0, SPACE.xs)
                self._list.addWidget(heading)
                self._headings[len(self._rows)] = heading
            row = _Row(command)
            row.clicked.connect(lambda r=row: self._choose(r))
            self._rows.append(row)
            self._list.addWidget(row)
        self._list.addStretch(1)
        self._fit_list()
        self.empty.setVisible(not ranked)
        self._select(0)

    def _fit_list(self) -> None:
        """As tall as the results, up to a cap that always ends on a whole row."""
        height = 0
        last_heading = 0
        for i in range(self._list.count()):
            widget = self._list.itemAt(i).widget()  # type: ignore[union-attr]
            if widget is None:
                continue
            step = widget.sizeHint().height()
            if height + step > MAX_LIST_HEIGHT:
                break
            height += step
            last_heading = 0 if isinstance(widget, _Row) else step
        height -= last_heading  # never end the visible list on a lone group heading
        self._scroll.setFixedHeight(height)
        self._scroll.setVisible(height > 0)

    def _choose(self, row: _Row) -> None:
        self._select(self._rows.index(row))
        self.run_selected()

    def _select(self, index: int) -> None:
        if not self._rows:
            return
        self._index = index % len(self._rows)
        for i, row in enumerate(self._rows):
            row.set_selected(i == self._index)
        self._reveal(self._rows[self._index])

    def _heading_for(self, row: _Row) -> QLabel | None:
        """The group heading above ``row`` when it is the first row of its group."""
        return self._headings.get(self._rows.index(row))

    def _reveal(self, row: _Row) -> None:
        """Scroll just enough to show the selected row, and its heading with the
        first row of a group, so the list never ends on a heading cut from its rows."""
        self._list.activate()
        heading = self._heading_for(row)
        top = (heading or row).y()
        bottom = row.y() + row.height()
        bar = self._scroll.verticalScrollBar()
        visible = self._scroll.viewport().height()
        if top < bar.value():
            bar.setValue(top)
        elif bottom > bar.value() + visible:
            bar.setValue(bottom - visible)

    def eventFilter(self, watched: object, event: object) -> bool:  # noqa: N802 - Qt override
        if (
            watched is self.search
            and isinstance(event, QEvent)
            and event.type() == QEvent.Type.KeyPress
        ):
            return self._handle_key(event)  # type: ignore[arg-type]
        return super().eventFilter(watched, event)  # type: ignore[arg-type]

    def _handle_key(self, event: QKeyEvent) -> bool:
        key = event.key()
        if key == Qt.Key.Key_Down:
            self._select(self._index + 1)
            return True
        if key == Qt.Key.Key_Up:
            self._select(self._index - 1)
            return True
        if key in {Qt.Key.Key_Return, Qt.Key.Key_Enter}:
            self.run_selected()
            return True
        if key == Qt.Key.Key_Escape:
            self.reject()
            return True
        return False

    def showEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        parent = self.parentWidget()
        window = parent.window() if parent is not None else None
        if window is not None and window.isVisible():
            self._scrim = _Scrim(window)
            self._scrim.fade(True)
            self.adjustSize()
            geometry = window.geometry()
            self.move(geometry.center().x() - self.width() // 2, geometry.top() + 72)
        self.search.setFocus()
        super().showEvent(event)  # type: ignore[arg-type]

    def done(self, result: int) -> None:
        if self._scrim is not None:
            self._scrim.hide()
            self._scrim.deleteLater()
            self._scrim = None
        super().done(result)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        p = current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        m = self.MARGIN
        card = QRectF(self.rect()).adjusted(m, m, -m, -m)
        painter.setPen(Qt.PenStyle.NoPen)
        for i in range(6, 0, -1):
            shadow = QColor(0, 0, 0)
            shadow.setAlphaF(0.035 * (7 - i) / 6)
            painter.setBrush(shadow)
            spread = i * 3
            painter.drawRoundedRect(
                card.adjusted(-spread / 2, 0, spread / 2, spread), RADIUS.xl + spread / 2, RADIUS.xl
            )
        painter.setBrush(QColor(p.elevated))
        painter.setPen(QColor(p.border))
        painter.drawRoundedRect(card, RADIUS.xl, RADIUS.xl)
