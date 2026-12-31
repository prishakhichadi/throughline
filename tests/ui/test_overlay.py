import html
import itertools

import pytest
from PySide6.QtCore import QRect, Qt

from throughline.settings.model import OverlayCorner, OverlaySettings
from throughline.ui.kit.text import FitLabel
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
