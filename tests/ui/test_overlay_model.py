from dataclasses import replace

from throughline.domain.events import (
    EngineState,
    EngineStateChanged,
    ErrorRaised,
    GhostSummary,
    PointMissed,
    PointRecovered,
    PositionChanged,
    SlideChanged,
    SlideChangeSource,
    TrackingStatus,
    TranscriptUpdate,
)
from throughline.ui.overlay_model import (
    GHOST_VISIBLE_S,
    TRANSCRIPT_TAIL_CHARS,
    Indicator,
    MissedItem,
    OverlayState,
    initial_state,
    panel_content,
    reduce,
    revisit_panel,
)


def test_initial_state_shows_first_point_as_upcoming(deck) -> None:
    state = initial_state(deck)
    assert state.upcoming == deck.points[0].text
    assert state.slide_label == "Slide 1 of 2"
    assert state.indicator is Indicator.PREPARING
    assert state.script_progress == 0.0
    assert state.point_count == len(deck.points)


def test_position_updates_current_next_and_indicator(deck) -> None:
    state = reduce(initial_state(deck), EngineStateChanged(0.0, EngineState.LISTENING), deck)
    first, second = deck.points[0], deck.points[1]
    state = reduce(
        state, PositionChanged(1.0, first.id, 0, TrackingStatus.ON_SCRIPT, 0.8, second.id), deck
    )
    assert (state.current, state.upcoming) == (first.text, second.text)
    assert state.indicator is Indicator.LISTENING
    assert state.point_number == 1
    assert state.script_progress == 1 / len(deck.points)
    state = reduce(
        state, PositionChanged(2.0, None, 0, TrackingStatus.OFF_SCRIPT, 0.1, second.id), deck
    )
    assert state.current == first.text
    assert state.indicator is Indicator.OFF_SCRIPT
    assert state.point_number == 1  # off-script keeps the last known place


def test_paused_indicator_survives_position_updates(deck) -> None:
    state = reduce(initial_state(deck), EngineStateChanged(0.0, EngineState.PAUSED), deck)
    state = reduce(
        state, PositionChanged(1.0, None, 0, TrackingStatus.LOW_CONFIDENCE, 0.3, None), deck
    )
    assert state.indicator is Indicator.PAUSED


def test_missed_and_recovered_points_and_ghost_lifecycle(deck) -> None:
    point = deck.points[1]
    state = reduce(initial_state(deck), PointMissed(3.0, point.id), deck)
    assert state.missed_count == 1
    state = reduce(state, GhostSummary(4.0, 0, (point.id,), ("Say this",), "Local"), deck)
    assert state.ghost_visible(4.0 + GHOST_VISIBLE_S - 1)
    assert not state.ghost_visible(4.0 + GHOST_VISIBLE_S + 1)
    state = reduce(state, PointRecovered(6.0, point.id), deck)
    assert state.missed_count == 0
    assert state.ghost_lines == ()


def test_slide_transcript_and_error(deck) -> None:
    state = reduce(initial_state(deck), SlideChanged(1.0, 1, SlideChangeSource.MANUAL), deck)
    assert state.slide_number == 2
    state = reduce(state, TranscriptUpdate(1.0, "x" * 500, is_final=True, start=0.0, end=1.0), deck)
    assert len(state.transcript) == TRANSCRIPT_TAIL_CHARS
    state = reduce(state, ErrorRaised(2.0, "Mic lost.", "Reconnect it."), deck)
    assert state.indicator is Indicator.ERROR
    assert "Reconnect" in state.message


def test_error_indicator_clears_when_tracking_continues(deck) -> None:
    state = reduce(initial_state(deck), EngineStateChanged(0.0, EngineState.LISTENING), deck)
    state = reduce(state, ErrorRaised(1.0, "Hiccup.", "Tracking continues."), deck)
    assert state.indicator is Indicator.ERROR
    point = deck.points[0]
    state = reduce(
        state, PositionChanged(2.0, point.id, 0, TrackingStatus.ON_SCRIPT, 0.8, None), deck
    )
    assert state.indicator is Indicator.LISTENING


def test_revisit_panel_lists_the_newest_points_first() -> None:
    missed = tuple(MissedItem(f"p{i}", i, f"Firstly, point number {i}.") for i in range(1, 13))
    lines, source = revisit_panel(missed)
    assert lines == tuple(f"Slide {i}  ·  Point number {i}" for i in range(12, 2, -1))
    assert source == "To revisit  ·  12 in all"
    assert revisit_panel(missed[:1]) == (("Slide 1  ·  Point number 1",), "To revisit")


def test_panel_lists_points_unless_a_cloud_summary_is_fresh() -> None:
    state = OverlayState(
        missed=(MissedItem("a", 1, "Costs"), MissedItem("b", 2, "Benefits")),
        ghost_lines=("What it costs",),
        ghost_provider="Local",
        ghost_points=frozenset({"a"}),
    )
    listed = ("revisit", ("Slide 2  ·  Benefits", "Slide 1  ·  Costs"), "To revisit")
    assert panel_content(state, summary_active=True) == listed
    cloud = replace(state, ghost_provider="OpenAI (cloud)")
    assert panel_content(cloud, summary_active=True) == (
        "summary",
        ("What it costs", "Slide 2  ·  Benefits"),
        "OpenAI (cloud) summary",
    )
    assert panel_content(cloud, summary_active=False) == listed
    assert panel_content(OverlayState(), summary_active=False) == ("", (), "")


def test_a_missed_point_keeps_its_importance(deck) -> None:
    point = replace(deck.points[0], importance=0.9, must_say=True)
    changed = replace(deck, points=(point, *deck.points[1:]))
    state = reduce(initial_state(changed), PointMissed(1.0, point.id), changed)
    assert (state.missed[0].importance, state.missed[0].must_say) == (0.9, True)
