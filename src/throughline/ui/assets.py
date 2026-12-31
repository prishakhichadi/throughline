"""Bundled fonts and icons.

Fonts: *Inter* for everything set in a proportional face (SIL Open Font License),
and the system's own monospace for small labels and figures, so none is bundled.
Icons: *Lucide* (ISC), drawn at one stroke weight and tinted from the
design tokens at render time. Licences sit next to the files in ``resources/``.
"""

from __future__ import annotations

import logging
from functools import cache
from importlib import resources
from typing import Final

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QFont, QFontDatabase, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

logger = logging.getLogger(__name__)

UI_FAMILY: Final = "Inter"
DISPLAY_TRACKING: Final = -0.035
"""Display sizes are set tight, as a fraction of the size (-3.5 % of an em)."""
MONO_TRACKING: Final = 0.08
"""Monospaced labels are tracked out: 8 % of an em."""
ICON_STROKE: Final = 1.75
"""One stroke weight for every icon (Lucide's default is 2, which reads heavy at 16 px)."""

_FONT_FILES: Final = (
    "Inter-Regular.ttf",
    "Inter-Medium.ttf",
    "Inter-SemiBold.ttf",
    "Inter-Bold.ttf",
)


def _resource(*parts: str) -> bytes:
    # One part at a time: the packaged app's resource paths take a single part
    # per joinpath on Python 3.11, and joining two at once crashed it on launch.
    path = resources.files("throughline.resources")
    for part in parts:
        path = path.joinpath(part)
    return path.read_bytes()


def load_fonts() -> bool:
    """Register the bundled fonts with Qt. Returns False if any failed to load."""
    ok = True
    for name in _FONT_FILES:
        try:
            data = _resource("fonts", name)
        except OSError:
            logger.warning("Bundled font %s is missing", name)
            ok = False
            continue
        if QFontDatabase.addApplicationFontFromData(QByteArray(data)) < 0:
            logger.warning("Qt could not load the bundled font %s", name)
            ok = False
    return ok


def ui_font(px: int, weight: QFont.Weight = QFont.Weight.Normal, *, tabular: bool = False) -> QFont:
    font = QFont(UI_FAMILY)
    font.setPixelSize(px)
    font.setWeight(weight)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    if tabular:
        font.setFeature(QFont.Tag("tnum"), 1)
    return font


def display_font(px: int) -> QFont:
    """Headlines: Inter Bold, set tight so large sizes hold together."""
    font = ui_font(px, QFont.Weight.Bold)
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, round(px * DISPLAY_TRACKING, 2))
    return font


_MONO_FALLBACKS: Final = (
    "Cascadia Mono",
    "Consolas",
    "Menlo",
    "DejaVu Sans Mono",
    "Liberation Mono",
    "Courier New",
)


@cache
def _mono_family() -> str:
    """The system's monospace family, or a known one if it names a missing font.

    Some platforms report a generic name ("monospace") the font database doesn't
    have, and Qt's fallback for it can be proportional, so the labels lost their
    fixed width.
    """
    system = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont).family()
    available = set(QFontDatabase.families())
    for family in (system, *_MONO_FALLBACKS):
        if family in available and QFontDatabase.isFixedPitch(family):
            return family
    return system


def mono_font(px: int, weight: QFont.Weight = QFont.Weight.Medium) -> QFont:
    """Small uppercase labels, counters and figures: the system monospace, tracked out."""
    font = QFont(_mono_family())
    font.setPixelSize(px)
    font.setWeight(weight)
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, round(px * MONO_TRACKING, 2))
    return font


@cache
def _svg(name: str) -> str:
    return _resource("icons", f"{name}.svg").decode("utf-8")


def icon_names() -> list[str]:
    folder = resources.files("throughline.resources").joinpath("icons")
    return sorted(p.name[:-4] for p in folder.iterdir() if p.name.endswith(".svg"))


@cache
def _renderer(name: str, color: str, stroke: float) -> QSvgRenderer:
    svg = _svg(name).replace("currentColor", color)
    svg = svg.replace('stroke-width="2"', f'stroke-width="{stroke}"')
    return QSvgRenderer(QByteArray(svg.encode("utf-8")))


def icon_pixmap(name: str, color: str, size: int = 16, *, ratio: float = 2.0) -> QPixmap:
    """The icon tinted ``color`` (``#RRGGBB``) at ``size`` logical pixels."""
    pixmap = QPixmap(round(size * ratio), round(size * ratio))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    _renderer(name, color, ICON_STROKE).render(painter, QRectF(pixmap.rect()))
    painter.end()
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def icon(name: str, color: str, size: int = 16, *, disabled: str | None = None) -> QIcon:
    result = QIcon()
    result.addPixmap(icon_pixmap(name, color, size), QIcon.Mode.Normal)
    if disabled:
        result.addPixmap(icon_pixmap(name, disabled, size), QIcon.Mode.Disabled)
    return result


def paint_icon(painter: QPainter, name: str, color: str, rect: QRectF) -> None:
    """Draw an icon straight into a custom-painted widget."""
    _renderer(name, color, ICON_STROKE).render(painter, rect)
