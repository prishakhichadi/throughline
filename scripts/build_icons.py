"""Render the app icon and logo from the brand mark.

Writes packaging/icons/Throughline.{icns,ico,png} and the logo as SVG for the
README (docs/images/mark.svg) and the website (site/images/mark.svg, also its
favicon).

    QT_QPA_PLATFORM=offscreen uv run python scripts/build_icons.py

The mark is drawn by ``throughline.ui.shell.paint_mark``, so the icon and the
sidebar always match. The macOS icon follows Apple's app-icon grid: an 824 px
tile centred on a 1024 px canvas with a soft shadow beneath. ``iconutil`` (macOS
only) builds the .icns; the .ico and .png are written everywhere.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from throughline.ui.shell import (  # noqa: E402
    MARK_INK,
    MARK_PLACE,
    MARK_THREAD,
    MARK_UNITS,
    mark_wave,
    paint_mark,
)

OUT = ROOT / "packaging" / "icons"
CANVAS = 1024
TILE = 824
"""Apple's grid: the body of a macOS app icon is 824 of 1024 px."""
SHADOW_PX = 28
ICONSET = (16, 32, 64, 128, 256, 512, 1024)
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)


def render(size: int, *, shadow: bool) -> QImage:
    """The icon at ``size`` px square, on a transparent background."""
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    scale = size / CANVAS
    tile = TILE * scale
    left = (size - tile) / 2
    top = left - (SHADOW_PX * scale if shadow else 0) / 2
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    if shadow:
        # Layered, offset downwards, fading out: the soft shadow macOS icons carry.
        painter.setPen(Qt.PenStyle.NoPen)
        for i in range(12, 0, -1):
            spread = i * SHADOW_PX * scale / 12
            alpha = 0.011 * (13 - i)
            painter.setBrush(QColor(10, 11, 16, round(255 * alpha)))
            radius = tile * 6 / 22 + spread
            painter.drawRoundedRect(
                QRectF(
                    left - spread,
                    top - spread + SHADOW_PX * scale * 0.6,
                    tile + 2 * spread,
                    tile + 2 * spread,
                ),
                radius,
                radius,
            )
    paint_mark(painter, QRectF(left, top, tile, tile))
    painter.end()
    return image


def build_icns(out: Path) -> bool:
    if shutil.which("iconutil") is None:
        print("iconutil not found (macOS only): skipped the .icns")
        return False
    with tempfile.TemporaryDirectory() as tmp:
        iconset = Path(tmp) / "Throughline.iconset"
        iconset.mkdir()
        for size in ICONSET[:-1]:
            render(size, shadow=True).save(str(iconset / f"icon_{size}x{size}.png"))
            render(size * 2, shadow=True).save(str(iconset / f"icon_{size}x{size}@2x.png"))
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(out)], check=True)
    return True


def build_ico(out: Path) -> None:
    from PIL import Image

    big = Path(tempfile.mkstemp(suffix=".png")[1])
    try:
        # Windows draws no tile shadow of its own, but a flush tile looks cramped
        # in Explorer: keep the grid's margin, drop the shadow.
        render(256, shadow=False).save(str(big))
        Image.open(big).save(out, sizes=[(s, s) for s in ICO_SIZES])
    finally:
        big.unlink(missing_ok=True)


LOGO_TARGETS = (ROOT / "docs" / "images" / "mark.svg", ROOT / "site" / "images" / "mark.svg")
LOGO_PX = 220


def logo_svg() -> str:
    """The mark as an SVG, the tile filling the canvas (no icon grid margin).

    Written by hand from the mark's own path and colours: Qt's SVG writer drops
    gradients on strokes, which turned the wave and the rim black. A test holds
    this file to what ``paint_mark`` draws.
    """
    path = mark_wave()
    points = [path.elementAt(i) for i in range(path.elementCount())]
    wave = "M" + " L".join(f"{p.x:.1f},{p.y:.1f}" for p in points)  # type: ignore[attr-defined]
    size, radius = MARK_UNITS, MARK_UNITS * 0.2257
    tile = f'width="{size:g}" height="{size:g}" rx="{radius:.1f}"'
    rim = f'x="3" y="3" width="{size - 6:g}" height="{size - 6:g}" rx="{radius - 3:.1f}"'
    down = f'gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="0" y2="{size:g}"'
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{LOGO_PX}" height="{LOGO_PX}" \
viewBox="0 0 {size:g} {size:g}">
<title>Throughline</title>
<defs>
<linearGradient id="ink" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="{size * 0.3:g}" \
y2="{size:g}">
<stop offset="0" stop-color="{MARK_INK[0]}"/><stop offset="1" stop-color="{MARK_INK[1]}"/>
</linearGradient>
<linearGradient id="sheen" {down}>
<stop offset="0" stop-color="#fff" stop-opacity=".102"/>
<stop offset=".45" stop-color="#fff" stop-opacity="0"/>
</linearGradient>
<linearGradient id="rim" {down}>
<stop offset="0" stop-color="#fff" stop-opacity=".22"/>
<stop offset="1" stop-color="#fff" stop-opacity=".051"/>
</linearGradient>
<linearGradient id="thread" gradientUnits="userSpaceOnUse" x1="140" y1="0" x2="680" y2="0">
<stop offset="0" stop-color="{MARK_THREAD[0]}"/>
<stop offset=".5" stop-color="{MARK_THREAD[1]}"/>
<stop offset="1" stop-color="{MARK_THREAD[2]}"/>
</linearGradient>
<radialGradient id="glow" gradientUnits="userSpaceOnUse" cx="670" cy="412" r="128">
<stop offset="0" stop-color="{MARK_PLACE}" stop-opacity=".502"/>
<stop offset="1" stop-color="{MARK_PLACE}" stop-opacity="0"/>
</radialGradient>
</defs>
<rect {tile} fill="url(#ink)"/>
<rect {tile} fill="url(#sheen)"/>
<rect {rim} fill="none" stroke="url(#rim)" stroke-width="6"/>
<path d="{wave}" fill="none" stroke="url(#thread)" stroke-width="46" \
stroke-linecap="round" stroke-linejoin="round"/>
<circle cx="670" cy="412" r="128" fill="url(#glow)"/>
<circle cx="670" cy="412" r="40" fill="{MARK_PLACE}"/>
</svg>
"""


def main() -> int:
    _app = QGuiApplication(sys.argv[:1])
    OUT.mkdir(parents=True, exist_ok=True)
    render(CANVAS, shadow=True).save(str(OUT / "Throughline.png"))
    build_icns(OUT / "Throughline.icns")
    build_ico(OUT / "Throughline.ico")
    for target in LOGO_TARGETS:
        target.write_text(logo_svg(), encoding="utf-8")
        print(f"{target.relative_to(ROOT)}  {target.stat().st_size // 1024} KB")
    for path in sorted(OUT.iterdir()):
        print(f"{path.relative_to(ROOT)}  {path.stat().st_size // 1024} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
