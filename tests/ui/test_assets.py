import pytest
from PySide6.QtGui import QFontDatabase, QFontInfo

from throughline.ui.assets import (
    UI_FAMILY,
    display_font,
    icon,
    icon_names,
    icon_pixmap,
    load_fonts,
    mono_font,
    ui_font,
)

pytestmark = pytest.mark.gui


def test_bundled_fonts_register(qapp) -> None:
    assert load_fonts()
    families = QFontDatabase.families()
    assert UI_FAMILY in families


def _require_a_monospace_font() -> None:
    """Qt's off-screen platform on Windows sees only the bundled fonts, so no
    monospace font exists there to test against (the real Windows platform has
    Consolas and Courier New)."""
    from PySide6.QtGui import QFontDatabase

    if not any(QFontDatabase.isFixedPitch(f) for f in QFontDatabase.families()):
        pytest.skip("no monospace font installed in this test environment")


def test_display_is_tight_inter_and_labels_are_monospace(qapp) -> None:
    display = display_font(40)
    assert (display.family(), display.weight()) == (UI_FAMILY, display.Weight.Bold)
    assert display.letterSpacing() < 0
    label = mono_font(11)
    assert label.pixelSize() == 11
    assert label.letterSpacing() > 0
    _require_a_monospace_font()
    assert QFontInfo(label).fixedPitch()


def test_tabular_figures_feature(qapp) -> None:
    font = ui_font(14, tabular=True)
    assert font.pixelSize() == 14
    assert font.featureValue(font.Tag("tnum")) == 1


def test_every_icon_renders_tinted(qapp) -> None:
    names = icon_names()
    assert names
    for name in names:
        image = icon_pixmap(name, "#FF0000", 16).toImage()
        painted = [
            image.pixelColor(x, y)
            for x in range(image.width())
            for y in range(image.height())
            if image.pixelColor(x, y).alpha() > 200
        ]
        assert painted, name
        assert all(c.red() > 200 and c.green() < 60 for c in painted), name


def test_icon_has_disabled_variant(qapp) -> None:
    result = icon("mic", "#000000", disabled="#888888")
    assert not result.isNull()


def test_resources_load_through_a_packaged_apps_path_type(qapp, monkeypatch) -> None:
    """The packaged app serves resources as a MultiplexedPath, whose joinpath takes
    one part at a time on Python 3.11; joining two at once crashed it on launch."""
    from importlib import resources
    from importlib.readers import MultiplexedPath
    from pathlib import Path

    from throughline.ui import assets

    folder = Path(assets.__file__).resolve().parents[1] / "resources"
    monkeypatch.setattr(resources, "files", lambda _package: MultiplexedPath(folder))
    assert assets._resource("fonts", "Inter-Regular.ttf")[:4] in {b"\x00\x01\x00\x00", b"OTTO"}
    assert assets.icon_names()


def test_labels_stay_monospace_when_the_system_names_a_missing_font(qapp, monkeypatch) -> None:
    """Qt's off-screen platform reports a generic "monospace" family that Windows
    doesn't have, and Qt's fallback for it there is proportional."""
    from PySide6.QtGui import QFont, QFontDatabase

    from throughline.ui import assets

    _require_a_monospace_font()
    monkeypatch.setattr(
        QFontDatabase, "systemFont", staticmethod(lambda _kind: QFont("No Such Mono"))
    )
    assets._mono_family.cache_clear()
    try:
        family = assets._mono_family()
        assert family in QFontDatabase.families()
        assert QFontDatabase.isFixedPitch(family)
    finally:
        assets._mono_family.cache_clear()
