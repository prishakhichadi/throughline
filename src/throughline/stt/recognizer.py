"""Speech-to-text interface and the faster-whisper implementation."""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, Protocol

from throughline.errors import ModelUnavailableError

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    import numpy as np
    import numpy.typing as npt

logger = logging.getLogger(__name__)

# Whisper's well-known hallucinations on near-silence or noise.
_HALLUCINATIONS: Final = re.compile(
    r"^\W*(?:thanks? (?:you )?for watching|thank you\.?|you|bye\.?|"
    r"please subscribe|subtitles by .*|\[?music\]?|\(?silence\)?)\W*$",
    re.IGNORECASE,
)
MAX_HOTWORDS_CHARS: Final = 220
"""Whisper's prompt budget is ~224 tokens; keep the vocabulary hint well under it."""


@dataclass(frozen=True, slots=True)
class Transcription:
    text: str
    language: str
    avg_logprob: float
    no_speech_prob: float

    @property
    def is_empty(self) -> bool:
        return not self.text.strip()


class SpeechRecognizer(Protocol):
    def transcribe(self, audio: npt.NDArray[np.float32]) -> Transcription:
        """Transcribe one phrase of 16 kHz mono float32 audio."""
        ...


@dataclass(frozen=True, slots=True)
class RecognizerOptions:
    language: str | None = "en"
    """ISO code to force, or ``None`` to auto-detect (multilingual models only)."""
    allowed_languages: frozenset[str] = frozenset()
    """With auto-detect, drop phrases detected in any other language. Empty = all."""
    cpu_threads: int = 4
    beam_size: int = 1
    hotwords: tuple[str, ...] = ()
    """Deck vocabulary (names, jargon) that biases recognition toward the script."""
    max_no_speech_prob: float = 0.6
    min_avg_logprob: float = -1.0


class FasterWhisperRecognizer:
    """CTranslate2 Whisper, int8 on CPU. Loads lazily, thread-safe load."""

    def __init__(self, model_dir: Path, options: RecognizerOptions) -> None:
        self._model_dir = model_dir
        self._options = options
        self._model: Any = None
        self._lock = threading.Lock()
        self._hotwords = _format_hotwords(options.hotwords)

    def load(self) -> None:
        with self._lock:
            if self._model is not None:
                return
            try:
                from faster_whisper import WhisperModel

                self._model = WhisperModel(
                    str(self._model_dir),
                    device="cpu",
                    compute_type="int8",
                    cpu_threads=self._options.cpu_threads,
                )
            except (RuntimeError, OSError, ValueError) as exc:
                raise ModelUnavailableError(
                    "The speech model couldn't be loaded.",
                    fix="Open Settings → Speech and re-download the model.",
                ) from exc
            logger.info("Loaded speech model from %s", self._model_dir.name)

    def warm_up(self) -> None:
        """Run one tiny inference so the first real phrase isn't slow."""
        import numpy as np

        self.transcribe(np.zeros(16_000, dtype=np.float32))

    def transcribe(self, audio: npt.NDArray[np.float32]) -> Transcription:
        self.load()
        options = self._options
        segments, info = self._model.transcribe(
            audio,
            language=options.language,
            beam_size=options.beam_size,
            condition_on_previous_text=False,
            without_timestamps=True,
            vad_filter=False,
            hotwords=self._hotwords or None,
        )
        kept: list[str] = []
        logprobs: list[float] = []
        no_speech = 0.0
        for segment in segments:
            no_speech = max(no_speech, segment.no_speech_prob)
            if (
                segment.no_speech_prob > options.max_no_speech_prob
                and segment.avg_logprob < options.min_avg_logprob
            ):
                continue
            kept.append(segment.text.strip())
            logprobs.append(segment.avg_logprob)
        text = " ".join(t for t in kept if t)
        language = info.language or (options.language or "")
        if _HALLUCINATIONS.match(text) and no_speech > options.max_no_speech_prob / 2:
            text = ""
        if options.allowed_languages and language not in options.allowed_languages:
            logger.info("Dropped phrase detected as %r (not an allowed language)", language)
            text = ""
        avg = sum(logprobs) / len(logprobs) if logprobs else -10.0
        return Transcription(text, language, avg, no_speech)


def _format_hotwords(words: Sequence[str]) -> str:
    joined = ""
    for word in words:
        candidate = f"{joined}, {word}" if joined else word
        if len(candidate) > MAX_HOTWORDS_CHARS:
            break
        joined = candidate
    return joined
