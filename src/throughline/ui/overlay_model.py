"""What the overlay shows, derived from engine events. Pure and Qt-free.

Keeping this separate from the widget means the overlay's behaviour (what
text appears, when the badge changes, when a recovery card shows or clears)
is unit-tested without a display.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum
from typing import TYPE_CHECKING, Final

from throughline.domain.events import (
    EngineState,
    EngineStateChanged,
    ErrorRaised,
    Event,
    GhostSummary,
    PointMissed,
    PointRecovered,
    PositionChanged,
    SlideChanged,
    TrackingStatus,
    TranscriptUpdate,
)
from throughline.summary.base import ExtractiveSummarizer, compress

if TYPE_CHECKING:
    from throughline.domain.model import Deck

GHOST_VISIBLE_S: Final = 25.0
REVISIT_SHOWN: Final = 10
"""Missed points listed on the overlay in rehearsal; hovering the pill lists the rest."""
REVISIT_SHOWN_LIVE: Final = 5
"""Fewer in front of an audience: a glance takes in little, and slides stay visible."""
REVISIT_MAX_WORDS: Final = 30
"""Generous, because the card grows: only a paragraph-long point is cut."""
TRANSCRIPT_TAIL_CHARS: Final = 140


class Indicator(Enum):
    """The small status dot. Colors map to calm tokens, never red."""

    PREPARING = "preparing"
    LISTENING = "listening"
    PAUSED = "paused"
    UNSURE = "unsure"
    OFF_SCRIPT = "off_script"
    ERROR = "error"

    @property
    def label(self) -> str:
        return _INDICATOR_LABELS[self]


_INDICATOR_LABELS: Final = {
    Indicator.PREPARING: "Getting ready…",
    Indicator.LISTENING: "Listening",
    Indicator.PAUSED: "Paused",
    Indicator.UNSURE: "Following loosely",
    Indicator.OFF_SCRIPT: "Off script",
    Indicator.ERROR: "Needs attention",
}


@dataclass(frozen=True, slots=True)
class MissedItem:
    point_id: str
    slide_number: int
    text: str
    importance: float = 0.0
    must_say: bool = False


@dataclass(frozen=True, slots=True)
class OverlayState:
    indicator: Indicator = Indicator.PREPARING
    slide_number: int = 1
    slide_count: int = 0
    current: str = ""
    upcoming: str = ""
    missed: tuple[MissedItem, ...] = ()
    ghost_lines: tuple[str, ...] = ()
    ghost_provider: str = ""
    ghost_until: float = 0.0
    ghost_points: frozenset[str] = field(default_factory=frozenset)
    transcript: str = ""
    message: str = ""
    point_number: int = 0
    """1-based position of the current point in the script; 0 before the first."""
    point_count: int = 0

    @property
    def missed_count(self) -> int:
        return len(self.missed)

    @property
    def slide_label(self) -> str:
        return f"Slide {self.slide_number} of {self.slide_count}" if self.slide_count else ""

    @property
    def script_progress(self) -> float:
        """How far through the script the speaker is, 0..1."""
        return self.point_number / self.point_count if self.point_count else 0.0

    def ghost_visible(self, now: float) -> bool:
        return bool(self.ghost_lines) and now < self.ghost_until


def revisit_limit(*, rehearsal: bool) -> int:
    return REVISIT_SHOWN if rehearsal else REVISIT_SHOWN_LIVE


def order_missed(missed: tuple[MissedItem, ...], *, rehearsal: bool) -> tuple[MissedItem, ...]:
    """Newest first in rehearsal; most important first (must-say on top) when live."""
    newest = tuple(reversed(missed))
    if rehearsal:
        return newest
    return tuple(sorted(newest, key=lambda m: (not m.must_say, -m.importance)))


def revisit_panel(
    missed: tuple[MissedItem, ...], *, rehearsal: bool = True
) -> tuple[tuple[str, ...], str]:
    """Lines and a source label listing the missed points worth going back to.

    The presenter must see what to go back to without touching the laptop, so
    these stay on the overlay until each point is covered.
    """
    limit = revisit_limit(rehearsal=rehearsal)
    shown = order_missed(missed, rehearsal=rehearsal)[:limit]
    lines = tuple(
        f"Slide {m.slide_number}  ·  {compress(m.text, REVISIT_MAX_WORDS)}" for m in shown
    )
    source = "To revisit" if len(missed) <= limit else f"To revisit  ·  {len(missed)} in all"
    return lines, source


def panel_content(
    state: OverlayState, *, summary_active: bool, rehearsal: bool = True
) -> tuple[str, tuple[str, ...], str]:
    """What the amber panel shows: ("summary" | "revisit" | "", lines, source).

    A local summary only shortens the missed points, so listing the points
    themselves says more. A cloud summary is reworded: it goes first, followed
    by the missed points it doesn't cover.
    """
    local = state.ghost_provider == ExtractiveSummarizer.name
    if summary_active and state.ghost_lines and not (local and state.missed):
        others = tuple(m for m in state.missed if m.point_id not in state.ghost_points)
        lines, _ = revisit_panel(others, rehearsal=rehearsal)
        room = max(0, revisit_limit(rehearsal=rehearsal) - len(state.ghost_lines))
        return "summary", state.ghost_lines + lines[:room], f"{state.ghost_provider} summary"
    if state.missed:
        lines, source = revisit_panel(state.missed, rehearsal=rehearsal)
        return "revisit", lines, source
    return "", (), ""


def initial_state(deck: Deck) -> OverlayState:
    first = deck.points[0].text if deck.points else ""
    return OverlayState(slide_count=len(deck.slides), upcoming=first, point_count=len(deck.points))


def reduce(state: OverlayState, event: Event, deck: Deck) -> OverlayState:  # noqa: PLR0911
    """Return the overlay state after ``event``."""
    if isinstance(event, PositionChanged):
        return _on_position(state, event, deck)
    if isinstance(event, SlideChanged):
        return replace(state, slide_number=event.slide_index + 1)
    if isinstance(event, PointMissed):
        point = deck.point(event.point_id)
        item = MissedItem(
            point.id, point.slide_index + 1, point.text, point.importance, point.must_say
        )
        return replace(state, missed=(*state.missed, item))
    if isinstance(event, PointRecovered):
        missed = tuple(m for m in state.missed if m.point_id != event.point_id)
        ghost_points = state.ghost_points - {event.point_id}
        if state.ghost_points and not ghost_points:
            return replace(state, missed=missed, ghost_lines=(), ghost_points=frozenset())
        return replace(state, missed=missed, ghost_points=ghost_points)
    if isinstance(event, GhostSummary):
        return replace(
            state,
            ghost_lines=event.lines,
            ghost_provider=event.provider,
            ghost_until=event.at + GHOST_VISIBLE_S,
            ghost_points=frozenset(event.point_ids),
        )
    if isinstance(event, TranscriptUpdate):
        tail = event.text[-TRANSCRIPT_TAIL_CHARS:]
        return replace(state, transcript=tail)
    if isinstance(event, EngineStateChanged):
        return _on_engine_state(state, event)
    if isinstance(event, ErrorRaised):
        return replace(state, indicator=Indicator.ERROR, message=f"{event.message} {event.fix}")
    return state


def _on_position(state: OverlayState, event: PositionChanged, deck: Deck) -> OverlayState:
    indicator = {
        TrackingStatus.ON_SCRIPT: Indicator.LISTENING,
        TrackingStatus.LOW_CONFIDENCE: Indicator.UNSURE,
        TrackingStatus.OFF_SCRIPT: Indicator.OFF_SCRIPT,
    }[event.status]
    if state.indicator in {Indicator.PAUSED, Indicator.PREPARING}:
        indicator = state.indicator  # an error clears once tracking moves on
    current = deck.point(event.point_id).text if event.point_id else state.current
    upcoming = deck.point(event.next_point_id).text if event.next_point_id else ""
    number = state.point_number
    if event.point_id:
        number = next(i for i, p in enumerate(deck.points, 1) if p.id == event.point_id)
    return replace(
        state,
        indicator=indicator,
        current=current,
        upcoming=upcoming,
        slide_number=event.slide_index + 1,
        point_number=number,
        point_count=len(deck.points),
    )


def _on_engine_state(state: OverlayState, event: EngineStateChanged) -> OverlayState:
    mapping = {
        EngineState.LOADING: Indicator.PREPARING,
        EngineState.READY: Indicator.PREPARING,
        EngineState.LISTENING: Indicator.LISTENING,
        EngineState.PAUSED: Indicator.PAUSED,
        EngineState.ERROR: Indicator.ERROR,
    }
    indicator = mapping.get(event.state, state.indicator)
    message = "" if indicator is Indicator.LISTENING else state.message
    return replace(state, indicator=indicator, message=message or event.detail)
