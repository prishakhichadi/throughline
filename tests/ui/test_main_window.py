import pytest
from PySide6.QtWidgets import QWidget

from throughline.settings.model import SummaryProvider
from throughline.ui.app import show_main_window

pytestmark = pytest.mark.gui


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


def test_main_window_opens_filling_the_screen(qtbot) -> None:
    """It used to open at a fixed 1180 x 780, small and off-centre on most screens."""
    window = QWidget()
    qtbot.addWidget(window)
    show_main_window(window)
    qtbot.waitUntil(window.isVisible)
    assert window.isMaximized()
    window.showNormal()  # restoring gives most of the screen, centred
    area = window.screen().availableGeometry()
    assert window.width() >= area.width() * 0.8
    assert abs(window.geometry().center().x() - area.center().x()) <= 2
