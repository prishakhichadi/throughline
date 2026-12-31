"""The logo files on the website and README match the mark the app draws."""

from pathlib import Path

import pytest
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer
from pytestqt.qtbot import QtBot

from throughline.ui.shell import paint_mark

ROOT = Path(__file__).resolve().parents[2]
PX = 206


def _blank() -> QImage:
    image = QImage(PX, PX, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.black)
    return image


@pytest.mark.parametrize("logo", ["docs/images/mark.svg", "site/images/mark.svg"])
def test_logo_file_matches_the_mark(qtbot: QtBot, logo: str) -> None:
    rect = QRectF(0, 0, PX, PX)
    drawn, filed = _blank(), _blank()
    painter = QPainter(drawn)
    paint_mark(painter, rect)
    painter.end()
    renderer = QSvgRenderer(str(ROOT / logo))
    assert renderer.isValid()
    painter = QPainter(filed)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, rect)
    painter.end()

    off = 0
    for x in range(PX):
        for y in range(PX):
            a, b = drawn.pixelColor(x, y), filed.pixelColor(x, y)
            gaps = (a.red() - b.red(), a.green() - b.green(), a.blue() - b.blue())
            off += max(map(abs, gaps)) > 24
    # Edges may be smoothed a little differently; whole strokes may not differ.
    assert off < PX * PX * 0.002
