"""The pages around a session: getting ready, and the live control room."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from throughline.ui.assets import display_font
from throughline.ui.components import label
from throughline.ui.kit.buttons import Button, IconButton, Keycaps
from throughline.ui.kit.meters import BreathingDot, MicVisualizer
from throughline.ui.kit.surfaces import (
    Card,
    IconTile,
    ProgressBar,
    ScrollPage,
    Skeleton,
)
from throughline.ui.shell import PageHeader
from throughline.ui.tokens import SPACE, TYPE

if TYPE_CHECKING:
    from throughline.settings.model import HotkeySettings


DOWNLOAD_NOTE = (
    "The first run downloads two small models, about 275 MB. After that, Throughline works offline."
)


QUIET_WARNING_MS: Final = 8000
"""Silence before suggesting a microphone problem; speakers pause between points."""


class PreparingPage(ScrollPage):
    """Loading models before a session, with a download bar and an error state."""

    retry_requested = Signal()
    back_requested = Signal()

    def __init__(self) -> None:
        super().__init__(560)
        self.body.addStretch(1)
        self.card = Card(padding=SPACE.xxl, spacing=SPACE.md)
        head = QHBoxLayout()
        head.setSpacing(SPACE.lg)
        self.icon = IconTile("download", "accent", 44)
        head.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(SPACE.xs)
        self.title = QLabel("Getting ready")
        self.title.setFont(display_font(TYPE.title + 8))
        text.addWidget(self.title)
        self.detail = label(DOWNLOAD_NOTE, "secondary", wrap=True)
        text.addWidget(self.detail)
        head.addLayout(text, 1)
        self.card.body.addLayout(head)
        self.card.body.addSpacing(SPACE.sm)
        self.bar = ProgressBar(height=6)
        self.card.body.addWidget(self.bar)
        self.step = label("", "caption", wrap=True)
        self.card.body.addWidget(self.step)
        self.preview = QWidget()
        preview = QVBoxLayout(self.preview)
        preview.setContentsMargins(0, SPACE.md, 0, 0)
        preview.setSpacing(SPACE.sm)
        for width in (1.0, 0.82, 0.6):
            row = QHBoxLayout()
            row.addWidget(Skeleton(12), round(width * 100))
            row.addStretch(round((1 - width) * 100) or 0)
            preview.addLayout(row)
        self.card.body.addWidget(self.preview)
        buttons = QHBoxLayout()
        buttons.setSpacing(SPACE.sm)
        buttons.addStretch(1)
        self.back = Button("Back to script", self.back_requested.emit)
        self.retry = Button(
            "Try again", self.retry_requested.emit, variant="primary", icon="rotate-ccw"
        )
        buttons.addWidget(self.back)
        buttons.addWidget(self.retry)
        self.card.body.addSpacing(SPACE.sm)
        self.card.body.addLayout(buttons)
        self.body.addWidget(self.card)
        self.body.addStretch(2)
        self.show_loading("Loading the speech model")

    def show_loading(self, step: str) -> None:
        self.icon.set_icon("download", "accent")
        self.title.setText("Getting ready")
        self.detail.setText(DOWNLOAD_NOTE)
        self.bar.setVisible(True)
        self.step.setVisible(True)
        self.bar.set_value(None)
        self.bar.set_tone("accent")
        self.step.setText(step)
        self.step.setProperty("tone", "")
        self.preview.setVisible(True)
        self.retry.setVisible(False)

    def show_progress(self, model: str, fraction: float, detail: str) -> None:
        self.bar.set_value(None if fraction < 0 else fraction)
        self.step.setText(f"Downloading the {model.lower()} model · {detail}")

    def show_error(self, title: str, message: str) -> None:
        self.icon.set_icon("circle-alert", "attention")
        self.title.setText(title)
        self.detail.setText(message)
        self.bar.setVisible(False)
        self.step.setVisible(False)
        self.preview.setVisible(False)
        self.retry.setVisible(True)


class _ShortcutRow(QWidget):
    def __init__(self, text: str, shortcut: str) -> None:
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, SPACE.xs, 0, SPACE.xs)
        row.setSpacing(SPACE.md)
        row.addWidget(label(text, "secondary"), 1)
        self.keys = Keycaps(shortcut)
        row.addWidget(self.keys)


class LivePage(ScrollPage):
    """What the main window shows while you present: status, mic, controls, keys."""

    previous_requested = Signal()
    next_requested = Signal()
    pause_requested = Signal()
    overlay_requested = Signal()
    finish_requested = Signal()

    def __init__(self, hotkeys: HotkeySettings) -> None:
        super().__init__(760)
        self.header = PageHeader("", eyebrow="Rehearsal", title_px=TYPE.title + 12)
        self.body.addWidget(self.header)
        status_card = Card(padding=SPACE.xxl, spacing=SPACE.lg)
        top = QHBoxLayout()
        top.setSpacing(SPACE.md)
        self.dot = BreathingDot("listening", size=22)
        top.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignVCenter)
        self.status = QLabel("Listening")
        self.status.setFont(display_font(TYPE.title + 10))
        top.addWidget(self.status, 1)
        status_card.body.addLayout(top)
        self.hint = label("Start presenting whenever you're ready.", "secondary", wrap=True)
        status_card.body.addWidget(self.hint)
        self.meter = MicVisualizer(48, height=56)
        status_card.body.addWidget(self.meter)
        self.quiet = label(
            "We can't hear much. Move closer to the microphone, or pick another input in Settings.",
            "attention",
            wrap=True,
        )
        self.quiet.setProperty("tone", "attention")
        self.quiet.setVisible(False)
        self._quiet_timer = QTimer(self)
        self._quiet_timer.setSingleShot(True)
        self._quiet_timer.setInterval(QUIET_WARNING_MS)
        self._quiet_timer.timeout.connect(lambda: self.quiet.setVisible(True))
        status_card.body.addWidget(self.quiet)

        slide_row = QHBoxLayout()
        slide_row.setSpacing(SPACE.sm)
        self.previous = IconButton(
            "chevron-left", self.previous_requested.emit, tooltip="Previous slide"
        )
        self.next = IconButton("chevron-right", self.next_requested.emit, tooltip="Next slide")
        self.slide = label("Slide 1", "strong")
        slide_row.addWidget(self.previous)
        slide_row.addWidget(self.slide, 1)
        slide_row.addWidget(self.next)
        status_card.body.addLayout(slide_row)
        self.body.addWidget(status_card)

        actions = QHBoxLayout()
        actions.setSpacing(SPACE.sm)
        self.pause = Button("Pause listening", self.pause_requested.emit, icon="pause")
        self.overlay = Button("Show or hide the overlay", self.overlay_requested.emit, icon="eye")
        self.finish = Button(
            "Finish and see report", self.finish_requested.emit, variant="primary", icon="flag"
        )
        actions.addWidget(self.pause)
        actions.addWidget(self.overlay)
        actions.addStretch(1)
        actions.addWidget(self.finish)
        self.body.addLayout(actions)

        self.error = label("", "attention", wrap=True)
        self.error.setProperty("tone", "attention")
        self.error.setVisible(False)
        self.body.addWidget(self.error)

        self.body.addWidget(self._build_shortcuts(hotkeys))
        self.body.addStretch(1)

    def _build_shortcuts(self, hotkeys: HotkeySettings) -> Card:
        keys_card = Card(padding=SPACE.xl, spacing=SPACE.xs)
        keys_card.body.addWidget(label("Shortcuts while your slides have focus", "strong"))
        keys_card.body.addSpacing(SPACE.xs)
        grid = QGridLayout()
        grid.setHorizontalSpacing(SPACE.xxl)
        grid.setVerticalSpacing(0)
        self._shortcuts: dict[str, _ShortcutRow] = {}
        for i, (key, text) in enumerate(
            (
                ("next_slide", "Next slide"),
                ("previous_slide", "Previous slide"),
                ("pause_listening", "Pause or resume"),
                ("toggle_overlay", "Show or hide the overlay"),
                ("skip_point", "Skip a point on purpose"),
            )
        ):
            row = _ShortcutRow(text, getattr(hotkeys, key))
            self._shortcuts[key] = row
            grid.addWidget(row, i // 2, i % 2)
        keys_card.body.addLayout(grid)
        keys_card.body.addSpacing(SPACE.sm)
        keys_card.body.addWidget(
            label(
                "Throughline also follows PowerPoint and Keynote slideshows on its own.",
                "caption",
                wrap=True,
            )
        )
        return keys_card

    def set_hotkeys(self, hotkeys: HotkeySettings) -> None:
        for key, row in self._shortcuts.items():
            row.keys.set_shortcut(getattr(hotkeys, key))

    def set_mode(self, *, rehearsal: bool, deck_title: str) -> None:
        self.header.set_eyebrow("Rehearsal" if rehearsal else "Live session")
        self.header.set_title(deck_title)

    def set_starting(self) -> None:
        """The session has begun but the microphone isn't open yet."""
        self.dot.set_state("idle")
        self._clear_quiet_warning()
        self.meter.set_active(False)
        self.status.setText("Getting ready…")
        self.hint.setText("Opening the microphone. Wait for “Listening” before you speak.")
        self.pause.setEnabled(False)

    def set_listening(self) -> None:
        self.pause.setEnabled(True)
        self.dot.set_state("listening")
        self.meter.set_active(True)
        self.status.setText("Listening")
        self.hint.setText("Throughline is following along. Speak naturally.")
        self.pause.setText("Pause listening")
        self.pause.set_icon("pause")

    def set_paused(self) -> None:
        self.dot.set_state("paused")
        self._clear_quiet_warning()
        self.meter.set_active(False)
        self.status.setText("Paused")
        self.hint.setText("Throughline isn't listening. Resume when you're ready.")
        self.pause.setText("Resume listening")
        self.pause.set_icon("play")

    def set_finishing(self, text: str = "Building your report…") -> None:
        self.dot.set_state("idle")
        self._clear_quiet_warning()
        self.meter.set_active(False)
        self.status.setText("Wrapping up")
        self.hint.setText(text)

    def set_level(self, rms: float) -> None:
        self.meter.set_rms(rms)
        self.dot.set_level(self.meter.display_level)
        if self.dot.state() != "listening" or not self.meter.is_quiet():
            self._clear_quiet_warning()
        elif self.quiet.isHidden() and not self._quiet_timer.isActive():
            self._quiet_timer.start()

    def _clear_quiet_warning(self) -> None:
        self._quiet_timer.stop()
        self.quiet.setVisible(False)

    def set_slide(self, number: int, total: int, title: str) -> None:
        text = f"Slide {number} of {total}"
        self.slide.setText(f"{text} · {title}" if title else text)
        self.previous.setEnabled(number > 1)
        self.next.setEnabled(number < total)

    def show_error(self, text: str) -> None:
        self.error.setText(text)
        self.error.setVisible(bool(text))

    def add_notice(self, text: str) -> None:
        """Add a message below any already shown, once."""
        shown = [part for part in self.error.text().split("\n\n") if part]
        if text not in shown:
            self.show_error("\n\n".join([*shown, text]))
