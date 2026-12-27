import ctypes
import types

import pytest
from PySide6.QtCore import Qt

from throughline.branding import WINDOWS_APP_USER_MODEL_ID
from throughline.ui import platform


def test_windows_gets_the_shortcuts_taskbar_identity(monkeypatch) -> None:
    seen: list[str] = []
    shell32 = types.SimpleNamespace(SetCurrentProcessExplicitAppUserModelID=seen.append)
    monkeypatch.setattr(ctypes, "windll", types.SimpleNamespace(shell32=shell32), raising=False)
    monkeypatch.setattr(platform, "current_platform", lambda: "win32")
    platform.set_windows_app_id()
    assert seen == [WINDOWS_APP_USER_MODEL_ID]


def test_taskbar_identity_is_left_alone_elsewhere(monkeypatch) -> None:
    monkeypatch.delattr(ctypes, "windll", raising=False)
    monkeypatch.setattr(platform, "current_platform", lambda: "darwin")
    platform.set_windows_app_id()  # no windll here: must not touch it


@pytest.mark.gui
def test_overlay_stays_up_while_another_app_presents(qtbot, monkeypatch) -> None:
    """macOS hid the overlay as soon as PowerPoint came to the front."""
    from throughline.ui import overlay as overlay_module
    from throughline.ui.overlay_model import MissedItem, OverlayState

    floated: list[object] = []
    monkeypatch.setattr(overlay_module, "float_over_full_screen", floated.append)
    overlay = overlay_module.OverlayWindow(overlay_module.OverlayOptions())
    qtbot.addWidget(overlay)
    assert overlay.testAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
    overlay.show()
    assert floated == [overlay]
    overlay.set_options(overlay_module.OverlayOptions(click_through=True))
    assert floated == [overlay, overlay]  # new flags make a new native window
    overlay.set_state(OverlayState(missed=(MissedItem("p", 1, "Costs"),)), 0.0)
    overlay._missed_pill.set_listed(0)  # as when the card has no room
    overlay._missed_pill.show_popup()
    popup = overlay._missed_pill.popup()
    assert floated[-1] is popup
    popup.close()


@pytest.mark.gui
def test_floating_is_skipped_without_a_mac_window(qtbot) -> None:
    from PySide6.QtWidgets import QWidget

    window = QWidget()
    qtbot.addWidget(window)
    if platform.QGuiApplication.platformName() != "cocoa":
        platform.float_over_full_screen(window)  # must not touch AppKit
