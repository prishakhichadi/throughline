import html
import itertools
from pathlib import Path

import pytest
from PySide6.QtCore import QRect, Qt

from throughline.paths import AppPaths
from throughline.settings.model import OverlayCorner, OverlaySettings, Settings, SummaryProvider
from throughline.settings.store import SettingsStore
from throughline.ui.components import FitLabel
from throughline.ui.overlay import SHADOW_PX, MissedPill, OverlayOptions, OverlayWindow
from throughline.ui.overlay_model import Indicator, MissedItem, OverlayState
from throughline.ui.tokens import SPACE

pytestmark = pytest.mark.gui


def _state(**changes) -> OverlayState:
    base = OverlayState(
        indicator=Indicator.LISTENING,
        slide_number=2,
        slide_count=5,
        current="Trees cool the streets around them.",
        upcoming="They cost three hundred dollars.",
        missed=(MissedItem("s0.n1", 1, "Cities are hotter"),),
    )
    from dataclasses import replace

    return replace(base, **changes)


def test_overlay_renders_state(qtbot) -> None:
    overlay = OverlayWindow(OverlayOptions(rehearsal=True))
    qtbot.addWidget(overlay)
    overlay.set_state(_state(), 0.0)
    assert overlay._current.text() == "Trees cool the streets around them."
    assert overlay._next.text() == "Next  ·  They cost three hundred dollars."
    assert overlay._missed_pill.text() == "1 to revisit"
    assert overlay._missed_pill.items()[0].text == "Cities are hotter"
    assert overlay._progress.segments() == 5
    overlay.set_state(_state(transcript="and trees cool the streets"), 0.0)
    assert "trees cool the streets" in overlay._details.text()


def test_overlay_missed_pill_lists_points_on_hover(qtbot) -> None:
    overlay = OverlayWindow(OverlayOptions())
    qtbot.addWidget(overlay)
    overlay.show()
    overlay.set_state(_state(), 0.0)
    overlay._missed_pill.set_listed(0)  # as when the card has no room
    overlay._missed_pill.show_popup()
    popup = overlay._missed_pill.popup()
    assert popup is not None
    assert popup.isVisible()
    texts = [w.text() for w in popup.findChildren(type(overlay._status))]
    assert any("Cities are hotter" in t for t in texts)
    overlay.hide()
    assert not popup.isVisible()


LONG_POINTS = tuple(
    MissedItem(f"p{i}", 1 + i // 3, text)
    for i, text in enumerate(
        (
            "Rejected by the ego because they do not fit the persona",
            "Devil, demons, monsters and the enemy.",
            "Unacceptable qualities of one's own personality are attributed to others.",
            "Strong irritation towards someone often points to our own shadow.",
            "A student who calls everyone a show-off may be denying his need for recognition.",
            "Leaders blame one group for the troubles of a whole country.",
            "Prejudice grows from what we refuse to see in ourselves.",
        )
    )
)


def test_missed_popup_gives_every_wrapped_point_its_full_height(qtbot) -> None:
    """Long points were squashed over each other, worst when the list grew while open."""
    from PySide6.QtWidgets import QLabel

    pill = MissedPill(12)
    qtbot.addWidget(pill)
    pill.set_items(LONG_POINTS[:3])
    pill.show_popup()
    popup = pill.popup()
    assert popup is not None
    qtbot.addWidget(popup)
    for items in (LONG_POINTS[:3], LONG_POINTS):
        pill.set_items(items)
        qtbot.wait(50)
        rows = [w for w in popup.findChildren(QLabel) if w.isVisible()]
        assert len(rows) >= 4
        for row in rows:
            assert row.height() >= row.heightForWidth(row.width()), row.text()


def test_hovering_the_pill_lists_the_points_beyond_the_card(qtbot) -> None:
    from PySide6.QtWidgets import QLabel

    points = tuple(MissedItem(f"p{i}", i, f"Point {i}") for i in range(1, 14))
    overlay = OverlayWindow(OverlayOptions(rehearsal=True, reduced_motion=True))
    qtbot.addWidget(overlay)
    overlay.place(None, None)
    overlay.show()
    # The offscreen test screen is small: give the card the height it needs.
    overlay.resize(640, 700)
    overlay.set_state(_state(missed=points), 0.0)
    assert overlay._ghost.text().count("Slide ") == 10
    overlay._missed_pill.enterEvent(None)  # type: ignore[arg-type]
    popup = overlay._missed_pill.popup()
    assert popup is not None
    assert popup.isVisible()
    texts = [w.text() for w in popup.findChildren(QLabel) if w.isVisible()]
    assert texts == [
        "Also to revisit",
        "Slide 3  ·  Point 3",
        "Slide 2  ·  Point 2",
        "Slide 1  ·  Point 1",
    ]
    overlay.set_state(_state(missed=points[3:]), 1.0)  # the card now lists them all
    assert not popup.isVisible()


def test_presenting_lists_the_five_most_important_points(qtbot) -> None:
    """Ten points are too many to take in mid-talk, and a minor recent one could
    push a must-say point off the card."""
    points = (
        MissedItem("must", 1, "Must say", 0.4, must_say=True),
        MissedItem("key", 1, "Key", 0.9),
        *(MissedItem(f"p{i}", 2, f"Minor {i}", 0.5) for i in range(1, 6)),
    )
    overlay = OverlayWindow(OverlayOptions(rehearsal=False, reduced_motion=True))
    qtbot.addWidget(overlay)
    overlay.place(None, None)
    overlay.show()
    overlay.resize(640, 700)  # the offscreen test screen is small
    overlay.set_state(_state(missed=points), 0.0)
    text = overlay._ghost.text()
    order = [text.index(t) for t in ("Must say", "Key", "Minor 5", "Minor 4", "Minor 3")]
    assert order == sorted(order)
    assert text.count("Slide ") == 5
    assert [m.text for m in overlay._missed_pill.unlisted()] == ["Minor 2", "Minor 1"]


def test_popup_never_outgrows_the_screen(qtbot) -> None:
    pill = MissedPill(12)
    qtbot.addWidget(pill)
    pill.set_items(LONG_POINTS * 8)
    pill.show_popup()
    popup = pill.popup()
    assert popup is not None
    qtbot.addWidget(popup)
    assert pill.screen().availableGeometry().contains(popup.geometry().bottomLeft())
    assert popup.height() <= pill.screen().availableGeometry().height()


def test_overlay_compact_and_live_hide_details(qtbot) -> None:
    overlay = OverlayWindow(OverlayOptions(rehearsal=False, compact=True))
    qtbot.addWidget(overlay)
    overlay.show()
    overlay.set_state(_state(), 0.0)
    assert not overlay._next.isVisible()
    assert not overlay._details.isVisible()
    assert overlay._missed_pill.isVisible()


def test_overlay_ghost_card_shows_and_clears(qtbot) -> None:
    overlay = OverlayWindow(OverlayOptions(reduced_motion=True))
    qtbot.addWidget(overlay)
    overlay.show()
    overlay.set_state(
        _state(ghost_lines=("Mention the cost",), ghost_provider="Cloud", ghost_until=20.0),
        0.0,
    )
    assert overlay._ghost.isVisible()
    assert "Mention the cost" in overlay._ghost.text()
    overlay.set_state(_state(missed=()), 1.0)
    assert not overlay._ghost.isVisible()


def test_missed_points_stay_on_the_overlay_without_hovering(qtbot) -> None:
    """Missed points were only listed when hovering the pill, so a presenter had
    to reach for the laptop mid-talk to see what they skipped."""
    overlay = OverlayWindow(OverlayOptions(rehearsal=False, reduced_motion=True))
    qtbot.addWidget(overlay)
    overlay.resize(640, 240)
    overlay.show()
    overlay.set_state(_state(), 0.0)
    assert overlay._ghost.isVisible()
    assert "Slide 1  ·  Cities are hotter" in overlay._ghost.text()
    assert "To revisit" in overlay._ghost.text()
    assert overlay._current.isVisible()
    overlay.set_state(_state(missed=()), 1.0)  # the presenter went back and covered it
    assert not overlay._ghost.isVisible()


def test_points_to_revisit_return_after_a_summary_fades(qtbot) -> None:
    overlay = OverlayWindow(OverlayOptions(reduced_motion=True))
    qtbot.addWidget(overlay)
    overlay.resize(640, 240)
    overlay.show()
    overlay.set_state(
        _state(ghost_lines=("Mention the cost",), ghost_provider="Cloud", ghost_until=20.0),
        0.0,
    )
    assert "Cloud summary" in overlay._ghost.text()
    overlay._ghost_timer.start(1)  # let the summary's time run out now
    qtbot.waitUntil(lambda: "To revisit" in overlay._ghost.text())
    assert overlay._ghost.isVisible()
    assert "Mention the cost" not in overlay._ghost.text()


@pytest.mark.parametrize("rehearsal", [True, False])
def test_card_grows_to_show_missed_points_in_full(qtbot, rehearsal) -> None:
    """The list was cut to one shortened row per point, or replaced by a local
    summary, so reading it meant hovering the pill mid-talk."""
    overlay = OverlayWindow(OverlayOptions(rehearsal=rehearsal, reduced_motion=True))
    qtbot.addWidget(overlay)
    overlay.place(None, None)
    overlay.show()
    home = overlay.geometry()
    overlay.set_state(
        _state(
            missed=LONG_POINTS[:4],
            ghost_lines=("Devil, demons",),
            ghost_provider="Local",
            ghost_until=20.0,
        ),
        0.0,
    )
    qtbot.wait(50)
    assert overlay._panel == "revisit"
    assert overlay._ghost.max_lines is None  # wrapped, not cut off
    for item in LONG_POINTS[:4]:
        assert item.text.rstrip(".") in html.unescape(overlay._ghost.text())
    assert overlay._current.isVisible()
    assert overlay.height() > home.height()
    assert overlay.geometry().topLeft() == home.topLeft()
    assert overlay.home_geometry() == home  # what gets saved
    rows = sorted(_visible_rows(overlay), key=QRect.top)
    for upper, lower in itertools.pairwise(rows):
        assert upper.bottom() < lower.top()
    overlay._missed_pill.enterEvent(None)  # type: ignore[arg-type]
    assert overlay._missed_pill.popup() is None  # hovering must not cover the list
    overlay.set_state(_state(missed=()), 1.0)
    assert overlay.geometry() == home


def test_card_at_the_bottom_grows_upwards(qtbot) -> None:
    overlay = OverlayWindow(OverlayOptions(reduced_motion=True))
    qtbot.addWidget(overlay)
    overlay.place(None, None, OverlayCorner.BOTTOM_RIGHT)
    overlay.show()
    home = overlay.geometry()
    overlay.set_state(_state(missed=LONG_POINTS[:3]), 0.0)
    assert overlay.geometry().bottom() == home.bottom()
    assert overlay.geometry().top() < home.top()
    assert overlay.home_geometry() == home
    overlay.set_state(_state(missed=()), 1.0)
    assert overlay.geometry() == home


def test_pill_still_opens_the_list_when_the_card_has_no_room(qtbot, monkeypatch) -> None:
    monkeypatch.setattr(OverlayWindow, "_sync_growth", lambda self: None)  # a full screen
    overlay = OverlayWindow(OverlayOptions(reduced_motion=True))
    qtbot.addWidget(overlay)
    overlay.resize(560, 168)
    overlay.show()
    overlay.set_state(_state(missed=LONG_POINTS), 0.0)
    overlay._missed_pill.enterEvent(None)  # type: ignore[arg-type]
    popup = overlay._missed_pill.popup()
    assert popup is not None
    assert popup.isVisible()


def test_overlay_options_and_navigation(qtbot) -> None:
    overlay = OverlayWindow(OverlayOptions())
    qtbot.addWidget(overlay)
    overlay.set_options(
        OverlayOptions(opacity=0.5, click_through=True, privacy_label="Cloud summary on")
    )
    assert overlay.card_opacity() == pytest.approx(0.85)  # half way above the floor
    assert overlay.windowOpacity() == pytest.approx(1.0)  # text stays crisp
    assert overlay.windowFlags() & Qt.WindowType.WindowTransparentForInput
    assert overlay._privacy.text() == "Cloud summary on"
    with qtbot.waitSignal(overlay.navigate) as blocker:
        qtbot.keyClick(overlay, Qt.Key.Key_Right)
    assert blocker.args == [1]


def test_overlay_place_falls_back_to_visible_area(qtbot) -> None:
    overlay = OverlayWindow(OverlayOptions())
    qtbot.addWidget(overlay)
    overlay.place(QRect(-99999, -99999, 500, 150), "missing-screen")
    screen = overlay.screen().availableGeometry()
    assert screen.contains(overlay.geometry().topLeft())


@pytest.mark.parametrize("corner", list(OverlayCorner))
def test_new_overlay_sits_in_a_corner_not_the_middle(qtbot, corner) -> None:
    """A new overlay opened in the top middle of the screen, over the slides."""
    overlay = OverlayWindow(OverlayOptions())
    qtbot.addWidget(overlay)
    overlay.place(None, None, corner)
    area = overlay.screen().availableGeometry()
    card = overlay.geometry().adjusted(SHADOW_PX, SHADOW_PX, -SHADOW_PX, -SHADOW_PX)
    margin = max(SPACE.lg, SHADOW_PX)
    if corner.value.endswith("right"):
        assert area.right() - card.right() == margin
    elif corner.value.endswith("left"):
        assert card.left() - area.left() == margin
    if corner.value.startswith("top"):
        assert card.top() - area.top() == margin
    else:
        assert area.bottom() - card.bottom() == margin
    assert OverlaySettings().corner is OverlayCorner.TOP_RIGHT


def test_smallest_overlay_never_cuts_off_the_missed_pill(qtbot) -> None:
    """The status row left out the dot's width, so "1 to revisit" was clipped."""
    overlay = OverlayWindow(OverlayOptions(rehearsal=True))
    qtbot.addWidget(overlay)
    overlay.resize(300, 0)  # as small as the overlay will go
    overlay.show()
    overlay.set_state(_state(), 0.0)
    qtbot.wait(50)
    pill = overlay._missed_pill
    assert pill.isVisible()
    assert pill.width() >= pill.sizeHint().width()


def test_fit_label_shrinks_long_text(qtbot) -> None:
    widget = FitLabel(max_px=40, min_px=12)
    qtbot.addWidget(widget)
    widget.resize(200, 60)
    widget.setText("short")
    big = widget.font().pixelSize()
    widget.setText("a much longer sentence that will never fit at forty pixels " * 2)
    assert widget.font().pixelSize() < big
    assert widget.font().pixelSize() >= 12


@pytest.fixture
def app_env(tmp_path: Path):
    paths = AppPaths(tmp_path / "data", tmp_path / "cache", tmp_path / "logs")
    store = SettingsStore(paths.settings_file)
    return paths, store, Settings(onboarding_complete=True)


def test_main_window_opens_sample_and_marks_must_say(qtbot, app_env) -> None:
    from throughline.ui.main_window import MainWindow, sample_deck_path

    paths, store, settings = app_env
    window = MainWindow(settings, store, paths, reduced_motion=True)
    qtbot.addWidget(window)
    window.open_deck(sample_deck_path())
    assert window._pages.currentWidget() is window._review
    row = window._review.rows()[0]
    row.star.set_checked(True)
    assert window._deck.point(row.point_id).must_say
    assert row.badge_text() == "Must say"
    row.star.set_checked(False)
    assert not window._deck.point(row.point_id).must_say
    assert len(window._review.thumbs()) == len(window._deck.slides)


def test_main_window_rejects_unsupported_file(qtbot, app_env, tmp_path) -> None:
    from throughline.ui.main_window import MainWindow

    paths, store, settings = app_env
    window = MainWindow(settings, store, paths, reduced_motion=True)
    qtbot.addWidget(window)
    window.show()
    bad = tmp_path / "talk.key"
    bad.write_bytes(b"x")
    window.open_deck(bad)
    (toast,) = window.toasts.toasts()
    assert "Keynote" in toast.body.text()
    assert window._pages.currentWidget() is window._home


def test_privacy_badge_reflects_cloud_setting(qtbot, app_env) -> None:
    from throughline.ui.main_window import MainWindow

    paths, store, settings = app_env
    cloud = settings.model_copy(
        update={
            "privacy": settings.privacy.model_copy(
                update={"summary_provider": SummaryProvider.OPENAI}
            )
        }
    )
    window = MainWindow(cloud, store, paths, reduced_motion=True)
    qtbot.addWidget(window)
    assert window._privacy_badge.text() == "Cloud summaries on"


def test_settings_dialog_round_trip(qtbot) -> None:
    from throughline.ui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(Settings())
    qtbot.addWidget(dialog)
    dialog._opacity.setValue(60)
    dialog._compact.setChecked(True)
    dialog._hotkey_fields["next_slide"].setText("<ctrl>+<alt>+n")
    dialog._updates.setChecked(False)
    dialog._save()
    result = dialog.result_settings()
    assert result.overlay.opacity == pytest.approx(0.6)
    assert result.overlay.compact
    assert result.hotkeys.next_slide == "<ctrl>+<alt>+n"
    assert not result.check_for_updates


def test_settings_dialog_blocks_english_model_for_other_language(qtbot, monkeypatch) -> None:
    from throughline.ui.kit.feedback import Dialog
    from throughline.ui.settings_dialog import SettingsDialog

    shown = []
    monkeypatch.setattr(Dialog, "inform", lambda *args, **kwargs: shown.append(args))
    dialog = SettingsDialog(Settings())
    qtbot.addWidget(dialog)
    dialog._language.setCurrentIndex(dialog._language.findData("es"))
    dialog._save()
    assert shown
    assert dialog.result() == 0
    assert dialog.result_settings().speech.language == "en"


def test_settings_search_filters_rows_and_preview_follows_overlay(qtbot) -> None:
    from throughline.ui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(Settings())
    qtbot.addWidget(dialog)
    dialog.search.setText("opacity")
    visible = [s.key for s in dialog.sections if s.isVisibleTo(dialog)]
    assert visible == ["overlay"]
    overlay = dialog.sections[2]
    assert [r.title_text for r in overlay.rows if r.isVisibleTo(dialog)] == ["Opacity"]
    dialog.search.setText("zzz no such thing")
    assert dialog.no_results.isVisibleTo(dialog)
    dialog.search.setText("")
    assert all(s.isVisibleTo(dialog) for s in dialog.sections)
    dialog._opacity.setValue(50)
    dialog._compact.setChecked(True)
    assert dialog.preview.opacity == 0.5
    assert dialog.preview.compact


def test_home_shows_decks_from_history(qtbot, app_env, tmp_path) -> None:
    from tests.ui.demo import demo_report
    from throughline.services.history import SessionHistory
    from throughline.ui.main_window import MainWindow, sample_deck_path

    paths, store, settings = app_env
    history = SessionHistory(paths.history)
    history.save(
        "a", "2026-12-01 10:00", "rehearsal", demo_report(), deck_path=str(sample_deck_path())
    )
    history.save(
        "b", "2026-12-02 10:00", "live", demo_report(), deck_path=str(tmp_path / "gone.pptx")
    )
    window = MainWindow(settings, store, paths, reduced_motion=True)
    qtbot.addWidget(window)
    window.show()
    (card,) = window._home.deck_cards()
    assert card.summary.sessions == 2
    assert card.summary.path.endswith("gone.pptx")
    card.clicked.emit()
    assert window.toasts.toasts()
    assert window._pages.currentWidget() is window._home
    window._home.deck_requested.emit(str(sample_deck_path()), "Sample")
    assert window._pages.currentWidget() is window._review
    assert window._sidebar.item("editor").isEnabled()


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


def test_onboarding_steps_and_finish(qtbot, monkeypatch, tmp_path) -> None:
    from throughline.paths import AppPaths
    from throughline.ui import onboarding as module

    monkeypatch.setattr(module, "list_input_devices", lambda: [])
    monkeypatch.setattr(module.Onboarding, "_open_microphone", lambda self: None)
    paths = AppPaths(tmp_path / "d", tmp_path / "c", tmp_path / "l")
    wizard = module.Onboarding(Settings(), paths)
    qtbot.addWidget(wizard)
    assert wizard.steps.index() == 0
    wizard._go(3)
    assert wizard.steps.index() == 3
    wizard._go(4)
    assert wizard.steps.index() == 4
    wizard._finish_with_sample()
    assert wizard.wants_sample
    assert wizard.result_settings().onboarding_complete


def test_main_window_shortcuts_and_palette_commands(qtbot, app_env) -> None:
    from throughline.ui.main_window import MainWindow, sample_deck_path

    paths, store, settings = app_env
    # Without the Mac menu bar, which takes these keys over (see test_menubar.py).
    window = MainWindow(settings, store, paths, reduced_motion=True, native_menus=False)
    qtbot.addWidget(window)
    assert {"Ctrl+K", "Ctrl+O", "Ctrl+Return", "Ctrl+,"} <= set(window.shortcut_keys())
    titles = [c.title for c in window.commands()]
    assert "New presentation" in titles
    assert "Start rehearsal" not in titles
    window.open_deck(sample_deck_path())
    titles = [c.title for c in window.commands()]
    assert "Start rehearsal" in titles
    assert "Go to Script" in titles


def test_minute_ticks_land_on_whole_minutes() -> None:
    from throughline.ui.charts import minute_ticks

    assert minute_ticks(0.0, 330.0) == [0.0, 60.0, 120.0, 180.0, 240.0, 300.0]
    long_talk = minute_ticks(20.0, 1500.0)
    assert all(t % 300 == 0 for t in long_talk)
    assert len(long_talk) <= 6


def _visible_rows(overlay: OverlayWindow) -> list[QRect]:
    rows = [overlay._current, overlay._next, overlay._ghost, overlay._details, overlay._progress]
    return [w.geometry() for w in rows if w.isVisible()]


@pytest.mark.parametrize("size", [(640, 240), (560, 168), (300, 0)])
def test_overlay_rows_never_overlap_when_a_summary_appears(qtbot, size) -> None:
    """A recovery summary in a small overlay used to draw over the "Heard" line."""
    overlay = OverlayWindow(OverlayOptions(rehearsal=True))
    qtbot.addWidget(overlay)
    overlay.resize(*size)  # (300, 0): as small as the overlay will go
    overlay.show()
    state = _state(
        current="Devil, demons, monsters and the enemy.",
        upcoming="We see it in other people.",
        transcript="images of the shadow include devil, demons, monsters and the enemy",
        ghost_lines=(
            "“Everyone carries a shadow” (Jung, 1938)",
            "Less it is lived consciously, darker and denser it becomes",
        ),
        ghost_provider="Local",
        ghost_until=10.0,
    )
    overlay.set_state(state, 0.0)
    qtbot.wait(50)
    rows = sorted(_visible_rows(overlay), key=QRect.top)
    assert overlay._ghost.isVisible()  # the summary is what matters most right now
    for upper, lower in itertools.pairwise(rows):
        assert upper.bottom() < lower.top(), (upper, lower)
    card = overlay.card_rect().toRect()
    assert all(card.contains(row) for row in rows)
    # Only the smallest overlay gives the current point's place to the summary.
    assert overlay._current.isVisible() or size != (640, 240)
    overlay._ghost_timer.start(1)  # the summary fades; the list gives way if needed
    qtbot.waitUntil(lambda: overlay._panel == "revisit")
    qtbot.wait(50)  # let the layout settle, as after the summary appeared
    assert overlay._current.isVisible()
    status = [
        w
        for w in (overlay._dot, overlay._status, overlay._slide, overlay._missed_pill)
        if w.isVisible()
    ]
    assert overlay._missed_pill in status
    for widget in status:  # nothing in the status row is cut off
        assert widget.width() >= widget.sizeHint().width(), widget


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


def test_overlay_preview_draws_the_real_overlay(qtbot) -> None:
    """The preview used to be a hand-painted copy that drifted from the overlay."""
    from throughline.ui.settings_dialog import OverlayPreview

    preview = OverlayPreview()
    qtbot.addWidget(preview)
    preview.set_values(opacity=0.9, text_scale=1.0, compact=False)
    normal = preview.overlay_image().toImage()
    assert not preview._overlay.isVisible()
    assert preview._overlay._current.text().startswith("Cities run up")
    preview.set_values(opacity=0.9, text_scale=1.4, compact=False)
    bigger = preview.overlay_image().toImage()
    assert bigger != normal
    preview.set_values(opacity=0.9, text_scale=1.0, compact=True)
    assert preview.overlay_image().toImage() != normal


def test_onboarding_back_label_lines_up_with_the_heading(qtbot, monkeypatch, tmp_path) -> None:
    """The ghost Back button's label sat 17 px in from the content edge."""
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QLabel

    from throughline.paths import AppPaths
    from throughline.ui import onboarding as module
    from throughline.ui.kit.buttons import Button

    monkeypatch.setattr(module, "list_input_devices", lambda: [])
    monkeypatch.setattr(module.Onboarding, "_open_microphone", lambda self: None)
    wizard = module.Onboarding(Settings(), AppPaths(tmp_path / "d", tmp_path / "c", tmp_path / "l"))
    qtbot.addWidget(wizard)
    wizard.resize(760, 600)
    wizard.show()
    wizard._go(1)
    qtbot.wait(20)
    page = wizard._pages.currentWidget()
    back = next(b for b in page.findChildren(Button) if b.text() == "Back")
    heading = next(q for q in page.findChildren(QLabel) if q.text() == "Check your microphone")
    back_text_x = back.mapTo(wizard, QPoint(back.text_inset, 0)).x()
    assert back_text_x == heading.mapTo(wizard, QPoint(0, 0)).x()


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


def test_app_icon_is_the_mark_at_desktop_sizes(qapp) -> None:
    """It was a theme "microphone" icon, which macOS and Windows don't have."""
    from PySide6.QtCore import QSize

    from throughline.ui.shell import app_icon

    icon = app_icon()
    assert not icon.isNull()
    assert QSize(16, 16) in icon.availableSizes()
    assert QSize(256, 256) in icon.availableSizes()
    image = icon.pixmap(256).toImage()
    assert image.pixelColor(0, 0).alpha() == 0  # the grid's margin
    assert image.pixelColor(128, 60).alpha() == 255  # the tile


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


def test_a_starred_point_is_still_starred_after_reopening_the_app(qtbot, app_env) -> None:
    from throughline.ui.main_window import MainWindow

    paths, store, settings = app_env
    script = paths.data.parent / "talk.txt"
    script.write_text("Trees cool the streets.\n\nOne tree costs three hundred dollars.\n")
    first = MainWindow(settings, store, paths, reduced_motion=True)
    qtbot.addWidget(first)
    first.open_deck(script)
    assert first._deck is not None
    point = first._deck.points[-1]
    first._on_must_say(point.id, True)
    again = MainWindow(settings, store, paths, reduced_motion=True)
    qtbot.addWidget(again)
    again.open_deck(script)
    assert again._deck is not None
    assert [p.text for p in again._deck.points if p.must_say] == [point.text]
