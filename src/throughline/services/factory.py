"""Composition root: turns settings into concrete, wired components.

This is the only module that knows which concrete adapters implement the
engine's ports. Swapping an STT engine or summary provider means editing
here (or adding a new adapter), never the engine or the domain.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from throughline.domain.deck_builder import build_deck
from throughline.domain.model import Importance
from throughline.domain.text import tokenize
from throughline.domain.tracker import TrackerConfig
from throughline.errors import DeckImportError
from throughline.matching.cache import EmbeddingCache
from throughline.matching.embedder import Model2VecEmbedder
from throughline.matching.matcher import ScriptMatcher
from throughline.models.registry import (
    DEFAULT_EMBEDDING_MODEL,
    MULTILINGUAL_EMBEDDING_MODEL,
    ModelSpec,
    embedding_model,
    speech_model,
)
from throughline.models.store import ModelStore
from throughline.services.engine import EngineConfig, SessionEngine
from throughline.settings.model import Mode, Sensitivity, Settings
from throughline.stt.recognizer import FasterWhisperRecognizer, RecognizerOptions

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from throughline.audio.capture import AudioSource
    from throughline.domain.model import Deck
    from throughline.paths import AppPaths
    from throughline.services.event_bus import EventBus
    from throughline.summary.base import Summarizer

logger = logging.getLogger(__name__)

_SENSITIVITY_SHIFT = {
    Sensitivity.RELAXED: -0.05,
    Sensitivity.BALANCED: 0.0,
    Sensitivity.STRICT: 0.07,
}
_MAX_HOTWORDS = 40


def tracker_config(settings: Settings) -> TrackerConfig:
    """Tracker thresholds for the user's mode, sensitivity and calibration."""
    base = TrackerConfig()
    shift = _SENSITIVITY_SHIFT[settings.tracking.sensitivity] + settings.tracking.calibration_offset
    return replace(
        base,
        match_threshold=base.match_threshold + shift,
        offscript_threshold=base.offscript_threshold + shift,
        alert_min_tier=Importance.NORMAL if settings.mode is Mode.REHEARSAL else Importance.KEY,
    )


def engine_config(settings: Settings) -> EngineConfig:
    return EngineConfig(
        tracker=tracker_config(settings),
        auto_advance=settings.tracking.auto_advance,
        ghost_enabled=settings.tracking.ghost_mode,
        transcribe_partials=settings.mode is Mode.REHEARSAL,
    )


def is_english(settings: Settings) -> bool:
    return settings.speech.language == "en"


def required_models(settings: Settings) -> list[ModelSpec]:
    embedding = DEFAULT_EMBEDDING_MODEL if is_english(settings) else MULTILINGUAL_EMBEDDING_MODEL
    return [speech_model(settings.speech.model), embedding_model(embedding)]


def load_deck(path: Path, script: str | None = None) -> Deck:
    """Import a deck or script file into points (see ``slides.importers``)."""
    from throughline.slides.importers import load_slides

    slides = load_slides(path)
    if not slides and not script:
        raise DeckImportError(
            f"{path.name} has no text Throughline can follow.",
            fix="Add speaker notes or paste your script, then try again.",
        )
    return build_deck(slides, script=script, source_path=str(path))


def deck_hotwords(deck: Deck) -> tuple[str, ...]:
    """Rare, capitalised or technical words from the deck to bias speech recognition."""
    seen: dict[str, int] = {}
    for point in deck.points:
        for text in point.phrasings:
            for raw in text.replace("’", "'").split():
                word = raw.strip(".,;:!?()[]\"'“”‘’")
                if len(word) < 4 or word.lower() in _COMMON_WORDS:
                    continue
                if word[0].isupper() or len(word) >= 10 or any(c.isdigit() for c in word):
                    seen[word] = seen.get(word, 0) + 1
    ranked = sorted(seen, key=lambda w: (-seen[w], w))
    return tuple(ranked[:_MAX_HOTWORDS])


_COMMON_WORDS = frozenset(
    tokenize("""
    this that there these those today first second third finally thank thanks hello
    good morning everyone welcome every about which their where while would could should
""")
) | {"they", "then", "than", "when", "what", "with", "from", "have", "will"}


@dataclass
class Pipeline:
    """Concrete components for one deck, ready to hand to a ``SessionEngine``."""

    deck: Deck
    recognizer: FasterWhisperRecognizer
    matcher: ScriptMatcher
    summarizer: Summarizer


class PipelineBuilder:
    """Prepares models and components off the UI thread, reporting progress."""

    def __init__(self, settings: Settings, paths: AppPaths) -> None:
        self._settings = settings
        self._paths = paths
        self._store = ModelStore(paths.models)

    @property
    def store(self) -> ModelStore:
        return self._store

    def missing_models(self) -> list[ModelSpec]:
        return [
            spec for spec in required_models(self._settings) if not self._store.local_path(spec)
        ]

    def build(
        self,
        deck: Deck,
        on_progress: Callable[[str, float, str], None] | None = None,
    ) -> Pipeline:
        """Download (if needed) and load every model, then embed the deck."""
        speech_spec, embedding_spec = required_models(self._settings)

        def report(spec: ModelSpec) -> Callable[[float, str], None] | None:
            if on_progress is None:
                return None
            return lambda fraction, detail: on_progress(spec.label, fraction, detail)

        speech_dir = self._store.ensure(speech_spec, report(speech_spec))
        embedding_dir = self._store.ensure(embedding_spec, report(embedding_spec))
        language = self._settings.speech.language
        recognizer = FasterWhisperRecognizer(
            speech_dir,
            RecognizerOptions(
                language=None if language == "auto" else language,
                cpu_threads=self._settings.speech.cpu_threads,
                hotwords=deck_hotwords(deck),
            ),
        )
        recognizer.load()
        recognizer.warm_up()
        embedder = Model2VecEmbedder(str(embedding_dir))
        matcher = ScriptMatcher(deck, embedder, EmbeddingCache(self._paths.embeddings))
        matcher.prepare()
        return Pipeline(deck, recognizer, matcher, self.summarizer())

    def summarizer(self) -> Summarizer:
        from throughline.summary.providers import create_summarizer

        return create_summarizer(self._settings.privacy)


def create_engine(
    pipeline: Pipeline,
    settings: Settings,
    bus: EventBus,
    source: AudioSource,
) -> SessionEngine:
    from throughline.audio.vad import SileroVad

    return SessionEngine(
        pipeline.deck,
        bus=bus,
        source=source,
        vad=SileroVad(),
        recognizer=pipeline.recognizer,
        matcher=pipeline.matcher,
        summarizer=pipeline.summarizer,
        config=engine_config(settings),
    )
