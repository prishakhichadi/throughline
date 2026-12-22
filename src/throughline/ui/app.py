"""Application start-up: settings, theme, onboarding, main window, background checks."""

from __future__ import annotations

import logging
import sys
import threading
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QApplication, QWidget

from throughline import __version__
from throughline.branding import APP_ID, APP_NAME, ORGANIZATION
from throughline.services.crash import CrashReporter, issue_url
from throughline.services.telemetry import Telemetry
from throughline.settings.store import SettingsStore
from throughline.ui.assets import load_fonts
from throughline.ui.motion import set_reduced_motion
from throughline.ui.platform import prefers_reduced_motion, set_windows_app_id
from throughline.ui.single_instance import SingleInstance, instance_key
from throughline.ui.theme import manager
from throughline.ui.tokens import ThemeMode

if TYPE_CHECKING:
    from pathlib import Path

    from throughline.paths import AppPaths
    from throughline.services.updates import Release

logger = logging.getLogger(__name__)


def system_theme() -> ThemeMode:
    hints = QGuiApplication.styleHints()
    return ThemeMode.DARK if hints.colorScheme() == Qt.ColorScheme.Dark else ThemeMode.LIGHT


class _UpdateNotifier(QObject):
    found = Signal(object)


def run(paths: AppPaths, argv: list[str]) -> int:
    set_windows_app_id()
    app = QApplication(argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(ORGANIZATION)
    app.setApplicationVersion(__version__)
    app.setDesktopFileName(APP_ID)
    instance = SingleInstance(instance_key(paths.data), app)
    if not instance.claim():
        logger.info("%s is already running; brought it forward", APP_NAME)
        return 0
    load_fonts()
    if not (sys.platform == "darwin" and getattr(sys, "frozen", False)):
        # The packaged Mac app's bundle icon (with its shadow) is already right,
        # and setting one here would replace it in the Dock.
        from throughline.ui.shell import app_icon

        app.setWindowIcon(app_icon())
    app.setStyle("Fusion")  # identical widget metrics on every OS; the theme does the rest
    reduced_motion = prefers_reduced_motion()
    set_reduced_motion(reduced_motion)  # every animation in the kit checks this
    manager().apply(app, system_theme())
    QGuiApplication.styleHints().colorSchemeChanged.connect(
        lambda _scheme: manager().apply(app, system_theme())
    )

    crashes = CrashReporter(paths.logs / "crashes", __version__)
    crashes.install()
    store = SettingsStore(paths.settings_file)
    settings = store.load()
    telemetry = Telemetry(
        paths.data / "usage-queue.jsonl", enabled=settings.privacy.usage_analytics
    )
    telemetry.track("app_started", version=__version__)

    from throughline.ui.main_window import MainWindow, sample_deck_path

    instance.activated.connect(_bring_forward)

    open_sample = False
    if not settings.onboarding_complete:
        from throughline.ui.onboarding import Onboarding

        onboarding = Onboarding(settings, paths)
        if onboarding.exec():
            settings = onboarding.result_settings()
            store.save(settings)
            open_sample = onboarding.wants_sample
            telemetry.track("onboarding_completed")

    window = MainWindow(settings, store, paths, reduced_motion=reduced_motion)
    show_main_window(window)
    if open_sample:
        window.open_deck(sample_deck_path())
    if settings.privacy.crash_reports:
        _offer_crash_reports(crashes, window)
    notifier = _UpdateNotifier()
    if settings.check_for_updates:
        notifier.found.connect(lambda release: _show_update(release, window))
        _check_updates_in_background(notifier)
    return app.exec()


def show_main_window(window: QWidget) -> None:
    """Open the main window filling the screen, as a presenter's workspace.

    A fixed 1180 x 780 window looked small and oddly placed on most screens.
    Maximised (not full screen) keeps the menu bar and Dock, so the overlay and
    the slideshow can still sit beside it. The normal size it restores to is
    most of the screen, centred.
    """
    screen = window.screen() or QGuiApplication.primaryScreen()
    area = screen.availableGeometry()
    width, height = round(area.width() * 0.85), round(area.height() * 0.85)
    window.setGeometry(
        area.x() + (area.width() - width) // 2,
        area.y() + (area.height() - height) // 2,
        width,
        height,
    )
    window.showMaximized()


def _bring_forward() -> None:
    """Show the window the user would expect after launching the app again."""
    target = QApplication.activeModalWidget()
    if target is None:
        from throughline.ui.main_window import MainWindow

        windows = [w for w in QApplication.topLevelWidgets() if isinstance(w, MainWindow)]
        target = windows[0] if windows else None
    if target is None:
        return
    if target.isMinimized():
        target.showNormal()
    target.show()
    target.raise_()
    target.activateWindow()


def _check_updates_in_background(notifier: _UpdateNotifier) -> None:
    def work() -> None:
        from throughline.services.updates import latest_release

        release = latest_release(__version__)
        if release is not None:
            notifier.found.emit(release)

    threading.Thread(target=work, name="update-check", daemon=True).start()


def _show_update(release: Release, parent: object) -> None:
    from throughline.ui.kit.feedback import Dialog

    wanted = Dialog.confirm(
        parent if isinstance(parent, QWidget) else None,
        f"{APP_NAME} {release.version} is available",
        f"You have {__version__}. The download page has what's new.",
        confirm="Open download page",
        cancel="Not now",
    )
    if wanted:
        QDesktopServices.openUrl(QUrl(release.url))


def _offer_crash_reports(crashes: CrashReporter, parent: object) -> None:
    from PySide6.QtWidgets import QWidget

    from throughline.ui.kit.feedback import Dialog
    from throughline.ui.kit.inputs import TextArea

    for path in crashes.pending()[-1:]:
        report = _read(path)
        details = TextArea()
        details.setPlainText(report)
        details.setReadOnly(True)
        details.setMinimumHeight(180)
        dialog = Dialog(
            parent if isinstance(parent, QWidget) else None,
            "Throughline closed unexpectedly",
            "Would you like to report it? The details below contain no audio, and your home "
            "folder name is removed, but an error can include a file name or a few words. "
            "Reporting opens a GitHub issue you can edit before submitting.",
            tone="attention",
            confirm="Review and report…",
            cancel="Don't report",
            details=details,
        )
        if dialog.exec():
            QDesktopServices.openUrl(QUrl(issue_url(report)))
    for path in crashes.pending():
        crashes.dismiss(path)


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""
