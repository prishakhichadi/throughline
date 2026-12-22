import pytest
from PySide6.QtWidgets import QWidget

from throughline.ui.app import show_main_window

pytestmark = pytest.mark.gui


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
