"""First-run setup in under two minutes: mic, models, calibration, first deck."""

from __future__ import annotations

import logging
import threading
from itertools import pairwise
from typing import TYPE_CHECKING, Final

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from throughline.audio.capture import MicrophoneSource, list_input_devices
from throughline.branding import APP_NAME
from throughline.errors import AudioDeviceError, ThroughlineError
from throughline.services.calibration import (
    CALIBRATION_SECONDS,
    PASSAGE,
    CalibrationResult,
    calibrate,
    passage_deck,
)
from throughline.services.factory import PipelineBuilder, required_models
from throughline.stt.endpointing import SAMPLE_RATE
from throughline.ui.assets import display_font, ui_font
from throughline.ui.kit.buttons import Button
from throughline.ui.kit.inputs import Select
from throughline.ui.kit.meters import MicVisualizer
from throughline.ui.kit.surfaces import Card, IconTile, ProgressBar, StatusBadge
from throughline.ui.kit.text import label
from throughline.ui.motion import curve, reduced_motion
from throughline.ui.session_controller import microphone_index
from throughline.ui.shell import AnimatedStack, paint_frost
from throughline.ui.theme import current, manager
from throughline.ui.tokens import LINE, MOTION, SPACE, TYPE, Easing

if TYPE_CHECKING:
    import numpy.typing as npt
    from PySide6.QtGui import QCloseEvent, QPaintEvent

    from throughline.paths import AppPaths
    from throughline.settings.model import Settings

logger = logging.getLogger(__name__)

POLL_MS: Final = 50
QUIET_LEVEL: Final = 0.12
STEPS: Final = ("Welcome", "Microphone", "Models", "Your voice", "Ready")


class StepIndicator(QWidget):
    """Numbered steps joined by a line: done steps show a check, the current one glows."""

    def __init__(self, steps: tuple[str, ...], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._steps = steps
        self._index = 0
        self.setFixedHeight(44)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        manager().changed.connect(self.update)

    def index(self) -> int:
        return self._index

    def set_index(self, index: int) -> None:
        self._index = index
        self.setAccessibleName(f"Step {index + 1} of {len(self._steps)}: {self._steps[index]}")
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        p = current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        count = len(self._steps)
        slot = self.width() / count
        r = 9.0
        y = 12.0
        for i in range(count - 1):
            x1, x2 = slot * (i + 0.5) + r + 4, slot * (i + 1.5) - r - 4
            color = QColor(p.accent if i < self._index else p.border_strong)
            painter.setPen(QPen(color, 1.5))
            painter.drawLine(QPointF(x1, y), QPointF(x2, y))
        font = ui_font(TYPE.caption, QFont.Weight.Medium)
        for i, name in enumerate(self._steps):
            cx = slot * (i + 0.5)
            done, active = i < self._index, i == self._index
            painter.setPen(Qt.PenStyle.NoPen)
            if active:
                halo = QColor(p.accent)
                halo.setAlphaF(0.18)
                painter.setBrush(halo)
                painter.drawEllipse(QPointF(cx, y), r + 4, r + 4)
            painter.setBrush(QColor(p.accent if done or active else p.surface))
            painter.setPen(
                Qt.PenStyle.NoPen if done or active else QPen(QColor(p.border_strong), 1.5)
            )
            painter.drawEllipse(QPointF(cx, y), r, r)
            if done:
                path = QPainterPath(QPointF(cx - 4, y))
                path.lineTo(cx - 1, y + 3)
                path.lineTo(cx + 4.5, y - 3)
                painter.setPen(
                    QPen(QColor(p.on_accent), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
                )
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawPath(path)
            else:
                painter.setFont(ui_font(11, QFont.Weight.DemiBold, tabular=True))
                painter.setPen(QColor(p.on_accent if active else p.text_muted))
                painter.drawText(
                    QRectF(cx - r, y - r, 2 * r, 2 * r), Qt.AlignmentFlag.AlignCenter, str(i + 1)
                )
            painter.setFont(font)
            painter.setPen(QColor(p.text if active else p.text_secondary if done else p.text_muted))
            painter.drawText(
                QRectF(cx - slot / 2, y + r + 6, slot, 16), Qt.AlignmentFlag.AlignHCenter, name
            )


class SuccessMark(QWidget):
    """A teal circle whose check mark draws itself in, for the last step."""

    def __init__(self, size: int = 72, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._progress = 1.0
        self.setFixedSize(size, size)
        self._animation = QVariantAnimation(self)
        self._animation.setDuration(MOTION.count_up)
        self._animation.setEasingCurve(curve(Easing.STANDARD))
        self._animation.setStartValue(0.0)
        self._animation.setEndValue(1.0)
        self._animation.valueChanged.connect(self._on_value)
        self.setAccessibleName("Done")
        manager().changed.connect(self.update)

    def play(self) -> None:
        if reduced_motion():
            self._on_value(1.0)
            return
        self._animation.stop()
        self._animation.start()

    def progress(self) -> float:
        return self._progress

    def _on_value(self, value: object) -> None:
        self._progress = float(value)  # type: ignore[arg-type]
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        p = current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        size = self.width()
        grow = min(1.0, self._progress * 1.6)
        halo = QColor(p.accent)
        halo.setAlphaF(0.16)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(QPointF(size / 2, size / 2), size / 2 * grow, size / 2 * grow)
        painter.setBrush(QColor(p.accent))
        inner = size * 0.36 * grow
        painter.drawEllipse(QPointF(size / 2, size / 2), inner, inner)
        check = max(0.0, (self._progress - 0.35) / 0.65)
        if check <= 0:
            return
        s = size / 72
        points = [QPointF(25 * s, 37 * s), QPointF(32 * s, 44 * s), QPointF(47 * s, 29 * s)]
        lengths = [10.0, 21.0]
        total = sum(lengths) * check
        path = QPainterPath(points[0])
        for (start, end), length in zip(pairwise(points), lengths, strict=True):
            if total <= 0:
                break
            t = min(1.0, total / length)
            path.lineTo(start + (end - start) * t)
            total -= length
        pen = QPen(
            QColor(p.on_accent),
            3.2 * s,
            Qt.PenStyle.SolidLine,
            Qt.PenCapStyle.RoundCap,
            Qt.PenJoinStyle.RoundJoin,
        )
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(self.width(), self.height())


def _row(*widgets: QWidget | None, spacing: int = SPACE.sm) -> QHBoxLayout:
    """Widgets left to right; ``None`` is a stretch."""
    row = QHBoxLayout()
    row.setSpacing(spacing)
    for widget in widgets:
        if widget is None:
            row.addStretch(1)
        else:
            row.addWidget(widget)
    return row


FOOTER_BLEED: Final = SPACE.xl
"""Room outside the content edge that footer buttons may reach into."""


def _flush_inset(widget: QWidget | None) -> int:
    """How far a footer button reaches past the content edge to sit flush with it:
    a ghost button's label, which has no visible box, lines up with the text
    above; a filled button's box lines up with the cards."""
    if not isinstance(widget, Button):
        return 0
    return widget.text_inset if widget.variant == "ghost" else widget.edge_inset


def _title(text: str, px: int = TYPE.title + 12) -> QLabel:
    title = QLabel(text)
    title.setFont(display_font(px))
    title.setWordWrap(True)
    return title


class Onboarding(QDialog):
    """Returns updated settings via ``result_settings()``; ``wants_sample`` says
    whether the user chose to try the sample deck at the end."""

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        paint_frost(painter, QRectF(self.rect()))

    _download_progress = Signal(str, float, str)
    _download_done = Signal(str)
    _calibration_done = Signal(object)

    def __init__(self, settings: Settings, paths: AppPaths, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Welcome to {APP_NAME}")
        self.setMinimumSize(720, 560)
        self._settings = settings
        self._paths = paths
        self._source: MicrophoneSource | None = None
        self._recording: list[npt.NDArray[np.float32]] | None = None
        self._recorded_samples = 0
        self.wants_sample = False
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._poll_microphone)
        self._pages = AnimatedStack()
        for build in (
            self._build_welcome,
            self._build_microphone,
            self._build_models,
            self._build_calibration,
            self._build_done,
        ):
            self._pages.addWidget(build())
        layout = QVBoxLayout(self)
        # Pages add FOOTER_BLEED back on their own, so footer buttons can reach out.
        side = SPACE.xxl - FOOTER_BLEED
        layout.setContentsMargins(side, SPACE.xl, side, SPACE.xl)
        layout.setSpacing(SPACE.xl)
        self.steps = StepIndicator(STEPS)
        self.steps.set_index(0)
        steps_row = QHBoxLayout()
        steps_row.setContentsMargins(FOOTER_BLEED, 0, FOOTER_BLEED, 0)
        steps_row.addWidget(self.steps)
        layout.addLayout(steps_row)
        layout.addWidget(self._pages, 1)
        self._download_progress.connect(self._on_download_progress)
        self._download_done.connect(self._on_download_done)
        self._calibration_done.connect(self._on_calibration_done)

    # ------------------------------------------------------------------ pages

    @staticmethod
    def _page(*parts: QWidget | QHBoxLayout, footer: QHBoxLayout | None = None) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, SPACE.sm, 0, 0)
        outer.setSpacing(SPACE.lg)
        layout = QVBoxLayout()
        layout.setContentsMargins(FOOTER_BLEED, 0, FOOTER_BLEED, 0)
        layout.setSpacing(SPACE.lg)
        outer.addLayout(layout, 1)
        for part in parts:
            if isinstance(part, QHBoxLayout):
                layout.addLayout(part)
            else:
                layout.addWidget(part)
        layout.addStretch(1)
        if footer is not None:
            ends = [footer.itemAt(i).widget() for i in (0, footer.count() - 1)]  # type: ignore[union-attr]
            footer.setContentsMargins(
                max(0, FOOTER_BLEED - _flush_inset(ends[0])),
                0,
                max(0, FOOTER_BLEED - _flush_inset(ends[1])),
                0,
            )
            outer.addLayout(footer)
        return page

    def _go(self, index: int) -> None:
        before = self._pages.currentIndex()
        page = self._pages.widget(index)
        if page is not None:
            self._pages.show_page(page, 1 if index >= before else -1)
        self.steps.set_index(index)
        if index != 1:
            # Leaving the mic check, or skipping calibration: release the microphone.
            self._recording = None
            self._close_microphone()
        if index == 1:
            self._open_microphone()
        elif index == 2:
            self._refresh_models()
        elif index == len(STEPS) - 1:
            self._success.play()

    def _build_welcome(self) -> QWidget:
        features = QVBoxLayout()
        features.setSpacing(SPACE.lg)
        for icon, title, body in (
            ("audio-lines", "Follows your words", "Paraphrase freely. It keeps your place anyway."),
            ("flag", "Catches what you skip", "A quiet amber nudge, never an alarm."),
            (
                "shield-check",
                "Private by design",
                "Your voice is transcribed here and never uploaded.",
            ),
        ):
            row = QHBoxLayout()
            row.setSpacing(SPACE.md)
            row.addWidget(IconTile(icon, "accent", 36), 0, Qt.AlignmentFlag.AlignTop)
            text = QVBoxLayout()
            text.setSpacing(2)
            text.addWidget(label(title, "strong"))
            text.addWidget(label(body, "secondary", wrap=True))
            row.addLayout(text, 1)
            features.addLayout(row)
        card = Card(padding=SPACE.xl)
        card.body.addLayout(features)
        return self._page(
            _title(f"Welcome to {APP_NAME}", TYPE.display),
            label(
                "Throughline listens while you present and keeps your place in your script: "
                "what you're on, what's next, and anything you skipped.",
                "body",
                wrap=True,
            ),
            card,
            footer=_row(
                label("Setup takes about two minutes.", "caption"),
                None,
                Button("Get started", lambda: self._go(1), variant="primary"),
            ),
        )

    def _build_microphone(self) -> QWidget:
        self._device = Select()
        self._device.addItem("System default", None)
        try:
            for device in list_input_devices():
                self._device.addItem(device.name, device.name)
        except AudioDeviceError as exc:
            logger.info("No input devices: %s", exc)
        self._device.setCurrentIndex(
            max(self._device.findData(self._settings.speech.microphone), 0)
        )
        self._device.currentIndexChanged.connect(self._open_microphone)
        self._meter = MicVisualizer(44, height=72)
        self._mic_status = StatusBadge("Say something", "neutral")
        self._mic_next = Button("Sounds good", lambda: self._go(2), variant="primary")
        card = Card(padding=SPACE.xl, spacing=SPACE.lg)
        card.body.addLayout(_row(label("Microphone", "strong"), None, self._device))
        card.body.addWidget(self._meter)
        card.body.addLayout(_row(self._mic_status, None))
        return self._page(
            _title("Check your microphone"),
            label(
                "Your computer may ask to use the microphone. Choose Allow: Throughline needs "
                "it to follow along. Then say a few words and watch the bars move.",
                "secondary",
                wrap=True,
            ),
            card,
            footer=_row(Button("Back", lambda: self._go(0), variant="ghost"), None, self._mic_next),
        )

    def _build_models(self) -> QWidget:
        specs = required_models(self._settings)
        total = sum(spec.approx_download_mb for spec in specs)
        self._models_text = label(
            f"Two small models, about {total} MB in total. They download once, and then "
            "everything works offline.",
            "secondary",
            wrap=True,
        )
        card = Card(padding=SPACE.xl, spacing=SPACE.md)
        for spec in specs:
            row = QHBoxLayout()
            row.setSpacing(SPACE.md)
            row.addWidget(IconTile("download", "accent", 32))
            row.addWidget(label(spec.label, "strong"), 1)
            size = label(f"{spec.approx_download_mb} MB", "secondary")
            size.setFont(ui_font(TYPE.small, tabular=True))
            row.addWidget(size)
            card.body.addLayout(row)
        card.body.addSpacing(SPACE.sm)
        self._models_bar = ProgressBar(height=6)
        self._models_bar.set_value(0.0)
        self._models_bar.setAccessibleName("Download progress")
        card.body.addWidget(self._models_bar)
        self._models_status = label("", "caption", wrap=True)
        card.body.addWidget(self._models_status)
        self._models_button = Button(
            "Download", self._start_download, variant="primary", icon="download"
        )
        self._models_next = Button("Continue", lambda: self._go(3), variant="primary")
        return self._page(
            _title("Download the speech models"),
            self._models_text,
            card,
            footer=_row(
                Button("Back", lambda: self._go(1), variant="ghost"),
                None,
                self._models_button,
                self._models_next,
            ),
        )

    def _build_calibration(self) -> QWidget:
        passage = "\n".join(PASSAGE)
        self._calibration_text = QLabel(passage)
        self._calibration_text.setFont(ui_font(TYPE.title, QFont.Weight.Medium))
        self._calibration_text.setWordWrap(True)
        self._calibration_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._calibration_text.setContentsMargins(0, 0, 0, round(TYPE.title * (LINE.script - 1)))
        self._calibration_meter = MicVisualizer(44, height=48)
        self._calibration_status = label(
            f"Press Start and read the lines above at your normal pace. It takes about "
            f"{CALIBRATION_SECONDS:.0f} seconds.",
            "secondary",
            wrap=True,
        )
        self._calibration_bar = ProgressBar(height=4)
        self._calibration_bar.set_value(0.0)
        self._calibration_button = Button(
            "Start", self._start_recording, variant="primary", icon="mic"
        )
        skip = Button("Skip for now", lambda: self._go(4), variant="ghost")
        self._calibration_next = Button("Continue", lambda: self._go(4), variant="primary")
        self._calibration_next.setVisible(False)
        card = Card(padding=SPACE.xl, spacing=SPACE.lg)
        card.body.addWidget(self._calibration_text)
        card.body.addWidget(self._calibration_meter)
        card.body.addWidget(self._calibration_bar)
        return self._page(
            _title("Tune to your voice"),
            label(
                "Reading a short passage helps Throughline judge how closely you usually "
                "match a script.",
                "secondary",
                wrap=True,
            ),
            card,
            self._calibration_status,
            footer=_row(skip, None, self._calibration_button, self._calibration_next),
        )

    def _build_done(self) -> QWidget:
        self._success = SuccessMark(80)
        head = QVBoxLayout()
        head.setSpacing(SPACE.lg)
        head.addSpacing(SPACE.xl)
        head.addWidget(self._success, 0, Qt.AlignmentFlag.AlignHCenter)
        title = _title("You're ready.", TYPE.display)
        title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        head.addWidget(title)
        body = label(
            "Open a PowerPoint, PDF, Word document or text script, or rehearse the sample "
            "deck to see how it works. Rehearsals end with a report on what landed.",
            "secondary",
            wrap=True,
        )
        body.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        body.setMaximumWidth(460)  # a comfortable measure, centred under the title
        line = QHBoxLayout()
        line.addStretch(1)
        line.addWidget(body)
        line.addStretch(1)
        head.addLayout(line)
        holder = QWidget()
        holder.setLayout(head)
        return self._page(
            holder,
            _row(
                None,
                Button("Open my own deck", self._finish, size="lg", icon="folder-open"),
                Button(
                    "Try the sample deck", self._finish_with_sample, variant="primary", size="lg"
                ),
                None,
            ),
        )

    # ------------------------------------------------------------------ microphone

    def _open_microphone(self) -> None:
        self._close_microphone()
        name = self._device.currentData()
        self._settings = self._settings.model_copy(
            update={"speech": self._settings.speech.model_copy(update={"microphone": name})}
        )
        try:
            self._source = MicrophoneSource(microphone_index(name))
            self._source.start()
        except AudioDeviceError as exc:
            self._source = None
            self._mic_status.set_text("Microphone unavailable", "attention")
            self._mic_status.setToolTip(exc.user_text())
            return
        self._mic_status.set_text("Say something", "neutral")
        self._timer.start()

    def _close_microphone(self) -> None:
        self._timer.stop()
        if self._source is not None:
            self._source.stop()
            self._source = None

    def _poll_microphone(self) -> None:
        if self._source is None:
            return
        frames: list[npt.NDArray[np.float32]] = []
        while (frame := self._source.read_frame(0.0)) is not None:
            frames.append(frame)
        if not frames:
            return
        block = np.concatenate(frames)
        rms = float(np.sqrt(np.mean(np.square(block))))
        self._meter.set_rms(rms)
        self._calibration_meter.set_rms(rms)
        if self._pages.currentIndex() == 1 and self._meter.level > QUIET_LEVEL:
            self._mic_status.set_text("We can hear you", "success")
        if self._recording is not None:
            self._recording.append(block)
            self._recorded_samples += len(block)
            self._calibration_bar.set_value(
                min(1.0, self._recorded_samples / (CALIBRATION_SECONDS * SAMPLE_RATE))
            )
            if self._recorded_samples >= CALIBRATION_SECONDS * SAMPLE_RATE:
                self._stop_recording()

    # ------------------------------------------------------------------ models

    def _refresh_models(self) -> None:
        self._close_microphone()
        missing = PipelineBuilder(self._settings, self._paths).missing_models()
        ready = not missing
        self._models_button.setVisible(not ready)
        self._models_next.setVisible(ready)
        self._models_bar.set_value(1.0 if ready else 0.0)
        self._models_status.setText("Already downloaded. You're all set." if ready else "")

    def _start_download(self) -> None:
        self._models_button.setEnabled(False)
        self._models_status.setText("Starting download…")
        builder = PipelineBuilder(self._settings, self._paths)

        def work() -> None:
            try:
                for spec in builder.missing_models():
                    label_text = spec.label

                    def progress(fraction: float, detail: str, name: str = label_text) -> None:
                        self._download_progress.emit(name, fraction, detail)

                    builder.store.ensure(spec, progress)
            except ThroughlineError as exc:
                self._download_done.emit(exc.user_text())
                return
            self._download_done.emit("")

        threading.Thread(target=work, name="download-models", daemon=True).start()

    def _on_download_progress(self, model: str, fraction: float, detail: str) -> None:
        self._models_bar.set_value(None if fraction < 0 else fraction)
        self._models_status.setText(f"{model} · {detail}")

    def _on_download_done(self, error: str) -> None:
        self._models_button.setEnabled(True)
        if error:
            self._models_status.setText(error)
            self._models_button.setText("Try again")
            return
        self._models_bar.set_value(1.0)
        self._models_status.setText("Downloaded. Throughline now works offline.")
        self._models_button.setVisible(False)
        self._models_next.setVisible(True)

    # ------------------------------------------------------------------ calibration

    def _start_recording(self) -> None:
        self._open_microphone()
        if self._source is None:
            self._calibration_status.setText(
                "The microphone isn't available. You can skip this step."
            )
            return
        self._recording = []
        self._recorded_samples = 0
        self._calibration_button.setEnabled(False)
        self._calibration_status.setText("Listening… read the lines above.")

    def _stop_recording(self) -> None:
        recording = self._recording or []
        self._recording = None
        self._close_microphone()
        self._calibration_status.setText("Analysing…")
        audio = np.concatenate(recording) if recording else np.zeros(0, dtype=np.float32)
        builder = PipelineBuilder(self._settings, self._paths)

        def work() -> None:
            try:
                deck = passage_deck()
                pipeline = builder.build(deck)
                text = pipeline.recognizer.transcribe(audio).text
                best = [0.0] * len(deck.points)
                for fragment in pipeline.matcher.score_transcript(text):
                    for i, score in enumerate(fragment.scores):
                        best[i] = max(best[i], float(score))
                self._calibration_done.emit(calibrate(audio, best))
            except ThroughlineError as exc:
                self._calibration_done.emit(exc.user_text())
            except Exception:
                logger.exception("Calibration didn't finish")
                self._calibration_done.emit("Calibration didn't work this time. You can skip it.")

        threading.Thread(target=work, name="calibrate", daemon=True).start()

    def _on_calibration_done(self, result: CalibrationResult | str) -> None:
        self._calibration_button.setEnabled(True)
        self._calibration_button.setText("Try again")
        if isinstance(result, str):
            self._calibration_status.setText(result)
            return
        self._calibration_status.setText(result.advice())
        if result.sentences_heard:
            tracking = self._settings.tracking.model_copy(
                update={"calibration_offset": result.offset}
            )
            self._settings = self._settings.model_copy(update={"tracking": tracking})
            self._calibration_next.setVisible(True)

    # ------------------------------------------------------------------ finish

    def _finish(self) -> None:
        self._settings = self._settings.model_copy(update={"onboarding_complete": True})
        self.accept()

    def _finish_with_sample(self) -> None:
        self.wants_sample = True
        self._finish()

    def result_settings(self) -> Settings:
        return self._settings

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        self._close_microphone()
        super().closeEvent(event)

    def done(self, result: int) -> None:
        self._close_microphone()
        super().done(result)
