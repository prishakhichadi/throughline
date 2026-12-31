"""Follow the presenter through the script from per-point similarity scores.

The tracker is pure: it never sees audio or models. The matching service
turns each spoken fragment into one similarity score per point (cosine,
higher is closer) and feeds them here together with the slide on screen when
it is known.

Design:

* **Windowed prior, not a hard window.** Every point is a candidate, but
  points away from the current slide pay a distance penalty, so a strong
  paraphrase can still jump backwards or skip ahead while weak, generic
  sentences cannot teleport the position.
* **Three confidence bands.** Above ``match_threshold`` the position moves;
  between the thresholds the status is ``LOW_CONFIDENCE``; below
  ``offscript_threshold`` the speaker is ad-libbing.
* **Adaptive thresholds.** A rolling noise floor (high percentile of scores
  for clearly unrelated points) raises the bar when transcripts are generic
  or noisy, so the false-alarm rate stays flat across speakers and models.
* **Missed points are only declared when the speaker has clearly moved on**:
  they left the slide, or confidently said something two points further on.
  A later match clears the alert (``PointRecovered``).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Final

import numpy as np
import numpy.typing as npt

from throughline.domain.events import (
    Event,
    PointCovered,
    PointMissed,
    PointRecovered,
    PositionChanged,
    SlideAdvanceSuggested,
    SlideChanged,
    SlideChangeSource,
    TrackingStatus,
)
from throughline.domain.model import Deck, Importance, Point

Scores = npt.NDArray[np.float32]

_TIER_RANK: Final = {Importance.LOW: 0, Importance.NORMAL: 1, Importance.KEY: 2}


@dataclass(frozen=True, slots=True)
class TrackerConfig:
    """Thresholds are cosine similarities for the configured embedder.

    Defaults are tuned with ``eval/run_eval.py`` for the default embedding
    model; calibration in onboarding can shift ``match_threshold`` per user.
    """

    match_threshold: float = 0.35
    offscript_threshold: float = 0.23
    coverage_threshold: float = 0.55
    """A second point mentioned in the same fragment counts as covered above this."""
    advance_threshold: float = 0.55
    next_slide_penalty: float = 0.03
    previous_slide_penalty: float = 0.06
    per_slide_penalty: float = 0.06
    max_slide_penalty: float = 0.2
    covered_penalty: float = 0.04
    title_penalty: float = 0.1
    """Slide titles are broad: one must beat a line's match by this much to win."""
    missed_grace_points: int = 1
    """How many points past a gap the speaker must be before it counts as skipped."""
    alert_min_tier: Importance = Importance.NORMAL
    adaptive: bool = True
    noise_margin: float = 0.12
    noise_window: int = 20
    noise_percentile: float = 90.0
    min_window_for_noise: int = 4


@dataclass(slots=True)
class _PointState:
    best_score: float = 0.0
    covered: bool = False
    reported_missed: bool = False


@dataclass(slots=True)
class Tracker:
    """Stateful position tracker for one session. Not thread-safe by design:
    the engine owns it on a single worker thread."""

    deck: Deck
    config: TrackerConfig = field(default_factory=TrackerConfig)
    slide_index: int = 0
    slide_known: bool = False
    """True once a slide source (presentation app or hotkey) has reported the slide."""
    position: int | None = None
    status: TrackingStatus = TrackingStatus.OFF_SCRIPT
    _states: list[_PointState] = field(init=False)
    _noise: deque[float] = field(init=False)
    _slide_of: npt.NDArray[np.int32] = field(init=False)
    _is_title: npt.NDArray[np.bool_] = field(init=False)

    def __post_init__(self) -> None:
        self._states = [_PointState() for _ in self.deck.points]
        self._noise = deque(maxlen=self.config.noise_window)
        self._slide_of = np.array([p.slide_index for p in self.deck.points], dtype=np.int32)
        self._is_title = np.array([p.is_title for p in self.deck.points], dtype=bool)

    # ------------------------------------------------------------------ queries

    @property
    def current_point(self) -> Point | None:
        return None if self.position is None else self.deck.points[self.position]

    def is_covered(self, point_id: str) -> bool:
        return self._states[self.deck.index_of(point_id)].covered

    def covered_ids(self) -> list[str]:
        return [p.id for p, s in zip(self.deck.points, self._states, strict=True) if s.covered]

    def missed_ids(self) -> list[str]:
        """Points reported missed and never recovered, in deck order."""
        return [
            p.id
            for p, s in zip(self.deck.points, self._states, strict=True)
            if s.reported_missed and not s.covered
        ]

    def best_score(self, point_id: str) -> float:
        return self._states[self.deck.index_of(point_id)].best_score

    def effective_match_threshold(self) -> float:
        """The match threshold after adapting to the recent noise floor."""
        threshold = self.config.match_threshold
        if self.config.adaptive and len(self._noise) >= self.config.min_window_for_noise:
            floor = float(np.mean(self._noise))
            threshold = max(threshold, floor + self.config.noise_margin)
        return threshold

    def predict_next(self) -> Point | None:
        """The next point the presenter is expected to say.

        The first uncovered point after the current position, preferring
        non-trivial ones; falls back to the first uncovered point on the slide.
        """
        start = 0 if self.position is None else self.position + 1
        if self.slide_known and self.position is not None:
            if self.deck.points[self.position].slide_index < self.slide_index:
                start = self._first_index_on_or_after(self.slide_index)
        elif self.slide_known and self.position is None:
            start = self._first_index_on_or_after(self.slide_index)
        fallback: Point | None = None
        for index in range(start, len(self.deck.points)):
            point = self.deck.points[index]
            if self._states[index].covered:
                continue
            if point.tier is not Importance.LOW:
                return point
            fallback = fallback or point
        return fallback

    # ------------------------------------------------------------------ commands

    def set_slide(self, slide_index: int, at: float, source: SlideChangeSource) -> list[Event]:
        """Record the slide on screen. Leaving slides forward finalizes them."""
        events = self._change_slide(slide_index, at, source)
        if events:
            events.append(self._position_event(at, self._confidence_of_position()))
        return events

    def update(self, scores: Scores, at: float) -> list[Event]:
        """Process the similarity of one spoken fragment to every point."""
        if scores.shape != (len(self.deck.points),):
            raise ValueError(f"expected {len(self.deck.points)} scores, got {scores.shape}")
        if self.deck.is_empty:
            return []

        adjusted = scores - self._penalties()
        best = int(np.argmax(adjusted))
        best_raw = float(scores[best])
        threshold = self.effective_match_threshold()
        self._observe_noise(scores, best)

        events: list[Event] = []
        if float(adjusted[best]) < threshold:
            self.status = (
                TrackingStatus.OFF_SCRIPT
                if best_raw < self.config.offscript_threshold
                else TrackingStatus.LOW_CONFIDENCE
            )
            events.append(self._position_event(at, best_raw))
            return events

        events.extend(self._cover(best, best_raw, at))
        events.extend(self._cover_secondary(scores, best, at))
        events.extend(self._move_to(best, best_raw, at))
        self.status = TrackingStatus.ON_SCRIPT
        events.append(self._position_event(at, best_raw))
        return events

    def finish(self, at: float) -> list[Event]:
        """End of talk: every uncovered alert-worthy point is now missed."""
        return self._finalize_before(len(self.deck.points), at)

    def mark_covered(self, point_id: str, at: float) -> list[Event]:
        """Manually mark a point as handled (e.g. "skip intentionally" hotkey)."""
        return self._cover(self.deck.index_of(point_id), 1.0, at)

    # ------------------------------------------------------------------ internals

    def _penalties(self) -> Scores:
        config = self.config
        anchor = self.slide_index
        if not self.slide_known and self.position is not None:
            anchor = self.deck.points[self.position].slide_index
        distance = self._slide_of - anchor
        penalty = np.where(
            distance == 0,
            0.0,
            np.where(
                distance == 1,
                config.next_slide_penalty,
                np.where(
                    distance == -1,
                    config.previous_slide_penalty,
                    np.minimum(
                        np.abs(distance) * config.per_slide_penalty, config.max_slide_penalty
                    ),
                ),
            ),
        ).astype(np.float32)
        covered = np.array([s.covered for s in self._states], dtype=bool)
        penalty[covered] += config.covered_penalty
        penalty[self._is_title] += config.title_penalty
        return penalty

    def _observe_noise(self, scores: Scores, best: int) -> None:
        """Track how similar clearly unrelated points look, as a noise floor."""
        if not self.config.adaptive or len(scores) < 4:
            return
        unrelated = np.ones(len(scores), dtype=bool)
        unrelated[np.argsort(scores)[-3:]] = False
        unrelated[best] = False
        unrelated[self._is_title] = False  # short titles look unlike everything
        if not unrelated.any():
            return
        self._noise.append(float(np.percentile(scores[unrelated], self.config.noise_percentile)))

    def _cover(self, index: int, score: float, at: float) -> list[Event]:
        state = self._states[index]
        state.best_score = max(state.best_score, score)
        if state.covered:
            return []
        state.covered = True
        point_id = self.deck.points[index].id
        events: list[Event] = [PointCovered(at, point_id, score)]
        if state.reported_missed:
            events.append(PointRecovered(at, point_id))
        return events

    def _cover_secondary(self, scores: Scores, best: int, at: float) -> list[Event]:
        """A fragment may cover several neighbouring points on the same slide."""
        slide = self.deck.points[best].slide_index
        events: list[Event] = []
        for index in np.flatnonzero(scores >= self.config.coverage_threshold):
            if int(index) != best and self.deck.points[int(index)].slide_index == slide:
                events.extend(self._cover(int(index), float(scores[index]), at))
        return events

    def _move_to(self, index: int, score: float, at: float) -> list[Event]:
        events: list[Event] = []
        point = self.deck.points[index]
        if self.slide_known:
            if point.slide_index == self.slide_index + 1 and score >= self.config.advance_threshold:
                events.append(SlideAdvanceSuggested(at, point.slide_index, score))
        else:
            # No slide source: follow the speech. Forward moves finalize slides.
            events.extend(self._change_slide(point.slide_index, at, SlideChangeSource.SPEECH))
        previous = self.position
        self.position = index
        # Only a move within the slide the presenter was already on can skip
        # points. Arriving on a slide mid-way (an intro that names a later
        # point, or speech that starts with it) says nothing about the points
        # above it yet; leaving the slide or a later move on it settles them.
        same_slide = (
            previous is not None and self.deck.points[previous].slide_index == point.slide_index
        )
        if same_slide and previous is not None and index > previous:
            cutoff = index - self.config.missed_grace_points
            first_on_slide = self._first_index_on_or_after(point.slide_index)
            events.extend(self._finalize_range(max(first_on_slide, 0), cutoff, at))
        return events

    def _change_slide(self, slide_index: int, at: float, source: SlideChangeSource) -> list[Event]:
        slide_count = max(len(self.deck.slides), 1)
        slide_index = max(0, min(slide_index, slide_count - 1))
        if source is not SlideChangeSource.SPEECH:
            was_known = self.slide_known
            self.slide_known = True
            if slide_index == self.slide_index and was_known:
                return []
        elif slide_index == self.slide_index:
            return []
        previous = self.slide_index
        self.slide_index = slide_index
        events: list[Event] = [SlideChanged(at, slide_index, source)]
        if slide_index > previous:
            events.extend(self._finalize_before(self._first_index_on_or_after(slide_index), at))
        return events

    def _first_index_on_or_after(self, slide_index: int) -> int:
        for index, point in enumerate(self.deck.points):
            if point.slide_index >= slide_index:
                return index
        return len(self.deck.points)

    def _finalize_before(self, end: int, at: float) -> list[Event]:
        return self._finalize_range(0, end, at)

    def _finalize_range(self, start: int, end: int, at: float) -> list[Event]:
        events: list[Event] = []
        min_rank = _TIER_RANK[self.config.alert_min_tier]
        for index in range(start, max(start, end)):
            state = self._states[index]
            point = self.deck.points[index]
            if state.covered or state.reported_missed or _TIER_RANK[point.tier] < min_rank:
                continue
            state.reported_missed = True
            events.append(PointMissed(at, point.id))
        return events

    def _confidence_of_position(self) -> float:
        if self.position is None:
            return 0.0
        return self._states[self.position].best_score

    def _position_event(self, at: float, confidence: float) -> PositionChanged:
        upcoming = self.predict_next()
        point = self.current_point
        return PositionChanged(
            at=at,
            point_id=point.id if point else None,
            slide_index=self.slide_index,
            status=self.status,
            confidence=confidence,
            next_point_id=upcoming.id if upcoming else None,
        )
