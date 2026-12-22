"""Glue between the UI and one live session: prepare, run, stop, report."""

from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QRect, QTimer, Signal

from throughline.audio.capture import MicrophoneSource, list_input_devices
from throughline.domain.analytics import build_report
from throughline.domain.events import AudioLevel, Event, SessionEnded, SlideChangeSource
from throughline.errors import AudioDeviceError, ThroughlineError
from throughline.services.event_bus import EventBus
from throughline.services.factory import PipelineBuilder, create_engine
from throughline.services.hotkeys import GlobalHotkeys, HotkeyActions
from throughline.settings.model import Mode, OverlaySettings
from throughline.slides.sync import SlideSync, automation_denied_text, default_probe
from throughline.ui.bridge import EventBridge
from throughline.ui.overlay import OverlayOptions, OverlayWindow
from throughline.ui.overlay_model import initial_state, reduce

if TYPE_CHECKING:
    from throughline.domain.analytics import SessionReport
    from throughline.domain.model import Deck
    from throughline.paths import AppPaths
    from throughline.services.engine import SessionEngine
    from throughline.services.factory import Pipeline
    from throughline.settings.model import Settings
    from throughline.settings.store import SettingsStore

logger = logging.getLogger(__name__)


def microphone_index(name: str | None) -> int | None:
    """Index of the saved microphone, or ``None`` for the system default."""
    if not name:
        return None
    try:
        devices = list_input_devices()
    except AudioDeviceError:
        return None  # the engine reports the real problem when it opens the mic
    for device in devices:
        if device.name == name:
            return device.index
    logger.info("Saved microphone %r not found; using the default", name)
    return None


class SessionController(QObject):
    """Owns the engine, overlay, slide sync and hotkeys for one session."""

    progress = Signal(str, float, str)
    """(model label, fraction 0..1 or -1, detail) while preparing."""
    ready = Signal()
    failed = Signal(str)
    engine_event = Signal(object)
    finished = Signal(object)
    notice = Signal(str)
    """Something the presenter should know mid-session (sent from any thread)."""
    """The ``SessionReport`` once the session has stopped."""
    settings_changed = Signal(object)
    """The session saved new settings (e.g. the overlay was moved)."""
    _prepared = Signal(object)
    _toggle_overlay_requested = Signal()

    def __init__(
        self,
        deck: Deck,
        settings: Settings,
        store: SettingsStore,
        paths: AppPaths,
        *,
        reduced_motion: bool,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._deck = deck
        self._settings = settings
        self._settings_store = store
        self._paths = paths
        self._reduced_motion = reduced_motion
        self._bus = EventBus()
        self._bridge = EventBridge(self._bus, self)
        self._bridge.connect_to(self._on_event)
        self._pipeline: Pipeline | None = None
        self._engine: SessionEngine | None = None
        self._sync: SlideSync | None = None
        self._hotkeys: GlobalHotkeys | None = None
        self._overlay: OverlayWindow | None = None
        self._state = initial_state(deck)
        self._started_wall = ""
        self._stopping = False
        self._cancelled = False
        self._finished = False
        self._prepared.connect(self._on_prepared)
        self._toggle_overlay_requested.connect(self.toggle_overlay)
        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._refresh_overlay)

    @property
    def deck(self) -> Deck:
        return self._deck

    @property
    def overlay(self) -> OverlayWindow | None:
        return self._overlay

    @property
    def hotkey_error(self) -> str:
        return self._hotkeys.error if self._hotkeys else ""

    # ------------------------------------------------------------- preparation

    def prepare(self) -> None:
        """Download/load models and embed the deck on a worker thread."""
        builder = PipelineBuilder(self._settings, self._paths)

        def work() -> None:
            try:
                pipeline = builder.build(self._deck, self._report_progress)
            except ThroughlineError as exc:
                self.failed.emit(exc.user_text())
                return
            except Exception:
                logger.exception("Preparing the session failed")
                self.failed.emit(
                    "Something went wrong while getting ready. Try again, and if it "
                    "keeps happening, tell us with Send feedback."
                )
                return
            self._prepared.emit(pipeline)

        threading.Thread(target=work, name="prepare-session", daemon=True).start()

    def _report_progress(self, label: str, fraction: float, detail: str) -> None:
        if not self._cancelled:
            self.progress.emit(label, fraction, detail)

    def cancel(self) -> None:
        """Abandon preparation: a late result is ignored instead of starting a session."""
        self._cancelled = True

    @property
    def started(self) -> bool:
        return self._engine is not None

    def _on_prepared(self, pipeline: Pipeline) -> None:
        if self._cancelled:
            return
        self._pipeline = pipeline
        self.ready.emit()

    # ------------------------------------------------------------- running

    def start(self) -> None:
        if self._pipeline is None:
            raise RuntimeError("prepare() must finish before start()")
        source = MicrophoneSource(microphone_index(self._settings.speech.microphone))
        self._engine = create_engine(self._pipeline, self._settings, self._bus, source)
        self._started_wall = time.strftime("%Y-%m-%d %H:%M")
        self._show_overlay()
        self._engine.start()
        engine = self._engine
        self._sync = SlideSync(
            engine.set_slide,
            lambda step: engine.next_slide() if step > 0 else engine.previous_slide(),
            probe=default_probe(),
            follow_keys=self._settings.hotkeys.follow_presentation_keys,
            on_denied=lambda app: self.notice.emit(automation_denied_text(app)),
        )
        self._sync.start()
        self._hotkeys = GlobalHotkeys(
            self._settings.hotkeys,
            HotkeyActions(
                toggle_overlay=self._toggle_overlay_requested.emit,
                next_slide=engine.next_slide,
                previous_slide=engine.previous_slide,
                pause_listening=self.toggle_pause,
                skip_point=engine.skip_next_point,
            ),
        )
        self._hotkeys.start()
        self._tick.start()

    def stop(self) -> None:
        """Stop listening and build the report (off the UI thread)."""
        if self._engine is None or self._stopping:
            return
        self._stopping = True
        self._tick.stop()
        for component in (self._sync, self._hotkeys):
            if component is not None:
                component.stop()
        engine = self._engine
        threading.Thread(target=engine.stop, name="stop-session", daemon=True).start()

    def toggle_pause(self) -> None:
        engine = self._engine
        if engine is None:
            return
        if engine.is_listening:
            engine.pause()
        else:
            engine.resume()

    def next_slide(self) -> None:
        if self._engine:
            self._engine.next_slide()

    def previous_slide(self) -> None:
        if self._engine:
            self._engine.previous_slide()

    def go_to_slide(self, index: int) -> None:
        if self._engine:
            self._engine.set_slide(index, SlideChangeSource.MANUAL)

    def toggle_overlay(self) -> None:
        if self._overlay is None:
            return
        self._overlay.setVisible(not self._overlay.isVisible())

    # ------------------------------------------------------------- overlay

    def overlay_options(self) -> OverlayOptions:
        overlay = self._settings.overlay
        return OverlayOptions(
            opacity=overlay.opacity,
            compact=overlay.compact,
            click_through=overlay.click_through,
            text_scale=overlay.text_scale,
            rehearsal=self._settings.mode is Mode.REHEARSAL,
            reduced_motion=self._reduced_motion,
            privacy_label="Cloud summary on" if self._settings.cloud_enabled else "Local only",
        )

    def apply_settings(self, settings: Settings) -> None:
        self._settings = settings
        if self._overlay is not None:
            self._overlay.set_options(self.overlay_options())

    def _show_overlay(self) -> None:
        overlay = OverlayWindow(self.overlay_options())
        saved = self._settings.overlay
        geometry = (
            QRect(saved.x, saved.y, saved.width, saved.height)
            if saved.x is not None and saved.y is not None
            else None
        )
        overlay.place(geometry, saved.screen, saved.corner)
        overlay.geometry_committed.connect(self._remember_geometry)
        overlay.navigate.connect(
            lambda step: self.next_slide() if step > 0 else self.previous_slide()
        )
        overlay.set_state(self._state, 0.0)
        overlay.show()
        self._overlay = overlay

    def reset_overlay_position(self) -> None:
        """Forget where the overlay was dragged and put it back in its corner."""
        overlay = self._settings.overlay.model_copy(
            update={"x": None, "y": None, "corner": OverlaySettings().corner}
        )
        self._settings = self._settings.model_copy(update={"overlay": overlay})
        self._settings_store.save(self._settings)
        self.settings_changed.emit(self._settings)
        if self._overlay is not None:
            self._overlay.place(
                None, overlay.screen, overlay.corner, self._overlay.home_geometry().size()
            )
            self._overlay.show()

    def _remember_geometry(self, geometry: QRect, screen: str) -> None:
        overlay = self._settings.overlay.model_copy(
            update={
                "x": geometry.x(),
                "y": geometry.y(),
                "width": geometry.width(),
                "height": geometry.height(),
                "screen": screen,
            }
        )
        self._settings = self._settings.model_copy(update={"overlay": overlay})
        self._settings_store.save(self._settings)
        self.settings_changed.emit(self._settings)

    def _refresh_overlay(self) -> None:
        if self._overlay is not None and self._engine is not None:
            self._overlay.set_state(self._state, self._engine.now())

    # ------------------------------------------------------------- events

    def shutdown(self, timeout: float = 3.0) -> None:
        """Stop synchronously (the app is closing) and still save the session."""
        self._cancelled = True
        if self._engine is None or self._finished:
            return
        self._stopping = True
        self._tick.stop()
        for component in (self._sync, self._hotkeys):
            if component is not None:
                component.stop()
        self._engine.stop(timeout=timeout)
        self._finish()

    def _on_event(self, event: Event) -> None:
        if isinstance(event, AudioLevel):
            # Levels arrive many times a second and never change the overlay's text.
            if self._overlay is not None:
                self._overlay.set_level(event.rms)
            self.engine_event.emit(event)
            return
        self._state = reduce(self._state, event, self._deck)
        if self._overlay is not None:
            self._overlay.set_state(self._state, event.at)
        self.engine_event.emit(event)
        if isinstance(event, SessionEnded):
            self._finish()

    def _finish(self) -> None:
        engine = self._engine
        if engine is None or self._finished:
            return
        self._finished = True
        report = build_report(self._deck, engine.stop())
        if self._overlay is not None:
            self._overlay.close()
            self._overlay = None
        self._save_history(engine.session_id, report)
        self._bridge.close()
        self.finished.emit(report)

    def _save_history(self, session_id: str, report: SessionReport) -> None:
        if not self._settings.privacy.keep_history or report.duration_s < 5:
            return
        from throughline.services.history import SessionHistory

        try:
            SessionHistory(self._paths.history).save(
                session_id,
                self._started_wall,
                self._settings.mode.value,
                report,
                deck_path=str(self._deck.source_path or ""),
            )
        except OSError:
            logger.exception("Could not save session history")
