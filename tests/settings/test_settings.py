from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError

from throughline.paths import AppPaths
from throughline.settings.model import Settings, SpeechSettings, SummaryProvider
from throughline.settings.store import SettingsStore, migrate

if TYPE_CHECKING:
    from pathlib import Path


def test_defaults_are_local_and_private() -> None:
    settings = Settings()
    assert not settings.cloud_enabled
    assert not settings.privacy.crash_reports
    assert not settings.tracking.auto_advance


def test_round_trip(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.json")
    changed = Settings().model_copy(update={"onboarding_complete": True})
    store.save(changed)
    assert store.load() == changed


def test_missing_file_gives_defaults(tmp_path: Path) -> None:
    assert SettingsStore(tmp_path / "nope.json").load() == Settings()


def test_invalid_file_is_backed_up(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text("{not json")
    assert SettingsStore(path).load() == Settings()
    assert (tmp_path / "settings.invalid.json").exists()


def test_out_of_range_values_rejected() -> None:
    with pytest.raises(ValidationError):
        SpeechSettings(model="huge")
    with pytest.raises(ValidationError):
        Settings.model_validate({"overlay": {"opacity": 0.01}})


def test_migrates_v1(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"version": 1, "whisper_model": "base", "threshold": 0.45}))
    settings = SettingsStore(path).load()
    assert settings.speech.model == "base.en"
    assert settings.tracking.sensitivity.value == "balanced"


def test_newer_version_falls_back_to_defaults() -> None:
    assert migrate({"version": 99, "mode": "live"}) == {}


def test_cloud_flag_follows_provider() -> None:
    settings = Settings.model_validate({"privacy": {"summary_provider": "openai"}})
    assert settings.cloud_enabled
    assert not SummaryProvider.OLLAMA.is_cloud


def test_paths_respect_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("THROUGHLINE_DATA_DIR", str(tmp_path))
    paths = AppPaths.default()
    assert paths.settings_file == tmp_path / "data/settings.json"
    assert paths.models == tmp_path / "cache/models"
    assert paths.history.name == "history"
    assert paths.embeddings.name == "embeddings"


def test_paths_default_platform_dirs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("THROUGHLINE_DATA_DIR", raising=False)
    assert "hroughline" in str(AppPaths.default().data)
