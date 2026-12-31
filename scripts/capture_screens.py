"""Render every screen and state to PNG, in light and dark, for design review.

Run from the repo root (no display needed)::

    QT_QPA_PLATFORM=offscreen uv run python scripts/capture_screens.py [OUTPUT_DIR]

The default output is ``docs/design/after``. Windows are drawn off screen with
motion reduced, so every capture shows the settled state. Sessions, history and
reports come from the demo data the UI tests use; nothing is recorded.
"""

from __future__ import annotations

import math
import sys
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402
from tests.ui.demo import demo_history_reports, demo_report  # noqa: E402

from throughline.paths import AppPaths  # noqa: E402
from throughline.services.history import SessionHistory  # noqa: E402
from throughline.settings.model import Settings  # noqa: E402
from throughline.settings.store import SettingsStore  # noqa: E402
from throughline.ui.assets import load_fonts  # noqa: E402
from throughline.ui.kit.palette import CommandPalette  # noqa: E402
from throughline.ui.main_window import MainWindow, sample_deck_path  # noqa: E402
from throughline.ui.motion import set_reduced_motion  # noqa: E402
from throughline.ui.overlay import OverlayOptions, OverlayWindow  # noqa: E402
from throughline.ui.overlay_model import Indicator, MissedItem, OverlayState  # noqa: E402
from throughline.ui.settings_dialog import SettingsDialog  # noqa: E402
from throughline.ui.theme import current, manager  # noqa: E402
from throughline.ui.thumbs import paint_slide  # noqa: E402
from throughline.ui.tokens import ThemeMode  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Callable

LARGE = (1240, 820)
SMALL = (900, 620)
THEMES = ((ThemeMode.LIGHT, "light"), (ThemeMode.DARK, "dark"))


class Capture:
    def __init__(self, app: QApplication, out: Path) -> None:
        self.app = app
        self.out = out
        self.count = 0

    def settle(self) -> None:
        for _ in range(6):
            self.app.processEvents()

    def save(self, widget: QWidget, name: str) -> None:
        self.settle()
        widget.grab().save(str(self.out / f"{name}.png"))
        self.count += 1

    def window(
        self, *, history: bool = False, deck: bool = True, size: tuple[int, int] = LARGE
    ) -> MainWindow:
        root = Path(tempfile.mkdtemp())
        paths = AppPaths(root / "data", root / "cache", root / "logs")
        if history:
            store = SessionHistory(paths.history)
            for i, (started, mode, report) in enumerate(demo_history_reports()):
                store.save(f"s{i}", started, mode, report, deck_path=str(sample_deck_path()))
        window = MainWindow(
            Settings(onboarding_complete=True),
            SettingsStore(paths.settings_file),
            paths,
            reduced_motion=True,
        )
        window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        window.resize(*size)
        window.show()
        if deck:
            window.open_deck(sample_deck_path())
        else:
            window._refresh_home()
        return window


def capture_home(c: Capture, tag: str) -> None:
    w = c.window(history=True, deck=False)
    c.save(w, f"home-{tag}")
    w.close()
    w = c.window(deck=False)
    c.save(w, f"home-empty-{tag}")
    w.close()
    w = c.window(history=True, deck=False, size=SMALL)
    c.save(w, f"home-small-{tag}")
    w.close()


def capture_editor(c: Capture, tag: str) -> None:
    for size, name in ((LARGE, "script"), (SMALL, "script-small")):
        w = c.window(size=size)
        rows = w._review.rows()
        rows[1].star.set_checked(True)
        rows[4].star.set_checked(True)
        c.save(w, f"{name}-{tag}")
        w.close()
    w = c.window()
    w._apply_script(_long_script())
    c.save(w, f"script-long-{tag}")
    w.close()


def _long_script(slides: int = 5, points: int = 90) -> str:
    sentence = (
        "Street trees cool the block around them, and that shade adds up across a whole "
        "neighbourhood over a summer"
    )
    blocks = []
    for s in range(1, slides + 1):
        lines = [f"{sentence}, point {s}.{i}." for i in range(1, points // slides + 1)]
        blocks.append(f"Slide {s}: " + " ".join(lines))
    return "\n\n".join(blocks)


def capture_session(c: Capture, tag: str) -> None:
    w = c.window()
    w._preparing.show_loading("Loading the speech model")
    w._preparing.show_progress("Speech", 0.42, "116 of 275 MB")
    w._show(w._preparing)
    c.save(w, f"preparing-{tag}")
    w._preparing.show_error(
        "Couldn't start",
        "Throughline can't hear your microphone. Check that one is connected, then try again.",
    )
    c.save(w, f"preparing-error-{tag}")
    live = w._live
    live.set_listening()
    live.set_mode(rehearsal=True, deck_title=w._deck.title if w._deck else "")
    live.set_slide(2, 5, "The urban heat island")
    for i in range(48):
        live.set_level(0.02 + 0.1 * abs(math.sin(i / 3)))
        live.meter._tick()
    w._show(live)
    c.save(w, f"live-{tag}")
    live.set_paused()
    c.save(w, f"live-paused-{tag}")
    w.close()


def capture_report(c: Capture, tag: str) -> None:
    for size, name in (((1240, 1500), "report"), ((900, 1700), "report-small")):
        w = c.window(history=True, size=size)
        report = demo_report()
        w._report = report
        history = SessionHistory(w._paths.history).entries(report.deck_title)
        w._report_page.show_report(
            report, history, mode="rehearsal", started="2027-02-07 20:40", animate=False
        )
        w._show(w._report_page)
        c.save(w, f"{name}-{tag}")
        w.close()


def capture_palette(c: Capture, tag: str) -> None:
    w = c.window()
    palette = CommandPalette(w, w.commands())
    palette.show()
    c.settle()
    base = w.grab()
    painter = QPainter(base)
    painter.drawPixmap(palette.geometry().topLeft() - w.geometry().topLeft(), palette.grab())
    painter.end()
    base.save(str(c.out / f"palette-{tag}.png"))
    c.count += 1
    palette.reject()
    w.close()


def capture_settings(c: Capture, tag: str) -> None:
    for name, section, query in (
        ("settings", None, ""),
        ("settings-overlay", "overlay", ""),
        ("settings-search", None, "key"),
    ):
        dialog = SettingsDialog(Settings())
        dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        dialog.show()
        c.settle()
        if query:
            dialog.search.setText(query)
        if section:
            dialog.scroll_to(section)
        c.save(dialog, f"{name}-{tag}")
        dialog.close()


def capture_onboarding(c: Capture, tag: str) -> None:
    from throughline.ui import onboarding as module

    def no_mic(_self: module.Onboarding) -> None:
        return None

    module.Onboarding._open_microphone = no_mic  # type: ignore[method-assign]
    root = Path(tempfile.mkdtemp())
    wizard = module.Onboarding(Settings(), AppPaths(root / "d", root / "c", root / "l"))
    wizard.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    wizard.resize(760, 600)
    wizard.show()
    names = ("welcome", "microphone", "models", "calibration", "done")
    for i, name in enumerate(names):
        wizard._go(i)
        if i == 1:
            wizard._mic_status.set_text("We can hear you", "success")
            for k in range(44):
                wizard._meter.set_rms(0.01 + 0.12 * abs(math.sin(k / 2.5)))
                wizard._meter._tick()
        if i == 2:
            wizard._models_bar.set_value(0.42)
            wizard._models_status.setText("Speech · 61 of 145 MB")
        c.save(wizard, f"onboarding-{i + 1}-{name}-{tag}")
    wizard.close()


OVERLAY_BASE = OverlayState(
    indicator=Indicator.LISTENING,
    slide_number=2,
    slide_count=5,
    current="Cities run up to seven degrees hotter than the countryside around them.",
    upcoming="Dark surfaces like asphalt soak up sunlight all day and release it at night.",
    missed=(MissedItem("a", 1, "Today I want to convince you trees are the cheapest fix."),),
    point_number=6,
    point_count=18,
    transcript="so cities can run up to seven degrees hotter than",
)


def capture_overlay(c: Capture, tag: str) -> None:
    dark = tag == "dark"
    long_text = (
        "Planting street trees is, dollar for dollar, the cheapest and fastest way we have "
        "to cool a city during the deadliest heat waves of the summer, and it pays for "
        "itself in about a decade."
    )
    ghost = replace(
        OVERLAY_BASE,
        ghost_lines=(
            "Trees shade streets and cool the air by evaporation.",
            "Every dollar planted comes back about twofold.",
        ),
        ghost_provider="Local",
        ghost_until=30.0,
    )
    states: list[tuple[str, OverlayState, tuple[int, int], dict[str, object]]] = [
        ("live", OVERLAY_BASE, (640, 240), {}),
        ("compact", OVERLAY_BASE, (560, 150), {"compact": True}),
        ("long-text", replace(OVERLAY_BASE, current=long_text), (640, 240), {}),
        ("paused", replace(OVERLAY_BASE, indicator=Indicator.PAUSED, missed=()), (640, 240), {}),
        ("ghost", ghost, (640, 320), {}),
        ("low-opacity", OVERLAY_BASE, (640, 240), {"opacity": 0.3}),
    ]
    for name, state, size, options in states:
        overlay = OverlayWindow(OverlayOptions(reduced_motion=True, **options))  # type: ignore[arg-type]
        overlay.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        overlay.resize(*size)
        overlay.show()
        overlay.set_state(state, 0.0)
        c.settle()
        _over_slide(c, overlay, f"overlay-{name}-{tag}", dark=dark)
        overlay.close()


def _over_slide(c: Capture, widget: QWidget, name: str, *, dark: bool) -> None:
    """The overlay is translucent, so show it over a slide the way a presenter sees it."""
    image = QImage(
        widget.width() + 80, widget.height() + 80, QImage.Format.Format_ARGB32_Premultiplied
    )
    image.fill(QColor("#14161A" if dark else "#FFFFFF"))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    paint_slide(
        painter,
        QRectF(0, 0, image.width(), image.height()),
        title="The urban heat island",
        lines=5,
        tint="#7FA7E0",
        p=current(),
        dark=dark,
        title_px=40,
    )
    painter.drawPixmap(40, 40, widget.grab())
    painter.end()
    image.save(str(c.out / f"{name}.png"))
    c.count += 1


SCREENS: tuple[Callable[[Capture, str], None], ...] = (
    capture_onboarding,
    capture_home,
    capture_editor,
    capture_session,
    capture_report,
    capture_palette,
    capture_settings,
    capture_overlay,
)


def main(argv: list[str]) -> int:
    out = Path(argv[1]) if len(argv) > 1 else ROOT / "docs/design/after"
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(argv[:1])
    set_reduced_motion(True)
    load_fonts()
    app.setStyle("Fusion")
    capture = Capture(app, out)
    for mode, tag in THEMES:
        manager().apply(app, mode)
        for screen in SCREENS:
            screen(capture, tag)
    print(f"Saved {capture.count} screenshots to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
