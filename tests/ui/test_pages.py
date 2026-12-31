import pytest

pytestmark = pytest.mark.gui


def test_editor_rail_scrolls_to_a_slide_and_mode_relabels_start(qtbot) -> None:
    from throughline.domain.deck_builder import build_deck
    from throughline.domain.model import Slide
    from throughline.ui.pages.editor import EditorPage

    slides = [
        Slide(i, f"Slide title {i}", (), f"Point one on {i}. Point two on {i}.") for i in range(8)
    ]
    deck = build_deck(slides, title="Long talk")
    page = EditorPage()
    qtbot.addWidget(page)
    page.resize(1000, 600)
    page.show()
    page.show_deck(deck)
    assert "8 slides" in page.header.subtitle.text()
    page.scroll_to_slide(5)
    assert page.selected_slide() == 5
    with qtbot.waitSignal(page.mode_changed):
        page.mode.set_current_index(1)
    assert page.start.text() == "Start presenting"


def test_live_page_reflects_state_and_hotkeys(qtbot) -> None:
    from throughline.settings.model import HotkeySettings
    from throughline.ui.pages.session import LivePage, PreparingPage

    live = LivePage(HotkeySettings())
    qtbot.addWidget(live)
    live.set_slide(1, 5, "Intro")
    assert not live.previous.isEnabled()
    assert live.slide.text() == "Slide 1 of 5 · Intro"
    live.set_paused()
    assert live.pause.text() == "Resume listening"
    assert live.dot.state() == "paused"
    live.set_listening()
    assert live.pause.text() == "Pause listening"
    live.set_hotkeys(HotkeySettings(next_slide="<ctrl>+n"))
    live.set_mode(rehearsal=True, deck_title="Cooler Cities")
    assert live.header.title.text() == "Cooler Cities"
    assert live.header.eyebrow.text() == "REHEARSAL"
    live.set_mode(rehearsal=False, deck_title="Cooler Cities")
    assert live.header.eyebrow.text() == "LIVE SESSION"
    preparing = PreparingPage()
    qtbot.addWidget(preparing)
    preparing.show_error("Couldn't start", "No microphone found.")
    assert preparing.retry.isVisibleTo(preparing)
    preparing.show_loading("Loading")
    assert not preparing.retry.isVisibleTo(preparing)


def test_live_page_waits_for_the_microphone_before_saying_listening(qtbot) -> None:
    """It said "Listening" at once, so on a slow start the first words were lost."""
    from throughline.settings.model import HotkeySettings
    from throughline.ui.pages.session import LivePage

    page = LivePage(HotkeySettings())
    qtbot.addWidget(page)
    page.set_starting()
    assert page.status.text() == "Getting ready…"
    assert not page.pause.isEnabled()
    page.set_listening()
    assert page.status.text() == "Listening"
    assert page.pause.isEnabled()


def test_live_page_adds_each_notice_once_below_the_first(qtbot) -> None:
    from throughline.settings.model import HotkeySettings
    from throughline.ui.pages.session import LivePage

    page = LivePage(HotkeySettings())
    qtbot.addWidget(page)
    page.show_error("Hotkeys need permission.")
    page.add_notice("Slide sync isn't allowed.")
    page.add_notice("Slide sync isn't allowed.")
    assert page.error.text() == "Hotkeys need permission.\n\nSlide sync isn't allowed."
    assert page.error.isVisibleTo(page)


def test_report_page_shows_headline_charts_and_jumps(qtbot) -> None:
    from dataclasses import replace

    from tests.ui.demo import demo_history_reports, demo_report
    from throughline.services.history import HistoryEntry
    from throughline.ui.pages.report import ReportPage, headline

    report = demo_report()
    history = [
        HistoryEntry(f"s{i}", started, r.deck_title, mode, 400, r.coverage_ratio, 140, 1.0, 0)
        for i, (started, mode, r) in enumerate(demo_history_reports()[:3])
    ]
    page = ReportPage()
    qtbot.addWidget(page)
    page.show_report(report, history, mode="rehearsal", started="2026-12-08 20:40", animate=False)
    assert page.headline.text() == "You covered 14 of 17 points."
    assert "must-say" in page.subline.text()
    assert page.ring.shown_value() == report.coverage_ratio
    assert page.wpm.value.text() == "143 wpm"
    assert len(page.coverage.rows()) == len(report.slides)
    assert len(page.missed_rows()) == 3
    assert page.trend_card.isVisibleTo(page)
    with qtbot.waitSignal(page.jump_requested) as jumped:
        page.missed_rows()[0].jump.click()
    assert jumped.args == [1]
    clean = replace(report, missed_must_say=(), missed_key=(), coverage_ratio=1.0)
    assert "Every key point landed" in headline(clean)[1]
    page.show_report(clean, history[:1], mode="live", animate=False)
    assert not page.trend_card.isVisibleTo(page)


def test_report_cards_keep_their_own_heights(qtbot) -> None:
    """Cards used to be paired in rows, so a short card stretched to its neighbour."""
    from tests.ui.demo import demo_report
    from throughline.ui.pages.report import ReportPage

    page = ReportPage()
    qtbot.addWidget(page)
    page.show_report(demo_report(), [], mode="rehearsal", animate=False)
    page.resize(1240, 1400)
    page.show()
    qtbot.waitUntil(lambda: page.columns.is_wide)
    for card in (page.fillers_card, page.tips_card):
        assert card.height() <= card.sizeHint().height() + 1
    assert page.fillers_card.height() < page.pace_card.height()
    page.resize(700, 1400)
    qtbot.waitUntil(lambda: not page.columns.is_wide)
    tops = [
        card.mapTo(page, card.rect().topLeft()).y()
        for card in (page.coverage_card, page.missed_card, page.pace_card, page.fillers_card)
    ]
    assert tops == sorted(tops)


def test_minute_ticks_land_on_whole_minutes() -> None:
    from throughline.ui.charts import minute_ticks

    assert minute_ticks(0.0, 330.0) == [0.0, 60.0, 120.0, 180.0, 240.0, 300.0]
    long_talk = minute_ticks(20.0, 1500.0)
    assert all(t % 300 == 0 for t in long_talk)
    assert len(long_talk) <= 6


def test_page_header_puts_buttons_under_a_narrow_title(qtbot) -> None:
    """Beside the title, buttons squeezed a narrow window's title into a thin column."""
    from throughline.ui.kit.buttons import Button
    from throughline.ui.shell import PageHeader

    header = PageHeader(
        "Cooler Cities with Street Trees",
        actions=[Button("Export"), Button("Rehearse again", variant="primary")],
    )
    qtbot.addWidget(header)
    header.resize(1000, 120)
    header.show()
    qtbot.waitUntil(lambda: not header.stacked)
    header.resize(420, 200)
    qtbot.waitUntil(lambda: header.stacked)
    assert header.action_bar.y() > header.title.y()
    # A short title leaves room beside it, as on the home page.
    header.set_title("Presentations")
    header.resize(950, 200)
    qtbot.waitUntil(lambda: not header.stacked)


def test_quiet_warning_waits_out_normal_pauses(qtbot) -> None:
    """It flashed in every pause between sentences, and stayed up while wrapping up."""
    from throughline.settings.model import HotkeySettings
    from throughline.ui.pages.session import QUIET_WARNING_MS, LivePage

    page = LivePage(HotkeySettings())
    qtbot.addWidget(page)
    page.show()
    page.set_listening()
    page.set_level(0.0)
    assert not page.quiet.isVisible()  # a pause, not a problem
    assert QUIET_WARNING_MS >= 5000
    page._quiet_timer.start(1)  # let the wait run out now
    qtbot.waitUntil(page.quiet.isVisible)
    page.set_level(0.0)
    assert page.quiet.isVisible()  # still quiet, still shown
    page.set_finishing()
    assert not page.quiet.isVisible()
    page.set_level(0.0)
    assert not page._quiet_timer.isActive()  # nothing to warn about any more
