"""Toasts and dialogs that match the app instead of the OS's alert boxes."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from throughline.ui.assets import paint_icon
from throughline.ui.kit.buttons import Button, IconButton
from throughline.ui.kit.surfaces import IconTile, tone_color
from throughline.ui.kit.text import label
from throughline.ui.motion import Tween
from throughline.ui.theme import current, manager
from throughline.ui.tokens import MOTION, RADIUS, SPACE, ThemeMode

if TYPE_CHECKING:
    from collections.abc import Callable

    from PySide6.QtGui import QKeyEvent, QPaintEvent

TOAST_MS: Final = 4200
TOAST_LONG_MS: Final = 8000
TOAST_WIDTH: Final = 380
_ICONS: Final = {
    "neutral": "info",
    "accent": "circle-check",
    "success": "circle-check",
    "attention": "circle-alert",
    "danger": "circle-alert",
}


def _paint_shadow(painter: QPainter, rect: QRectF, radius: float, strength: float) -> None:
    painter.setPen(Qt.PenStyle.NoPen)
    for i in range(1, 13):
        shadow = QColor(0, 0, 0)
        shadow.setAlphaF(strength * (13 - i) / 12 / 6)
        painter.setBrush(shadow)
        painter.drawRoundedRect(rect.adjusted(-i, -i + 6, i, i + 6), radius + i, radius + i)


class Toast(QWidget):
    """One notification card. Created and positioned by ``ToastHost``."""

    MARGIN: Final = 14

    def __init__(
        self,
        title: str,
        body: str,
        tone: str,
        action: tuple[str, Callable[[], object]] | None,
        parent: QWidget,
    ) -> None:
        super().__init__(parent)
        self._tone = tone
        self._alpha = Tween(self, MOTION.normal)
        self._alpha.changed.connect(self._on_alpha)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        layout = QHBoxLayout(self)
        m = self.MARGIN
        layout.setContentsMargins(m + SPACE.md, m + SPACE.md, m + SPACE.sm, m + SPACE.md)
        layout.setSpacing(SPACE.md)
        self._icon_rect = QRectF(m + SPACE.md, m + SPACE.md + 1, 17, 17)
        layout.addSpacing(17 + SPACE.sm + 2)
        text = QVBoxLayout()
        text.setSpacing(2)
        self.title = label(title, "strong", wrap=True)
        text.addWidget(self.title)
        self.body = label(body, "caption", wrap=True)
        self.body.setProperty("tone", "secondary")
        self.body.setVisible(bool(body))
        text.addWidget(self.body)
        text.addStretch(1)
        layout.addLayout(text, 1)
        if action:
            text_, callback = action
            button = Button(text_, size="sm", variant="subtle")
            button.clicked.connect(callback)
            button.clicked.connect(self.dismiss)
            layout.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
        close = IconButton("x", self.dismiss, tooltip="Dismiss", size="sm")
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignTop)
        self.setFixedWidth(TOAST_WIDTH + 2 * m)
        self.setAccessibleName(f"{title}. {body}")
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.dismiss)
        manager().changed.connect(self.update)

    def show_for(self, ms: int) -> None:
        self.show()
        self.raise_()
        self._alpha.to(1.0)
        self._timer.start(ms)

    def dismiss(self) -> None:
        self._timer.stop()
        if self._alpha.target == 0.0:
            return
        self._alpha.to(0.0)
        if self._alpha.value == 0.0:
            self._finish()

    def _on_alpha(self, value: float) -> None:
        host = self.parent()
        if isinstance(host, ToastHost):
            host.relayout()
        self.update()
        if value == 0.0 and self._alpha.target == 0.0:
            self._finish()

    def _finish(self) -> None:
        self.hide()
        self.deleteLater()
        host = self.parent()
        if isinstance(host, ToastHost):
            host.forget(self)

    @property
    def opacity(self) -> float:
        return self._alpha.value

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        p = current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(self._alpha.value)
        m = self.MARGIN
        card = QRectF(self.rect()).adjusted(m, m, -m, -m)
        dark = manager().mode is ThemeMode.DARK
        _paint_shadow(painter, card, RADIUS.lg, 0.55 if dark else 0.22)
        painter.setPen(QPen(QColor(p.border_strong if dark else p.border), 1))
        painter.setBrush(QColor(p.elevated))
        painter.drawRoundedRect(card, RADIUS.lg, RADIUS.lg)
        paint_icon(
            painter, _ICONS.get(self._tone, "info"), tone_color(self._tone, p), self._icon_rect
        )


class ToastHost(QWidget):
    """A transparent layer over a window that stacks toasts at the bottom centre."""

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self._toasts: list[Toast] = []
        window.installEventFilter(self)
        self.setGeometry(window.rect())
        self.hide()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt override
        if watched is self.parent() and event.type() == QEvent.Type.Resize:
            self.relayout()
        return False

    def show_toast(
        self,
        title: str,
        body: str = "",
        *,
        tone: str = "neutral",
        action: tuple[str, Callable[[], object]] | None = None,
        long: bool = False,
    ) -> Toast:
        toast = Toast(title, body, tone, action, self)
        self._toasts.append(toast)
        toast.adjustSize()
        self.show()
        self.raise_()
        toast.show_for(TOAST_LONG_MS if long or tone in {"danger", "attention"} else TOAST_MS)
        self.relayout()
        return toast

    def toasts(self) -> list[Toast]:
        return list(self._toasts)

    def forget(self, toast: Toast) -> None:
        if toast in self._toasts:
            self._toasts.remove(toast)
        self.relayout()

    def relayout(self) -> None:
        window = self.parentWidget()
        if window is None:
            return
        if not self._toasts:
            self.hide()
            return
        width = max(t.width() for t in self._toasts)
        heights = [_height_for(t, width) for t in self._toasts]
        total = sum(heights) - Toast.MARGIN * (len(heights) - 1)
        x = (window.width() - width) // 2
        y = window.height() - total - SPACE.md
        self.setGeometry(x, y, width, total)
        top = 0
        for toast, height in zip(self._toasts, heights, strict=True):
            lift = round((1 - toast.opacity) * 12)
            toast.setGeometry(0, top + lift, width, height)
            top += height - Toast.MARGIN
        self.raise_()


def _height_for(widget: QWidget, width: int) -> int:
    layout = widget.layout()
    if layout is not None and layout.hasHeightForWidth():
        return layout.totalHeightForWidth(width)
    return widget.sizeHint().height()


class _Scrim(QWidget):
    """Dims the window behind a dialog."""

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self.setGeometry(window.rect())
        self._alpha = Tween(self, MOTION.normal)
        self._alpha.changed.connect(self.update)

    def fade(self, on: bool) -> None:
        self.show()
        self.raise_()
        self._alpha.to(1.0 if on else 0.0)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        dim = QColor(0, 0, 0)
        dim.setAlphaF((0.55 if manager().mode is ThemeMode.DARK else 0.32) * self._alpha.value)
        painter.fillRect(self.rect(), dim)


class Dialog(QDialog):
    """A modal card with an icon, title, message and up to three buttons.

    Use ``Dialog.confirm`` / ``Dialog.inform`` for the common cases.
    """

    WIDTH: Final = 440
    MARGIN: Final = 24

    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        body: str,
        *,
        tone: str = "neutral",
        icon: str | None = None,
        confirm: str = "OK",
        cancel: str | None = None,
        confirm_variant: str = "primary",
        details: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(title)
        self.setAccessibleName(title)
        self.setAccessibleDescription(body)
        m = self.MARGIN
        layout = QVBoxLayout(self)
        layout.setContentsMargins(m + SPACE.xl, m + SPACE.xl, m + SPACE.xl, m + SPACE.lg)
        layout.setSpacing(SPACE.md)
        head = QHBoxLayout()
        head.setSpacing(SPACE.md)
        head.addWidget(
            IconTile(icon or _ICONS.get(tone, "info"), tone if tone != "neutral" else "accent", 36),
            0,
            Qt.AlignmentFlag.AlignTop,
        )
        text = QVBoxLayout()
        text.setSpacing(SPACE.xs)
        self.title_label = label(title, "heading", wrap=True)
        text.addWidget(self.title_label)
        self.body_label: QLabel = label(body, "secondary", wrap=True)
        self.body_label.setVisible(bool(body))
        text.addWidget(self.body_label)
        head.addLayout(text, 1)
        layout.addLayout(head)
        if details is not None:
            layout.addWidget(details)
        buttons = QHBoxLayout()
        buttons.setSpacing(SPACE.sm)
        buttons.addStretch(1)
        if cancel:
            self.cancel_button: Button | None = Button(cancel, self.reject)
            buttons.addWidget(self.cancel_button)
        else:
            self.cancel_button = None
        self.confirm_button = Button(confirm, self.accept, variant=confirm_variant)
        self.confirm_button.setDefault(True)
        buttons.addWidget(self.confirm_button)
        layout.addSpacing(SPACE.sm)
        layout.addLayout(buttons)
        self.setFixedWidth(self.WIDTH + 2 * m)
        self._scrim: _Scrim | None = None
        manager().changed.connect(self.update)

    def showEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        parent = self.parentWidget()
        window = parent.window() if parent is not None else None
        if window is not None and window.isVisible():
            self._scrim = _Scrim(window)
            self._scrim.fade(True)
            self.adjustSize()
            centre = window.geometry().center()
            self.move(centre - QPoint(self.width() // 2, self.height() // 2 + 40))
        self.confirm_button.setFocus(Qt.FocusReason.TabFocusReason)
        super().showEvent(event)  # type: ignore[arg-type]

    def done(self, result: int) -> None:
        if self._scrim is not None:
            self._scrim.deleteLater()
            self._scrim = None
        super().done(result)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt override
        if event.key() == Qt.Key.Key_Escape and self.cancel_button is None:
            self.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        p = current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        m = self.MARGIN
        card = QRectF(self.rect()).adjusted(m, m, -m, -m)
        dark = manager().mode is ThemeMode.DARK
        _paint_shadow(painter, card, RADIUS.xl, 0.7 if dark else 0.3)
        painter.setPen(QPen(QColor(p.border_strong if dark else p.border), 1))
        painter.setBrush(QColor(p.elevated))
        painter.drawRoundedRect(card, RADIUS.xl, RADIUS.xl)

    @classmethod
    def confirm(
        cls,
        parent: QWidget | None,
        title: str,
        body: str,
        *,
        confirm: str,
        cancel: str = "Cancel",
        tone: str = "neutral",
        destructive: bool = False,
    ) -> bool:
        dialog = cls(
            parent,
            title,
            body,
            tone=tone,
            confirm=confirm,
            cancel=cancel,
            confirm_variant="danger" if destructive else "primary",
        )
        return dialog.exec() == QDialog.DialogCode.Accepted

    @classmethod
    def inform(
        cls, parent: QWidget | None, title: str, body: str, *, tone: str = "neutral"
    ) -> None:
        cls(parent, title, body, tone=tone, confirm="Got it").exec()
