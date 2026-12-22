"""The macOS menu bar, built from the same commands the palette offers.

A Mac app is expected to have one: About and Settings in the app menu, File,
a Window menu with Minimize, and Help. Each item names the palette command it
runs, so the menus and the palette can't disagree about what is possible: an
item is enabled while the palette offers its command, and its shortcut checks
again when pressed (menus only refresh when opened, so a shortcut can't rely on
the enabled state).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from PySide6.QtCore import QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtWidgets import QMenu, QMenuBar

from throughline import __version__
from throughline.branding import APP_NAME, REPOSITORY_URL

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from PySide6.QtWidgets import QWidget

    from throughline.ui.kit.palette import Command

HELP_URL = f"{REPOSITORY_URL}#readme"
RECENT_GROUP = "Recent decks"


@dataclass(frozen=True)
class Item:
    """A menu item that runs whichever of ``commands`` the palette offers now.

    ``label`` is shown; an empty label shows the offered command's own title
    (for "Start rehearsal" / "Start presenting", which follows the mode).
    """

    label: str
    commands: tuple[str, ...]
    shortcut: str = ""


SEPARATOR = Item("-", ())

MENUS: dict[str, tuple[Item, ...]] = {
    "File": (
        Item("New Presentation…", ("New presentation",), "Ctrl+O"),
        Item("Open Sample Deck", ("Try the sample deck",)),
        SEPARATOR,
        Item("Export Report as Markdown…", ("Export report as Markdown…",)),
        Item("Export Report as PDF…", ("Export report as PDF…",)),
    ),
    "Session": (
        Item("", ("Start rehearsal", "Start presenting"), "Ctrl+Return"),
        Item("Pause or Resume Listening", ("Pause or resume listening",)),
        Item("Show or Hide Overlay", ("Show or hide the overlay",)),
        Item("Reset Overlay Position", ("Reset overlay position",)),
        SEPARATOR,
        Item("Finish and See Report", ("Finish and see report",)),
    ),
    "Go": (
        Item("Presentations", ("Go to Presentations",), "Ctrl+1"),
        Item("Script", ("Go to Script",), "Ctrl+2"),
        Item("Live Session", ("Go to Live session",), "Ctrl+3"),
        Item("Report", ("Go to Report",), "Ctrl+4"),
    ),
}
SETTINGS = Item("Settings…", ("Settings",), "Ctrl+,")
FEEDBACK = Item("Send Feedback…", ("Send feedback",))

MENU_SHORTCUTS: frozenset[str] = frozenset(
    item.shortcut
    for item in (*(i for items in MENUS.values() for i in items), SETTINGS)
    if item.shortcut
)
"""Keys the menu bar handles, so the window doesn't bind them a second time
(two bindings for one key are ambiguous in Qt and neither fires)."""


def offered(commands: Sequence[Command], item: Item) -> Command | None:
    by_title = {command.title: command for command in commands}
    return next((by_title[t] for t in item.commands if t in by_title), None)


class MenuBar(QMenuBar):
    """A parentless menu bar, which macOS shows at the top of the screen."""

    def __init__(
        self,
        window: QWidget,
        commands: Callable[[], Sequence[Command]],
        *,
        open_palette: Callable[[], object],
        about: Callable[[], object],
    ) -> None:
        super().__init__(None)
        self._window = window
        self._commands = commands
        self._items: list[tuple[QAction, Item]] = []

        app_menu = self.addMenu(APP_NAME)
        about_action = app_menu.addAction(f"About {APP_NAME}", about)
        about_action.setMenuRole(QAction.MenuRole.AboutRole)
        self._add(app_menu, SETTINGS).setMenuRole(QAction.MenuRole.PreferencesRole)
        # Qt adds Services, Hide and Quit to the app menu itself; Quit closes the
        # window first, which saves a session that is still running.

        file_menu = self._menu("File")
        self._recent = QMenu("Open Recent", file_menu)
        file_menu.insertMenu(file_menu.actions()[2], self._recent)
        file_menu.addSeparator()
        close = file_menu.addAction("Close Window", window.close)
        close.setShortcut(QKeySequence(QKeySequence.StandardKey.Close))
        self._menu("Session")
        go_menu = self._menu("Go")
        go_menu.addSeparator()
        palette = go_menu.addAction("Command Palette…", open_palette)
        palette.setShortcut(QKeySequence("Ctrl+K"))

        window_menu = self.addMenu("Window")
        minimize = window_menu.addAction("Minimize", window.showMinimized)
        minimize.setShortcut(QKeySequence("Ctrl+M"))
        window_menu.addAction("Zoom", self._zoom)

        help_menu = self.addMenu("Help")
        help_menu.addAction(f"{APP_NAME} Help", lambda: QDesktopServices.openUrl(QUrl(HELP_URL)))
        self._add(help_menu, FEEDBACK)

        for menu in self.findChildren(QMenu):
            menu.aboutToShow.connect(self.refresh)
            # Shortcuts work while menus are closed, so leave every item enabled
            # then; each one checks that its command is offered when it runs.
            menu.aboutToHide.connect(self._enable_all)

    def _menu(self, title: str) -> QMenu:
        menu = self.addMenu(title)
        for item in MENUS[title]:
            if item is SEPARATOR:
                menu.addSeparator()
            else:
                self._add(menu, item)
        return menu

    def _add(self, menu: QMenu, item: Item) -> QAction:
        action = menu.addAction(item.label or item.commands[0])
        if item.shortcut:
            action.setShortcut(QKeySequence(item.shortcut))
        action.triggered.connect(lambda: self.run(item))
        self._items.append((action, item))
        return action

    def run(self, item: Item) -> bool:
        """Run ``item``'s command if the palette offers it now."""
        command = offered(self._commands(), item)
        if command is None:
            return False
        command.action()
        return True

    def refresh(self) -> None:
        """Match every item to what the palette offers right now."""
        commands = self._commands()
        for action, item in self._items:
            command = offered(commands, item)
            action.setEnabled(command is not None)
            if not item.label and command is not None:
                action.setText(command.title)
        self._recent.clear()
        recent = [c for c in commands if c.group == RECENT_GROUP]
        for command in recent:
            self._recent.addAction(command.title, command.action)
        self._recent.setEnabled(bool(recent))

    def _enable_all(self) -> None:
        for action, _item in self._items:
            action.setEnabled(True)

    def _zoom(self) -> None:
        if self._window.isMaximized():
            self._window.showNormal()
        else:
            self._window.showMaximized()


def about_text() -> str:
    return (
        f"Version {__version__}\n\n"
        "A presentation co-pilot that listens while you talk and keeps your place. "
        "Everything runs on this Mac."
    )
