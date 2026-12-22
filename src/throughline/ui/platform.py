"""Small OS integrations the UI needs: reduced motion, dark mode, opening URLs."""

from __future__ import annotations

import ctypes
import importlib
import logging
import subprocess
from typing import TYPE_CHECKING, Any

from PySide6.QtGui import QGuiApplication

from throughline.branding import WINDOWS_APP_USER_MODEL_ID
from throughline.system import current_platform

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

logger = logging.getLogger(__name__)

_SPI_GETCLIENTAREAANIMATION = 0x1042


def prefers_reduced_motion() -> bool:
    """True when the OS accessibility settings ask apps to minimise animation."""
    try:
        if current_platform() == "darwin":
            result = subprocess.run(
                ["defaults", "read", "com.apple.universalaccess", "reduceMotion"],
                capture_output=True,
                text=True,
                timeout=1.0,
                check=False,
            )
            return result.stdout.strip() == "1"
        if current_platform() == "win32":
            enabled = ctypes.c_bool(True)
            windll = ctypes.windll  # type: ignore[attr-defined,unused-ignore]
            windll.user32.SystemParametersInfoW(
                _SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(enabled), 0
            )
            return not enabled.value
        result = subprocess.run(
            ["gsettings", "get", "org.gnome.desktop.interface", "enable-animations"],
            capture_output=True,
            text=True,
            timeout=1.0,
            check=False,
        )
        return result.stdout.strip() == "false"
    except (OSError, subprocess.SubprocessError, AttributeError):
        logger.debug("Could not read the reduced-motion preference", exc_info=True)
        return False


def float_over_full_screen(window: QWidget) -> None:
    """Let a macOS window show above another app's full-screen slideshow.

    PowerPoint and Keynote present in a Space of their own, where windows of
    other apps don't appear unless they join every Space as full-screen
    companions. Call it once the native window exists; Qt makes a new one when
    the window's flags change, so call it on every show.
    """
    if QGuiApplication.platformName() != "cocoa":
        return
    try:
        appkit: Any = importlib.import_module("AppKit")
        objc: Any = importlib.import_module("objc")
        native = objc.objc_object(c_void_p=int(window.winId())).window()
        native.setCollectionBehavior_(
            appkit.NSWindowCollectionBehaviorCanJoinAllSpaces
            | appkit.NSWindowCollectionBehaviorFullScreenAuxiliary
            | appkit.NSWindowCollectionBehaviorStationary
        )
        # Clicking it must not bring Throughline forward and end the slideshow.
        native.setStyleMask_(native.styleMask() | appkit.NSWindowStyleMaskNonactivatingPanel)
        native.setHidesOnDeactivate_(False)
        native.setLevel_(appkit.NSScreenSaverWindowLevel)
    except Exception:
        logger.warning("The overlay may not show over full-screen slides", exc_info=True)


def set_windows_app_id() -> None:
    """Give the process the taskbar identity its Start-menu shortcut carries.

    Without it Windows groups the window by executable, so it doesn't stack
    under a pinned shortcut. Must run before the first window appears.
    """
    if current_platform() != "win32":
        return
    try:
        shell32 = ctypes.windll.shell32  # type: ignore[attr-defined,unused-ignore]
        shell32.SetCurrentProcessExplicitAppUserModelID(WINDOWS_APP_USER_MODEL_ID)
    except (OSError, AttributeError):
        logger.debug("Could not set the taskbar identity", exc_info=True)
