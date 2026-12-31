"""Every downloadable model the app can use, with honest size estimates."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Final

DEFAULT_EMBEDDING_MODEL: Final = "minishlab/potion-base-32M"
MULTILINGUAL_EMBEDDING_MODEL: Final = "minishlab/potion-multilingual-128M"
"""Used when the presentation language is not English."""


class ModelKind(Enum):
    SPEECH = "speech"
    EMBEDDING = "embedding"


@dataclass(frozen=True, slots=True)
class ModelSpec:
    key: str
    kind: ModelKind
    repo_id: str
    allow_patterns: tuple[str, ...]
    approx_download_mb: int
    label: str
    description: str


_WHISPER_FILES: Final = (
    "config.json",
    "preprocessor_config.json",
    "model.bin",
    "tokenizer.json",
    "vocabulary.*",
)
_MODEL2VEC_FILES: Final = ("config.json", "model.safetensors", "tokenizer.json", "*.md")

SPEECH_MODELS: Final = {
    spec.key: spec
    for spec in (
        ModelSpec(
            "tiny.en",
            ModelKind.SPEECH,
            "Systran/faster-whisper-tiny.en",
            _WHISPER_FILES,
            75,
            "Fastest",
            "For older laptops. Noticeably less accurate in noisy rooms.",
        ),
        ModelSpec(
            "base.en",
            ModelKind.SPEECH,
            "Systran/faster-whisper-base.en",
            _WHISPER_FILES,
            145,
            "Balanced (recommended)",
            "Under half a second per phrase on a typical laptop.",
        ),
        ModelSpec(
            "small.en",
            ModelKind.SPEECH,
            "Systran/faster-whisper-small.en",
            _WHISPER_FILES,
            485,
            "Most accurate",
            "Best for accents and noisy rooms; about 1 s per phrase and 1 GB of memory.",
        ),
        ModelSpec(
            "base",
            ModelKind.SPEECH,
            "Systran/faster-whisper-base",
            _WHISPER_FILES,
            145,
            "Multilingual",
            "For presentations in languages other than English.",
        ),
        ModelSpec(
            "small",
            ModelKind.SPEECH,
            "Systran/faster-whisper-small",
            _WHISPER_FILES,
            485,
            "Multilingual, most accurate",
            "Other languages, best accuracy; about 1 s per phrase.",
        ),
    )
}

EMBEDDING_MODELS: Final = {
    spec.key: spec
    for spec in (
        ModelSpec(
            DEFAULT_EMBEDDING_MODEL,
            ModelKind.EMBEDDING,
            DEFAULT_EMBEDDING_MODEL,
            _MODEL2VEC_FILES,
            130,
            "English",
            "Understands paraphrases of your script.",
        ),
        ModelSpec(
            MULTILINGUAL_EMBEDDING_MODEL,
            ModelKind.EMBEDDING,
            MULTILINGUAL_EMBEDDING_MODEL,
            _MODEL2VEC_FILES,
            510,
            "Multilingual",
            "Understands paraphrases in 100+ languages.",
        ),
    )
}


def speech_model(key: str) -> ModelSpec:
    try:
        return SPEECH_MODELS[key]
    except KeyError:
        raise KeyError(
            f"unknown speech model {key!r}; choose from {sorted(SPEECH_MODELS)}"
        ) from None


def embedding_model(key: str) -> ModelSpec:
    try:
        return EMBEDDING_MODELS[key]
    except KeyError:
        raise KeyError(
            f"unknown embedding model {key!r}; choose from {sorted(EMBEDDING_MODELS)}"
        ) from None
