"""The main window: choose a deck, review it, rehearse or present, read the report."""

from __future__ import annotations

import logging
import sys
from functools import partial
from importlib import resources
from pathlib import Path
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QMarginsF, Qt, QUrl
from PySide6.QtGui import (
    QDesktopServices,
    QKeySequence,
    QPageLayout,
    QPageSize,
    QPdfWriter,
    QShortcut,
    QTextDocument,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QMainWindow,
    QWidget,
)

from throughline.branding import APP_NAME, FEEDBACK_URL
from throughline.domain.events import (
    AudioLevel,
    EngineState,
    EngineStateChanged,
    ErrorRaised,
    Event,
)
from throughline.domain.events import SlideChanged as SlideChangedEvent
from throughline.errors import DeckImportError, ThroughlineError
from throughline.report.render import to_html, to_markdown
from throughline.services.factory import load_deck
from throughline.services.history import SessionHistory
from throughline.settings.model import Mode
from throughline.slides.importers import SUPPORTED_SUFFIXES
from throughline.ui.kit.feedback import ToastHost
from throughline.ui.kit.palette import Command, CommandPalette
from throughline.ui.menubar import MENU_SHORTCUTS, MenuBar, about_text
from throughline.ui.pages.editor import EditorPage
from throughline.ui.pages.home import HomePage, file_exists, summarize
from throughline.ui.pages.report import ReportPage
from throughline.ui.pages.session import LivePage, PreparingPage
from throughline.ui.session import SessionController
from throughline.ui.shell import AnimatedStack, Backdrop, Sidebar

if TYPE_CHECKING:
    from collections.abc import Callable

    from PySide6.QtGui import QCloseEvent, QDragEnterEvent, QDropEvent

    from throughline.domain.analytics import SessionReport
    from throughline.domain.model import Deck
    from throughline.paths import AppPaths
    from throughline.settings.model import Settings
    from throughline.settings.store import SettingsStore

logger = logging.getLogger(__name__)

PALETTE_KEY: Final = "Ctrl+K"

_FILE_FILTER: Final = (
    "Presentations and scripts (" + " ".join(f"*{s}" for s in SUPPORTED_SUFFIXES) + ")"
)


def sample_deck_path() -> Path:
    return Path(str(resources.files("throughline.resources") / "sample_deck.pptx"))


class MainWindow(QMainWindow):
    def __init__(
        self,
        settings: Settings,
        store: SettingsStore,
        paths: AppPaths,
        *,
        reduced_motion: bool,
        native_menus: bool | None = None,
    ) -> None:
        super().__init__()
        self._menu_bar: MenuBar | None = None
        if native_menus if native_menus is not None else sys.platform == "darwin":
            self._menu_bar = MenuBar(
                self, self.commands, open_palette=self.open_palette, about=self._show_about
            )
        self._settings = settings
        self._store = store
        self._paths = paths
        self._reduced_motion = reduced_motion
        self._deck: Deck | None = None
        self._session: SessionController | None = None
        self._report: SessionReport | None = None
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(880, 600)
        self.setAcceptDrops(True)
        self._sidebar = Sidebar()
        self._sidebar.navigate.connect(self._navigate)
        self._sidebar.settings_requested.connect(self.open_settings)
        self._sidebar.feedback_requested.connect(self._send_feedback)
        self._sidebar.palette_requested.connect(self.open_palette)
        self._privacy_badge = self._sidebar.privacy
        self._pages = AnimatedStack()
        backdrop = Backdrop()
        stage = QHBoxLayout(backdrop)
        stage.setContentsMargins(0, 0, 0, 0)
        stage.addWidget(self._pages)
        shell = QWidget()
        row = QHBoxLayout(shell)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self._sidebar)
        row.addWidget(backdrop, 1)
        self.setCentralWidget(shell)
        self.toasts = ToastHost(shell)
        self._home = self._build_home()
        self._review = self._build_review()
        self._preparing = self._build_preparing()
        self._live = self._build_live()
        self._report_page = self._build_report()
        for widget in (self._home, self._review, self._preparing, self._live, self._report_page):
            self._pages.addWidget(widget)
        self._install_shortcuts()
        self._refresh_home()

    # ------------------------------------------------------------------ keyboard

    def _install_shortcuts(self) -> None:
        bindings: list[tuple[str, Callable[[], object]]] = [
            (PALETTE_KEY, self.open_palette),
            ("Ctrl+O", self.choose_file),
            ("Ctrl+Return", self._start_from_keyboard),
            ("Ctrl+,", self.open_settings),
            ("Ctrl+1", lambda: self._navigate("home")),
            ("Ctrl+2", lambda: self._navigate_if("editor")),
            ("Ctrl+3", lambda: self._navigate_if("live")),
            ("Ctrl+4", lambda: self._navigate_if("report")),
        ]
        if self._menu_bar is not None:
            # The menu bar carries these, and a second binding would cancel both.
            owned = {*MENU_SHORTCUTS, PALETTE_KEY}
            bindings = [(keys, action) for keys, action in bindings if keys not in owned]
        self._shortcuts = []
        for keys, action in bindings:
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(action)
            self._shortcuts.append(shortcut)

    def shortcut_keys(self) -> list[str]:
        return [s.key().toString(QKeySequence.SequenceFormat.PortableText) for s in self._shortcuts]

    def _navigate_if(self, key: str) -> None:
        if self._sidebar.item(key).isEnabled():
            self._navigate(key)

    def _start_from_keyboard(self) -> None:
        if self._deck is not None and self._session is None:
            self.start_session()

    @property
    def menu_bar(self) -> MenuBar | None:
        return self._menu_bar

    def _show_about(self) -> None:
        from throughline.ui.kit.feedback import Dialog

        Dialog(self, APP_NAME, about_text()).exec()

    def _send_feedback(self) -> None:
        QDesktopServices.openUrl(QUrl(FEEDBACK_URL))

    def commands(self) -> list[Command]:
        """What the command palette offers right now."""
        commands = [
            Command(
                "New presentation",
                self.choose_file,
                "plus",
                "Start",
                "Ctrl+O",
                keywords=("open", "file", "deck", "import"),
            ),
            Command(
                "Try the sample deck",
                lambda: self.open_deck(sample_deck_path()),
                "play",
                "Start",
                keywords=("demo", "example"),
            ),
        ]
        if self._deck is not None and self._session is None:
            rehearse = self._settings.mode is Mode.REHEARSAL
            commands.append(
                Command(
                    "Start rehearsal" if rehearse else "Start presenting",
                    self.start_session,
                    "mic" if rehearse else "presentation",
                    "Start",
                    "Ctrl+Return",
                    subtitle=self._deck.title,
                    keywords=("begin", "go"),
                )
            )
            other = "Present" if rehearse else "Rehearse"
            commands.append(
                Command(
                    f"Switch to {other} mode",
                    lambda: self._mode_control.set_current_index(1 if rehearse else 0),
                    "sliders-horizontal",
                    "Start",
                    keywords=("mode", "live", "rehearsal"),
                )
            )
            commands.append(
                Command(
                    "Paste a script…",
                    self._review.open_script_dialog,
                    "clipboard-paste",
                    "Script",
                    keywords=("notes", "text"),
                )
            )
        if self._session is not None and self._session.started:
            commands += [
                Command("Pause or resume listening", self._toggle_pause, "pause", "Session"),
                Command("Show or hide the overlay", self._toggle_overlay, "eye", "Session"),
                Command(
                    "Reset overlay position",
                    self._reset_overlay_position,
                    "eye",
                    "Session",
                    keywords=("move", "corner", "place"),
                ),
                Command(
                    "Finish and see report",
                    self._stop_session,
                    "flag",
                    "Session",
                    keywords=("stop", "end"),
                ),
            ]
        if self._report is not None:
            commands += [
                Command(
                    "Export report as Markdown…",
                    self._export_markdown,
                    "file-down",
                    "Report",
                    keywords=("save", "md"),
                ),
                Command(
                    "Export report as PDF…",
                    self._export_pdf,
                    "file-down",
                    "Report",
                    keywords=("save", "print"),
                ),
            ]
        commands += [
            Command(
                "Go to Presentations",
                lambda: self._navigate("home"),
                "layers",
                "Go to",
                "Ctrl+1",
                keywords=("home",),
            ),
        ]
        for key, title, icon, keys in (
            ("editor", "Go to Script", "file-text", "Ctrl+2"),
            ("live", "Go to Live session", "audio-lines", "Ctrl+3"),
            ("report", "Go to Report", "chart-column", "Ctrl+4"),
        ):
            if self._sidebar.item(key).isEnabled():
                commands.append(Command(title, partial(self._navigate, key), icon, "Go to", keys))
        for summary in summarize(SessionHistory(self._paths.history).entries())[:5]:
            commands.append(
                Command(
                    summary.title,
                    partial(self._open_recent, summary.path, summary.title),
                    "presentation",
                    "Recent decks",
                    subtitle="Open",
                    keywords=("recent", "deck"),
                )
            )
        commands += [
            Command(
                "Settings",
                self.open_settings,
                "settings",
                "App",
                "Ctrl+,",
                keywords=("preferences", "options", "microphone", "overlay"),
            ),
            Command(
                "Send feedback",
                self._send_feedback,
                "message-square-text",
                "App",
                keywords=("bug", "idea", "help"),
            ),
        ]
        return commands

    def open_palette(self) -> None:
        palette = CommandPalette(self, self.commands())
        self._palette = palette
        if palette.exec() and palette.chosen is not None:
            palette.chosen.action()

    # ------------------------------------------------------------------ home

    def _build_home(self) -> HomePage:
        home = HomePage()
        home.new_requested.connect(self.choose_file)
        home.sample_requested.connect(lambda: self.open_deck(sample_deck_path()))
        home.deck_requested.connect(self._open_recent)
        return home

    def _open_recent(self, path: str, title: str) -> None:
        if file_exists(path):
            self.open_deck(Path(path))
            return
        self.toasts.show_toast(
            f"We can't find “{title}”",
            "It may have been moved or renamed. Open it again from its new place.",
            tone="attention",
            action=("Find it…", self.choose_file),
        )

    def _on_mode_changed(self, index: int) -> None:
        mode = Mode.REHEARSAL if index == 0 else Mode.LIVE
        self._settings = self._settings.model_copy(update={"mode": mode})
        self._store.save(self._settings)
        self._refresh_home()

    def _refresh_home(self) -> None:
        cloud = self._settings.cloud_enabled
        self._privacy_badge.set_text(
            "Cloud summaries on" if cloud else "Local only", "attention" if cloud else "accent"
        )
        self._privacy_badge.setToolTip(
            "When you skip a section, its text is sent to your chosen provider for a summary."
            if cloud
            else "Your audio, transcripts and script never leave this computer."
        )
        self._home.refresh(SessionHistory(self._paths.history).entries())
        self._sync_sidebar()

    def _sync_sidebar(self) -> None:
        sidebar = self._sidebar
        sidebar.set_available("editor", self._deck is not None)
        sidebar.set_available("live", self._session is not None and self._session.started)
        sidebar.set_available("report", self._report is not None)
        current = self._pages.currentWidget()
        keys: dict[QWidget | None, str] = {
            self._home: "home",
            self._review: "editor",
            self._preparing: "editor",
            self._live: "live",
            self._report_page: "report",
        }
        sidebar.select(keys.get(current, "home"))

    def _navigate(self, key: str) -> None:
        target = {
            "home": self._home,
            "editor": self._review,
            "live": self._live,
            "report": self._report_page,
        }[key]
        if key == "home":
            self._refresh_home()
        self._show(target)

    def _show(self, page: QWidget) -> None:
        order = [self._home, self._review, self._preparing, self._live, self._report_page]
        before = self._pages.currentWidget()
        direction = 1 if before not in order or order.index(page) >= order.index(before) else -1
        self._pages.show_page(page, direction)
        self._sync_sidebar()

    # ------------------------------------------------------------------ opening decks

    def choose_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open a deck or script", "", _FILE_FILTER)
        if path:
            self.open_deck(Path(path))

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802 - Qt override
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802 - Qt override
        urls = event.mimeData().urls()
        if urls and self._session is None:
            self.open_deck(Path(urls[0].toLocalFile()))

    def open_deck(self, path: Path, script: str | None = None) -> None:
        try:
            deck = load_deck(path, script)
        except DeckImportError as exc:
            self.toasts.show_toast("Couldn't open that file", exc.user_text(), tone="attention")
            return
        if deck.is_empty:
            self.toasts.show_toast(
                "Nothing to follow yet",
                "This deck has no speaker notes or slide text. Paste your script so "
                "Throughline knows what you plan to say.",
                tone="attention",
            )
        self._deck = deck
        self._show_review()

    # ------------------------------------------------------------------ review

    def _build_review(self) -> EditorPage:
        editor = EditorPage(0 if self._settings.mode is Mode.REHEARSAL else 1)
        editor.start_requested.connect(self.start_session)
        editor.must_say_changed.connect(self._on_must_say)
        editor.script_submitted.connect(self._apply_script)
        editor.mode_changed.connect(self._on_mode_changed)
        self._mode_control = editor.mode
        return editor

    def _show_review(self) -> None:
        if self._deck is None:
            return
        self._review.show_deck(self._deck)
        self._show(self._review)

    def _on_must_say(self, point_id: str, must_say: bool) -> None:
        if self._deck is not None:
            self._deck = self._deck.with_must_say([point_id], must_say)

    def _apply_script(self, text: str) -> None:
        if self._deck is None or self._deck.source_path is None:
            return
        must_say = [p.id for p in self._deck.points if p.must_say]
        self.open_deck(Path(self._deck.source_path), text or None)
        if self._deck is not None and must_say:
            known = [pid for pid in must_say if pid in {p.id for p in self._deck.points}]
            self._deck = self._deck.with_must_say(known)
            self._show_review()

    # ------------------------------------------------------------------ preparing

    def _build_preparing(self) -> PreparingPage:
        preparing = PreparingPage()
        preparing.retry_requested.connect(self.start_session)
        preparing.back_requested.connect(self._cancel_preparation)
        return preparing

    def _current(self, sender: object) -> bool:
        """True when a signal comes from the live session, not an abandoned one."""
        return self._session is not None and sender is self._session

    def _drop_session(self) -> None:
        if self._session is not None:
            self._session.cancel()
            self._session.deleteLater()
            self._session = None

    def _cancel_preparation(self) -> None:
        if self._session is not None and not self._session.started:
            self._drop_session()
        self._show(self._review)

    def start_session(self) -> None:
        if self._deck is None:
            return
        if self._session is not None:
            if self._session.started:
                return  # a session is already running
            self._drop_session()
        self._preparing.show_loading("Loading the speech model")
        self._show(self._preparing)
        session = SessionController(
            self._deck,
            self._settings,
            self._store,
            self._paths,
            reduced_motion=self._reduced_motion,
            parent=self,
        )
        session.settings_changed.connect(self._on_session_settings)
        session.progress.connect(self._on_prepare_progress)
        session.failed.connect(self._on_prepare_failed)
        session.ready.connect(self._on_session_ready)
        session.engine_event.connect(self._on_session_event)
        session.finished.connect(self._on_session_finished)
        session.notice.connect(self._live.add_notice)
        self._session = session
        session.prepare()

    def _on_session_settings(self, settings: Settings) -> None:
        if self._current(self.sender()):
            self._settings = settings

    def _on_prepare_progress(self, model: str, fraction: float, detail: str) -> None:
        if self._current(self.sender()):
            self._preparing.show_progress(model, fraction, detail)

    def _on_prepare_failed(self, message: str) -> None:
        if not self._current(self.sender()):
            return
        self._drop_session()
        self._on_prepare_failed_text(message, "Couldn't get ready")

    def _on_session_ready(self) -> None:
        if not self._current(self.sender()) or self._session is None:
            return
        try:
            self._session.start()
        except ThroughlineError as exc:
            self._drop_session()
            self._on_prepare_failed_text(exc.user_text())
            return
        self._live.set_listening()
        self._live.hint.setText("Start presenting whenever you're ready.")
        self._live.set_mode(
            rehearsal=self._settings.mode is Mode.REHEARSAL,
            deck_title=self._deck.title if self._deck else "",
        )
        self._live.set_hotkeys(self._settings.hotkeys)
        self._live.show_error(self._session.hotkey_error or "")
        self._show(self._live)

    # ------------------------------------------------------------------ live

    def _build_live(self) -> LivePage:
        live = LivePage(self._settings.hotkeys)
        live.previous_requested.connect(self._previous_slide)
        live.next_requested.connect(self._next_slide)
        live.pause_requested.connect(self._toggle_pause)
        live.overlay_requested.connect(self._toggle_overlay)
        live.finish_requested.connect(self._stop_session)
        return live

    def _previous_slide(self) -> None:
        if self._session is not None:
            self._session.previous_slide()

    def _next_slide(self) -> None:
        if self._session is not None:
            self._session.next_slide()

    def _toggle_overlay(self) -> None:
        if self._session is not None:
            self._session.toggle_overlay()

    def _reset_overlay_position(self) -> None:
        if self._session is not None:
            self._session.reset_overlay_position()

    def _toggle_pause(self) -> None:
        if self._session is not None:
            self._session.toggle_pause()

    def _on_session_event(self, event: Event) -> None:
        if not self._current(self.sender()):
            return
        live = self._live
        if isinstance(event, AudioLevel):
            live.set_level(event.rms)
        elif isinstance(event, SlideChangedEvent) and self._deck is not None:
            slides = self._deck.slides
            slide = slides[event.slide_index] if slides else None
            live.set_slide(event.slide_index + 1, len(slides), slide.title if slide else "")
        elif isinstance(event, EngineStateChanged):
            if event.state is EngineState.PAUSED:
                live.set_paused()
            elif event.state is EngineState.LISTENING:
                live.set_listening()
            elif event.state is EngineState.STOPPED:
                live.set_finishing()
        elif isinstance(event, ErrorRaised):
            live.show_error(f"{event.message} {event.fix}")

    def _stop_session(self) -> None:
        if self._session is not None:
            self._live.set_finishing("Finishing up…")
            self._session.stop()

    # ------------------------------------------------------------------ report

    def _build_report(self) -> ReportPage:
        report = ReportPage()
        report.rehearse_requested.connect(self.start_session)
        report.export_markdown_requested.connect(self._export_markdown)
        report.export_pdf_requested.connect(self._export_pdf)
        report.jump_requested.connect(self._jump_to_slide)
        return report

    def _jump_to_slide(self, slide_index: int) -> None:
        if self._deck is None:
            return
        self._show_review()
        self._review.scroll_to_slide(slide_index)

    def _on_prepare_failed_text(self, message: str, title: str = "Couldn't start") -> None:
        self._preparing.show_error(title, message)
        self._show(self._preparing)

    def _on_session_finished(self, report: SessionReport) -> None:
        if not self._current(self.sender()):
            return
        self._drop_session()
        self._report = report
        history = SessionHistory(self._paths.history).entries(report.deck_title)
        self._report_page.show_report(
            report,
            history,
            mode=self._settings.mode.value,
            started=history[-1].started if history else "",
            animate=not self._reduced_motion,
        )
        self._show(self._report_page)

    def _export_markdown(self) -> None:
        if self._report is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export report", f"{self._report.deck_title} report.md", "Markdown (*.md)"
        )
        if path:
            history = SessionHistory(self._paths.history).entries(self._report.deck_title)
            Path(path).write_text(
                to_markdown(self._report, history, cloud=self._settings.cloud_enabled),
                encoding="utf-8",
            )

    def _export_pdf(self) -> None:
        if self._report is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export report", f"{self._report.deck_title} report.pdf", "PDF (*.pdf)"
        )
        if path:
            history = SessionHistory(self._paths.history).entries(self._report.deck_title)
            export_pdf(
                to_html(self._report, history, cloud=self._settings.cloud_enabled), Path(path)
            )

    def _go_home(self) -> None:
        self._refresh_home()
        self._show(self._home)

    # ------------------------------------------------------------------ settings

    def open_settings(self) -> None:
        from throughline.ui.settings_dialog import SettingsDialog

        dialog = SettingsDialog(self._settings, self)
        if dialog.exec():
            self._settings = dialog.result_settings()
            self._store.save(self._settings)
            if self._session is not None:
                self._session.apply_settings(self._settings)
            self._refresh_home()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt override
        if self._session is not None:
            # Stop synchronously so the report is still saved to history.
            self._session.shutdown()
            self._drop_session()
        super().closeEvent(event)


def export_pdf(html_text: str, path: Path) -> None:
    """Render report HTML to an A4 PDF using Qt (no extra dependency)."""
    writer = QPdfWriter(str(path))
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageMargins(QMarginsF(18, 18, 18, 18), QPageLayout.Unit.Millimeter)
    document = QTextDocument()
    document.setHtml(html_text)
    document.print_(writer)
