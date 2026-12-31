"""Onboarding's microphone check, model download and calibration, with fakes for
the microphone and the models."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, ClassVar

import numpy as np
import pytest

from tests.fakes import BagOfWordsEmbedder
from tests.services.test_engine import ScriptedRecognizer
from throughline.errors import AudioDeviceError, ModelUnavailableError
from throughline.matching.matcher import ScriptMatcher
from throughline.paths import AppPaths
from throughline.services.calibration import PASSAGE
from throughline.settings.model import Settings
from throughline.ui import onboarding as module

if TYPE_CHECKING:
    from pathlib import Path

pytestmark = pytest.mark.gui

RATE = 16_000


class FakeMicrophone:
    """Hands out one second of a loud tone each time it's read, up to ``seconds``."""

    fail = False
    seconds = 30

    def __init__(self, _index: int | None) -> None:
        if self.fail:
            raise AudioDeviceError("No microphone found.", fix="Plug one in.")
        self._left = self.seconds

    def start(self) -> None:
        pass

    def stop(self) -> None:
        pass

    def read_frame(self, _timeout: float) -> Any:
        if self._left <= 0:
            return None
        self._left -= 1
        t = np.arange(RATE) / RATE
        return (0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


class FakeStore:
    def __init__(self, builder: FakeBuilder) -> None:
        self._builder = builder

    def ensure(self, spec: Any, progress: Any) -> None:
        progress(0.5, "Halfway")
        if FakeBuilder.download_error is not None:
            raise FakeBuilder.download_error
        self._builder.downloaded.append(spec.label)
        FakeBuilder.missing = []


class FakeBuilder:
    missing: ClassVar[list[Any]] = []
    download_error: Exception | None = None
    calibration_error: Exception | None = None

    def __init__(self, _settings: Settings, _paths: AppPaths) -> None:
        self.downloaded: list[str] = []
        self.store = FakeStore(self)

    def missing_models(self) -> list[Any]:
        return list(FakeBuilder.missing)

    def build(self, deck: Any, *_args: object) -> Any:
        if FakeBuilder.calibration_error is not None:
            raise FakeBuilder.calibration_error
        return SimpleNamespace(
            recognizer=ScriptedRecognizer([" ".join(PASSAGE)]),
            matcher=ScriptMatcher(deck, BagOfWordsEmbedder()),
        )


@pytest.fixture
def wizard(qtbot, monkeypatch, tmp_path: Path):  # type: ignore[no-untyped-def]
    FakeMicrophone.fail, FakeMicrophone.seconds = False, 30
    FakeBuilder.missing = [SimpleNamespace(label="Speech model")]
    FakeBuilder.download_error = FakeBuilder.calibration_error = None
    monkeypatch.setattr(module, "MicrophoneSource", FakeMicrophone)
    monkeypatch.setattr(module, "microphone_index", lambda _name: None)
    monkeypatch.setattr(module, "list_input_devices", lambda: [])
    monkeypatch.setattr(module, "PipelineBuilder", FakeBuilder)
    paths = AppPaths(tmp_path / "d", tmp_path / "c", tmp_path / "l")
    dialog = module.Onboarding(Settings(), paths)
    qtbot.addWidget(dialog)
    dialog.show()
    return dialog


def test_the_microphone_check_says_when_it_hears_you(qtbot, wizard) -> None:  # type: ignore[no-untyped-def]
    wizard._go(1)
    qtbot.waitUntil(lambda: wizard._mic_status.text() == "We can hear you", timeout=3000)


def test_a_missing_microphone_is_explained(qtbot, wizard) -> None:  # type: ignore[no-untyped-def]
    FakeMicrophone.fail = True
    wizard._go(1)
    assert wizard._mic_status.text() == "Microphone unavailable"
    assert "No microphone found." in wizard._mic_status.toolTip()


def test_models_download_then_let_you_continue(qtbot, wizard) -> None:  # type: ignore[no-untyped-def]
    wizard._go(2)
    assert wizard._models_button.isVisibleTo(wizard)
    assert not wizard._models_next.isVisibleTo(wizard)
    wizard._start_download()
    qtbot.waitUntil(lambda: wizard._models_next.isVisibleTo(wizard), timeout=3000)
    assert wizard._models_status.text() == "Downloaded. Throughline now works offline."
    assert not wizard._models_button.isVisibleTo(wizard)


def test_a_failed_download_can_be_retried(qtbot, wizard) -> None:  # type: ignore[no-untyped-def]
    FakeBuilder.download_error = ModelUnavailableError(
        "Couldn't download the speech model.", fix="Check your connection."
    )
    wizard._go(2)
    wizard._start_download()
    qtbot.waitUntil(lambda: wizard._models_button.text() == "Try again", timeout=3000)
    assert "Couldn't download the speech model." in wizard._models_status.text()
    assert wizard._models_button.isEnabled()
    assert not wizard._models_next.isVisibleTo(wizard)


def test_models_already_downloaded_skip_the_button(qtbot, wizard) -> None:  # type: ignore[no-untyped-def]
    FakeBuilder.missing = []
    wizard._go(2)
    assert not wizard._models_button.isVisibleTo(wizard)
    assert wizard._models_next.isVisibleTo(wizard)


def test_calibration_records_then_saves_an_offset(qtbot, wizard) -> None:  # type: ignore[no-untyped-def]
    wizard._go(3)
    wizard._start_recording()
    qtbot.waitUntil(lambda: wizard._calibration_button.text() == "Try again", timeout=5000)
    assert wizard._calibration_next.isVisibleTo(wizard)
    assert wizard._recording is None
    assert wizard._calibration_status.text() not in {"", "Analysing…"}


def test_calibration_failure_lets_you_skip(qtbot, wizard) -> None:  # type: ignore[no-untyped-def]
    FakeBuilder.calibration_error = RuntimeError("boom")
    wizard._go(3)
    wizard._start_recording()
    qtbot.waitUntil(lambda: wizard._calibration_button.text() == "Try again", timeout=5000)
    assert (
        wizard._calibration_status.text() == "Calibration didn't work this time. You can skip it."
    )
    assert not wizard._calibration_next.isVisibleTo(wizard)


def test_calibration_without_a_microphone_says_so(qtbot, wizard) -> None:  # type: ignore[no-untyped-def]
    FakeMicrophone.fail = True
    wizard._go(3)
    wizard._start_recording()
    assert "isn't available" in wizard._calibration_status.text()
    assert wizard._recording is None


def test_onboarding_steps_and_finish(qtbot, monkeypatch, tmp_path) -> None:
    from throughline.paths import AppPaths
    from throughline.ui import onboarding as module

    monkeypatch.setattr(module, "list_input_devices", lambda: [])
    monkeypatch.setattr(module.Onboarding, "_open_microphone", lambda self: None)
    paths = AppPaths(tmp_path / "d", tmp_path / "c", tmp_path / "l")
    wizard = module.Onboarding(Settings(), paths)
    qtbot.addWidget(wizard)
    assert wizard.steps.index() == 0
    wizard._go(3)
    assert wizard.steps.index() == 3
    wizard._go(4)
    assert wizard.steps.index() == 4
    wizard._finish_with_sample()
    assert wizard.wants_sample
    assert wizard.result_settings().onboarding_complete


def test_onboarding_back_label_lines_up_with_the_heading(qtbot, monkeypatch, tmp_path) -> None:
    """The ghost Back button's label sat 17 px in from the content edge."""
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QLabel

    from throughline.paths import AppPaths
    from throughline.ui import onboarding as module
    from throughline.ui.kit.buttons import Button

    monkeypatch.setattr(module, "list_input_devices", lambda: [])
    monkeypatch.setattr(module.Onboarding, "_open_microphone", lambda self: None)
    wizard = module.Onboarding(Settings(), AppPaths(tmp_path / "d", tmp_path / "c", tmp_path / "l"))
    qtbot.addWidget(wizard)
    wizard.resize(760, 600)
    wizard.show()
    wizard._go(1)
    qtbot.wait(20)
    page = wizard._pages.currentWidget()
    back = next(b for b in page.findChildren(Button) if b.text() == "Back")
    heading = next(q for q in page.findChildren(QLabel) if q.text() == "Check your microphone")
    back_text_x = back.mapTo(wizard, QPoint(back.text_inset, 0)).x()
    assert back_text_x == heading.mapTo(wizard, QPoint(0, 0)).x()
