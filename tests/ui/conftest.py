import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from throughline.domain.deck_builder import build_deck
from throughline.domain.model import Deck, Slide
from throughline.paths import AppPaths
from throughline.settings.model import Settings
from throughline.settings.store import SettingsStore


@pytest.fixture
def deck() -> Deck:
    return build_deck(
        [
            Slide(0, "Intro", (), "Cities are hotter than the countryside. Trees cool streets."),
            Slide(1, "Costs", (), "One tree costs three hundred dollars. It pays back twice."),
        ],
        title="Trees",
    )


@pytest.fixture
def app_env(tmp_path: Path):
    paths = AppPaths(tmp_path / "data", tmp_path / "cache", tmp_path / "logs")
    store = SettingsStore(paths.settings_file)
    return paths, store, Settings(onboarding_complete=True)
