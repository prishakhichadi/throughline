"""Typed events emitted by the engine. The UI only ever consumes these.

Events are immutable and carry plain data so they can cross threads safely.
``at`` is seconds since the session started (monotonic clock).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class TrackingStatus(Enum):
    ON_SCRIPT = "on_script"
    LOW_CONFIDENCE = "low_confidence"
    OFF_SCRIPT = "off_script"


class EngineState(Enum):
    LOADING = "loading"
    READY = "ready"
    LISTENING = "listening"
    PAUSED = "paused"
    STOPPED = "stopped"
    ERROR = "error"


class SlideChangeSource(Enum):
    MANUAL = "manual"
    """The user pressed a hotkey or button in Throughline."""
    PRESENTATION_APP = "presentation_app"
    """Read from PowerPoint or Keynote."""
    SPEECH = "speech"
    """Auto-advanced because the next slide's content was being spoken."""


@dataclass(frozen=True, slots=True)
class Event:
    at: float


@dataclass(frozen=True, slots=True)
class EngineStateChanged(Event):
    state: EngineState
    detail: str = ""


@dataclass(frozen=True, slots=True)
class AudioLevel(Event):
    rms: float
    """Linear RMS of the latest audio block, 0..1."""
    speaking: bool


@dataclass(frozen=True, slots=True)
class TranscriptUpdate(Event):
    text: str
    is_final: bool
    start: float
    end: float


@dataclass(frozen=True, slots=True)
class PositionChanged(Event):
    point_id: str | None
    slide_index: int
    status: TrackingStatus
    confidence: float
    next_point_id: str | None


@dataclass(frozen=True, slots=True)
class PointCovered(Event):
    point_id: str
    score: float


@dataclass(frozen=True, slots=True)
class PointMissed(Event):
    point_id: str


@dataclass(frozen=True, slots=True)
class PointRecovered(Event):
    """A point reported as missed was said after all."""

    point_id: str


@dataclass(frozen=True, slots=True)
class SlideChanged(Event):
    slide_index: int
    source: SlideChangeSource


@dataclass(frozen=True, slots=True)
class SlideAdvanceSuggested(Event):
    """The speaker is already on the next slide's content."""

    slide_index: int
    confidence: float


@dataclass(frozen=True, slots=True)
class GhostSummary(Event):
    """Short recovery lines for a skipped section."""

    slide_index: int
    point_ids: tuple[str, ...]
    lines: tuple[str, ...]
    provider: str


@dataclass(frozen=True, slots=True)
class ErrorRaised(Event):
    message: str
    fix: str = ""


@dataclass(frozen=True, slots=True)
class SessionEnded(Event):
    session_id: str
