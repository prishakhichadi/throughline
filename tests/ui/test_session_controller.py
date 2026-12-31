"""The session controller end to end, with fakes for models, audio, slides and keys.

The controller is the glue between the UI and a live session, and its lifecycle
bugs used to be found by review rather than by tests.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

import numpy as np
import pytest
from PySide6.QtCore import QRect

from tests.fakes import BagOfWordsEmbedder
from tests.services.test_engine import EnergyVad, ScriptedRecognizer, _talk_audio
from throughline.audio.capture import ArraySource
from throughline.domain.deck_builder import build_deck
from throughline.domain.events import PositionChanged
from throughline.domain.model import Slide
from throughline.errors import ModelUnavailableError
from throughline.matching.matcher import ScriptMatcher
from throughline.paths import AppPaths
from throughline.services.engine import EngineConfig, SessionEngine
from throughline.services.factory import Pipeline
from throughline.services.history import SessionHistory
from throughline.settings.model import OverlayCorner, Settings
from throughline.settings.store import SettingsStore
from throughline.stt.endpointing import EndpointerConfig
from throughline.summary.providers import create_summarizer
from throughline.ui import session_controller as module

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.gui

LINES = [
    "asphalt stores heat all day long",
    "heat waves kill more people than floods",
    "each street tree costs three hundred dollars to plant",
]


def _deck():  # type: ignore[no-untyped-def]
    return build_deck(
        [
            Slide(
                0,
                "Heat",
                ("Asphalt stores heat",),
                "Asphalt stores heat all day long. Heat waves kill more people than floods.",
            ),
            Slide(1, "Cost", (), "Each street tree costs three hundred dollars to plant."),
        ]
    )


class FakeBuilder:
    """Builds a pipeline from fakes, reporting progress like the real one."""

    fail_with: Exception | None = None

    def __init__(self, settings: Settings, _paths: AppPaths) -> None:
        self._settings = settings

    def build(self, deck: Any, report: Any) -> Pipeline:
        report("Speech model", 0.5, "Downloading")
        if self.fail_with is not None:
            raise self.fail_with
        return Pipeline(
            deck,
            ScriptedRecognizer(LINES),  # type: ignore[arg-type]
            ScriptMatcher(deck, BagOfWordsEmbedder()),
            create_summarizer(self._settings.privacy),
        )


class FakeSync:
    def __init__(self, *_args: object, **_kwargs: object) -> None:
        self.running = False

    def start(self) -> None:
        self.running = True

    def stop(self) -> None:
        self.running = False


class FakeHotkeys(FakeSync):
    error = ""


class Talk:
    """What the fake microphone plays, and how fast the session clock runs."""

    realtime = False
    silence_s = 0.0
    clock_speed = 1.0


def _create_engine(pipeline: Pipeline, _settings: Settings, bus: Any, _source: Any) -> Any:
    audio = (
        np.zeros(int(Talk.silence_s * 16_000), dtype=np.float32)
        if Talk.silence_s
        else _talk_audio(len(LINES), speech_s=1.5, gap_s=1.0)
    )
    return SessionEngine(
        pipeline.deck,
        bus=bus,
        clock=lambda: time.monotonic() * Talk.clock_speed,
        source=ArraySource(audio, realtime=Talk.realtime),
        vad=EnergyVad(),
        recognizer=pipeline.recognizer,
        matcher=pipeline.matcher,
        summarizer=pipeline.summarizer,
        config=EngineConfig(
            endpointer=EndpointerConfig(partial_every_s=0), transcribe_partials=False
        ),
    )


@pytest.fixture
def controller(qtbot, monkeypatch, tmp_path: Path):  # type: ignore[no-untyped-def]
    FakeBuilder.fail_with = None
    Talk.realtime, Talk.silence_s, Talk.clock_speed = False, 0.0, 1.0
    monkeypatch.setattr(module, "PipelineBuilder", FakeBuilder)
    monkeypatch.setattr(module, "create_engine", _create_engine)
    monkeypatch.setattr(module, "MicrophoneSource", lambda _index: None)
    monkeypatch.setattr(module, "microphone_index", lambda _name: None)
    monkeypatch.setattr(module, "SlideSync", FakeSync)
    monkeypatch.setattr(module, "GlobalHotkeys", FakeHotkeys)
    monkeypatch.setattr(module, "default_probe", lambda: None)
    paths = AppPaths(tmp_path / "data", tmp_path / "cache", tmp_path / "logs")
    store = SettingsStore(paths.settings_file)
    session = module.SessionController(
        _deck(), Settings(onboarding_complete=True), store, paths, reduced_motion=True
    )
    yield session
    session.shutdown(timeout=2.0)


def test_a_session_runs_from_prepare_to_report(qtbot, controller) -> None:  # type: ignore[no-untyped-def]
    progress: list[tuple[str, float, str]] = []
    events: list[object] = []
    controller.progress.connect(lambda *args: progress.append(args))
    controller.engine_event.connect(events.append)
    with qtbot.waitSignal(controller.ready, timeout=5000):
        controller.prepare()
    assert progress == [("Speech model", 0.5, "Downloading")]
    assert not controller.started

    controller.start()
    assert controller.started
    assert controller.overlay is not None
    assert controller.overlay.isVisible()
    qtbot.waitUntil(
        lambda: sum(isinstance(e, PositionChanged) for e in events) >= len(LINES), timeout=10000
    )
    with qtbot.waitSignal(controller.finished, timeout=10000) as finished:
        controller.stop()
    report = finished.args[0]
    assert report.deck_title == controller.deck.title
    assert report.coverage_ratio > 0
    assert controller.overlay is None


def test_a_cancelled_preparation_never_reports_ready(qtbot, controller) -> None:  # type: ignore[no-untyped-def]
    ready: list[bool] = []
    controller.ready.connect(lambda: ready.append(True))
    controller.prepare()
    controller.cancel()
    qtbot.wait(300)
    assert ready == []
    with pytest.raises(RuntimeError, match="prepare"):
        controller.start()


def test_a_failed_preparation_says_why(qtbot, controller) -> None:  # type: ignore[no-untyped-def]
    FakeBuilder.fail_with = ModelUnavailableError(
        "Couldn't download the speech model.", fix="Check your connection."
    )
    with qtbot.waitSignal(controller.failed, timeout=5000) as failed:
        controller.prepare()
    assert "Couldn't download the speech model." in failed.args[0]


def test_an_unexpected_failure_still_gets_a_plain_message(qtbot, controller) -> None:  # type: ignore[no-untyped-def]
    FakeBuilder.fail_with = KeyError("internal")
    with qtbot.waitSignal(controller.failed, timeout=5000) as failed:
        controller.prepare()
    assert "Something went wrong" in failed.args[0]
    assert "KeyError" not in failed.args[0]


def test_moving_the_overlay_is_remembered(qtbot, controller, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    with qtbot.waitSignal(controller.ready, timeout=5000):
        controller.prepare()
    controller.start()
    with qtbot.waitSignal(controller.settings_changed) as changed:
        controller._remember_geometry(QRect(10, 20, 500, 200), "Built-in")
    overlay = changed.args[0].overlay
    assert (overlay.x, overlay.y, overlay.width, overlay.height) == (10, 20, 500, 200)
    saved = SettingsStore(
        AppPaths(tmp_path / "data", tmp_path / "cache", tmp_path / "logs").settings_file
    ).load()
    assert saved.overlay.screen == "Built-in"


def test_resetting_the_overlay_puts_it_back_in_its_corner(qtbot, controller) -> None:  # type: ignore[no-untyped-def]
    with qtbot.waitSignal(controller.ready, timeout=5000):
        controller.prepare()
    controller.start()
    controller._remember_geometry(QRect(10, 20, 500, 200), "Built-in")
    with qtbot.waitSignal(controller.settings_changed) as changed:
        controller.reset_overlay_position()
    saved = changed.args[0].overlay
    assert (saved.x, saved.y) == (None, None)
    assert saved.corner is OverlayCorner.TOP_RIGHT
    area = controller.overlay.screen().availableGeometry()
    assert controller.overlay.geometry().right() > area.center().x()  # on the right, not at 10


def test_closing_the_app_mid_session_still_saves_it(qtbot, controller, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    Talk.clock_speed = 1000.0  # sessions under five seconds aren't kept
    events: list[object] = []
    controller.engine_event.connect(events.append)
    with qtbot.waitSignal(controller.ready, timeout=5000):
        controller.prepare()
    controller.start()
    qtbot.waitUntil(
        lambda: sum(isinstance(e, PositionChanged) for e in events) >= len(LINES), timeout=10000
    )
    with qtbot.waitSignal(controller.finished, timeout=10000) as done:
        controller.shutdown(timeout=2.0)
    assert done.args[0].duration_s >= 5
    history = SessionHistory(tmp_path / "data" / "history")
    assert [e.deck_title for e in history.entries()] == [controller.deck.title]


def test_pause_and_slide_controls_reach_the_engine(qtbot, controller) -> None:  # type: ignore[no-untyped-def]
    Talk.realtime, Talk.silence_s = True, 30.0  # still listening while we press things
    with qtbot.waitSignal(controller.ready, timeout=5000):
        controller.prepare()
    controller.start()
    engine = controller._engine
    qtbot.waitUntil(lambda: engine.is_listening)
    controller.toggle_pause()
    qtbot.waitUntil(lambda: not engine.is_listening)
    controller.toggle_pause()
    qtbot.waitUntil(lambda: engine.is_listening)
    controller.toggle_overlay()
    assert not controller.overlay.isVisible()
    controller.toggle_overlay()
    assert controller.overlay.isVisible()
