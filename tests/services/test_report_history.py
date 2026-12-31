import json
from pathlib import Path

import pytest

from throughline.domain.analytics import SessionLog, build_report
from throughline.domain.deck_builder import build_deck
from throughline.domain.model import Slide
from throughline.report import clock, to_html, to_markdown
from throughline.services.history import SessionHistory


@pytest.fixture
def report():
    deck = build_deck(
        [Slide(0, "Intro", (), "Trees cool cities. Shade matters <a lot>.")], title="T&T"
    )
    log = SessionLog(started_at=0.0, ended_at=125.0)
    log.missed[deck.points[0].id] = 10.0
    return build_report(deck, log)


def test_clock_formats_minutes_and_seconds() -> None:
    assert clock(0) == "0:00"
    assert clock(125.4) == "2:05"


def test_markdown_and_html_reports(report) -> None:
    markdown = to_markdown(report)
    assert markdown.startswith("# T&T")
    assert "| 1. Intro |" in markdown
    assert "Nothing left your device" in markdown
    assert "Nothing left your device" not in to_markdown(report, cloud=True)
    assert "summary provider" in to_html(report, cloud=True)
    html = to_html(report)
    assert "T&amp;T" in html
    assert "&lt;a lot&gt;" in html or "<a lot>" not in html


def test_history_round_trip_and_progress_table(tmp_path: Path, report) -> None:
    history = SessionHistory(tmp_path)
    history.save("a", "2026-12-01 10:00", "rehearsal", report)
    history.save("b", "2026-12-02 10:00", "rehearsal", report, deck_path="/talks/t.pptx")
    (tmp_path / "broken.json").write_text("{", encoding="utf-8")
    entries = history.entries("T&T")
    assert [e.session_id for e in entries] == ["a", "b"]
    assert history.entries("other") == []
    assert "Your progress on this deck" in to_markdown(report, entries)
    saved = json.loads((tmp_path / "a.json").read_text(encoding="utf-8"))
    assert saved["report"]["deck_title"] == "T&T"
    assert entries[0].deck_path == ""
    assert entries[1].deck_path == "/talks/t.pptx"
    assert entries[1].slide_count == len(report.slides)
    assert history.clear() == 3


def test_history_reads_entries_saved_before_deck_paths(tmp_path: Path, report) -> None:
    history = SessionHistory(tmp_path)
    path = history.save("old", "2026-11-01 10:00", "live", report)
    payload = json.loads(path.read_text(encoding="utf-8"))
    del payload["entry"]["deck_path"], payload["entry"]["slide_count"]
    path.write_text(json.dumps(payload), encoding="utf-8")
    (entry,) = history.entries()
    assert entry.deck_path == ""
    assert entry.slide_count == 0


def test_full_report_sections_render(report) -> None:
    from dataclasses import replace

    from throughline.domain.analytics import PacePoint, TimelineEntry, TimelineKind
    from throughline.services.history import HistoryEntry

    rich = replace(
        report,
        tips=("Slow down a little.",),
        missed_must_say=("Mention the budget",),
        missed_key=("Mention the budget", "Show the map"),
        fillers={"um": 3},
        pace=(PacePoint(0.0, 150.0), PacePoint(30.0, 170.0)),
        timeline=(TimelineEntry(12.0, TimelineKind.MISSED, "Show the map"),),
    )
    history = [
        HistoryEntry("a", "2026-12-01", "T&T", "rehearsal", 60, 0.5, 140, 2.0, 1),
        HistoryEntry("b", "2026-12-02", "T&T", "rehearsal", 60, 0.8, 150, 1.0, 0),
    ]
    markdown = to_markdown(rich, history)
    for heading in (
        "What to try next",
        "Missed key points",
        "Filler words",
        "Pace over time",
        "Timeline",
        "Your progress",
    ):
        assert heading in markdown
    assert markdown.count("Mention the budget") == 1
    html = to_html(rich, history)
    for heading in (
        "What to try next",
        "Missed key points",
        "Pace over time",
        "Timeline",
        "Your progress",
    ):
        assert heading in html
    assert "“um” × 3" in html
