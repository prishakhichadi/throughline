"""Buttons and keyboard-shortcut hints, painted from the tokens.

Every button keeps the same size in every state. Hover eases in over 120 ms, press is
immediate, and keyboard focus draws a 2 px ring outside the button body, so nothing
shifts when focus moves (the old stylesheet thickened the border instead).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QPushButton, QSizePolicy, QWidget

from throughline.system import current_platform
from throughline.ui.assets import paint_icon, ui_font
from throughline.ui.motion import Tween
from throughline.ui.theme import current, manager
from throughline.ui.tokens import MOTION, RADIUS, SPACE, TYPE, mix

if TYPE_CHECKING:
    from collections.abc import Callable

    from PySide6.QtGui import QEnterEvent, QFocusEvent, QPaintEvent

    from throughline.ui.tokens import Palette

FOCUS_PAD: Final = 3
"""Room around the body for the focus ring, so focus never moves the layout."""

VARIANTS: Final = ("primary", "secondary", "ghost", "danger", "subtle")


@dataclass(frozen=True, slots=True)
class _Size:
    height: int
    font_px: int
    pad_x: int
    icon: int
    radius: int


_SIZES: Final = {
    "sm": _Size(26, TYPE.small, SPACE.md - 2, 14, RADIUS.sm),
    "md": _Size(32, TYPE.body, SPACE.md + 2, 16, RADIUS.md),
    "lg": _Size(40, TYPE.body_large, SPACE.lg + 2, 18, RADIUS.lg - 2),
}


@dataclass(frozen=True, slots=True)
class _Colors:
    fill: str | None
    fill_hover: str | None
    fill_pressed: str | None
    border: str | None
    text: str


def _colors(variant: str, p: Palette, checked: bool) -> _Colors:
    if checked:
        return _Colors(
            mix(p.accent, p.surface, 0.16),
            mix(p.accent, p.surface, 0.22),
            mix(p.accent, p.surface, 0.28),
            mix(p.accent, p.surface, 0.55),
            p.accent,
        )
    if variant == "primary":
        return _Colors(p.accent, p.accent_hover, p.accent_pressed, None, p.on_accent)
    if variant == "danger":
        return _Colors(
            p.danger, mix(p.danger, p.text, 0.12), mix(p.danger, p.text, 0.2), None, p.on_danger
        )
    if variant == "ghost":
        return _Colors(
            None, mix(p.text, p.canvas, 0.07), mix(p.text, p.canvas, 0.12), None, p.text_secondary
        )
    if variant == "subtle":
        return _Colors(
            mix(p.text, p.surface, 0.05),
            mix(p.text, p.surface, 0.09),
            mix(p.text, p.surface, 0.13),
            None,
            p.text,
        )
    return _Colors(
        p.surface,
        mix(p.text, p.surface, 0.04),
        mix(p.text, p.surface, 0.08),
        p.border_strong,
        p.text,
    )


class Button(QPushButton):
    """A button in one of ``VARIANTS`` and sizes ``sm``/``md``/``lg``.

    ``icon`` is a Lucide icon name. ``hint`` is a keyboard shortcut shown after the
    label (e.g. ``"Ctrl+Return"``), rendered with the platform's own key symbols.
    """

    def __init__(
        self,
        text: str = "",
        on_click: Callable[[], object] | None = None,
        *,
        variant: str = "secondary",
        size: str = "md",
        icon: str | None = None,
        hint: str | None = None,
        tooltip: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(text, parent)
        self._variant = variant
        self._size = _SIZES[size]
        self._icon = icon
        self._hint = shortcut_text(hint) if hint else ""
        self._hover = Tween(self, MOTION.fast)
        self._hover.changed.connect(self.update)
        self._pressed = False
        self.setProperty("variant", variant)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFont(ui_font(self._size.font_px, QFont.Weight.Medium))
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        if tooltip:
            self.setToolTip(tooltip)
        self.setAccessibleName(text or tooltip)
        if tooltip:
            self.setAccessibleDescription(tooltip)
        if on_click is not None:
            self.clicked.connect(on_click)
        self.pressed.connect(self._on_pressed)
        self.released.connect(self._on_released)
        manager().changed.connect(self.update)

    # ----------------------------------------------------------------- API

    @property
    def variant(self) -> str:
        return self._variant

    def set_icon(self, name: str | None) -> None:
        self._icon = name
        self.updateGeometry()
        self.update()

    def setText(self, text: str) -> None:  # noqa: N802 - Qt override
        super().setText(text)
        if not self.accessibleDescription():
            self.setAccessibleName(text)
        self.updateGeometry()

    # ----------------------------------------------------------------- geometry

    def _content_width(self) -> float:
        metrics = QFontMetricsF(self.font())
        width = 0.0
        if self._icon:
            width += self._size.icon
        if self.text():
            width += (SPACE.sm if self._icon else 0) + metrics.horizontalAdvance(self.text())
        if self._hint:
            hint_metrics = QFontMetricsF(ui_font(TYPE.caption))
            width += SPACE.sm + hint_metrics.horizontalAdvance(self._hint) + SPACE.sm
        return width

    @property
    def text_inset(self) -> int:
        """Pixels from the button's edge to its label: padding plus focus-ring room."""
        return self._size.pad_x + FOCUS_PAD

    @property
    def edge_inset(self) -> int:
        """Pixels from the widget's edge to the visible button: focus-ring room."""
        return FOCUS_PAD

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        s = self._size
        if self._icon and not self.text():
            side = s.height + 2 * FOCUS_PAD
            return QSize(side, side)
        width = self._content_width() + 2 * s.pad_x + 2 * FOCUS_PAD
        return QSize(round(width + 0.5), s.height + 2 * FOCUS_PAD)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return self.sizeHint()

    # ----------------------------------------------------------------- state

    def enterEvent(self, event: QEnterEvent) -> None:  # noqa: N802 - Qt override
        self._hover.to(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        self._hover.to(0.0)
        super().leaveEvent(event)  # type: ignore[arg-type]

    def focusInEvent(self, event: QFocusEvent) -> None:  # noqa: N802 - Qt override
        mouse = event.reason() == Qt.FocusReason.MouseFocusReason
        self.setProperty("_focus_reason", "mouse" if mouse else "keyboard")
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event: QFocusEvent) -> None:  # noqa: N802 - Qt override
        super().focusOutEvent(event)
        self.update()

    def _on_pressed(self) -> None:
        self._pressed = True
        self.update()

    def _on_released(self) -> None:
        self._pressed = False
        self.update()

    # ----------------------------------------------------------------- paint

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        p = current()
        s = self._size
        colors = _colors(self._variant, p, self.isCheckable() and self.isChecked())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(0.45)
        body = QRectF(self.rect()).adjusted(FOCUS_PAD, FOCUS_PAD, -FOCUS_PAD, -FOCUS_PAD)
        if self.hasFocus() and self.focusPolicy() != Qt.FocusPolicy.NoFocus and _show_focus(self):
            ring = QColor(p.accent)
            ring.setAlphaF(0.55)
            painter.setPen(QPen(ring, 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(body.adjusted(-2, -2, 2, 2), s.radius + 2, s.radius + 2)
        fill = colors.fill
        if self._pressed and colors.fill_pressed:
            fill = colors.fill_pressed
        elif colors.fill_hover and self._hover.value > 0:
            base = colors.fill or (p.canvas if self._variant == "ghost" else p.surface)
            fill = mix(colors.fill_hover, base, self._hover.value)
            if colors.fill is None and self._variant == "ghost":
                path = QPainterPath()
                path.addRoundedRect(body, s.radius, s.radius)
                tint = QColor(p.text)
                tint.setAlphaF(0.07 * self._hover.value + (0.05 if self._pressed else 0))
                painter.fillPath(path, tint)
                fill = None
        if fill:
            painter.setPen(QPen(QColor(colors.border), 1) if colors.border else Qt.PenStyle.NoPen)
            painter.setBrush(QColor(fill))
            inset = 0.5 if colors.border else 0
            painter.drawRoundedRect(body.adjusted(inset, inset, -inset, -inset), s.radius, s.radius)
        elif colors.border:
            painter.setPen(QPen(QColor(colors.border), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(body.adjusted(0.5, 0.5, -0.5, -0.5), s.radius, s.radius)

        text_color = colors.text
        if self._variant == "ghost" and self._hover.value > 0.5:
            text_color = p.text
        self._paint_content(painter, body, text_color)

    def _paint_content(self, painter: QPainter, body: QRectF, text_color: str) -> None:
        s = self._size
        x = body.left() + (body.width() - self._content_width()) / 2
        if self._icon and not self.text():
            x = body.left() + (body.width() - s.icon) / 2
        mid = body.center().y()
        if self._icon:
            paint_icon(painter, self._icon, text_color, QRectF(x, mid - s.icon / 2, s.icon, s.icon))
            x += s.icon + (SPACE.sm if self.text() else 0)
        if self.text():
            painter.setPen(QColor(text_color))
            painter.setFont(self.font())
            metrics = QFontMetricsF(self.font())
            width = metrics.horizontalAdvance(self.text())
            painter.drawText(
                QRectF(x, body.top(), width + 1, body.height()),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                self.text(),
            )
            x += width
        if self._hint:
            hint_font = ui_font(TYPE.caption)
            painter.setFont(hint_font)
            hint_color = QColor(text_color)
            hint_color.setAlphaF(0.62)
            painter.setPen(hint_color)
            painter.drawText(
                QRectF(x + SPACE.sm, body.top(), body.right() - x, body.height()),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                self._hint,
            )


def _show_focus(widget: QWidget) -> bool:
    """Show the ring for keyboard focus, not after a mouse click."""
    return bool(widget.property("_focus_reason") != "mouse")


class IconButton(Button):
    """A square icon-only button. ``tooltip`` doubles as its accessible name."""

    def __init__(
        self,
        icon: str,
        on_click: Callable[[], object] | None = None,
        *,
        tooltip: str,
        variant: str = "ghost",
        size: str = "md",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(
            "", on_click, variant=variant, size=size, icon=icon, tooltip=tooltip, parent=parent
        )
        self.setAccessibleName(tooltip)


# --------------------------------------------------------------------- shortcuts

_MAC_SYMBOLS: Final = {
    "ctrl": "⌃",
    "control": "⌃",
    "alt": "⌥",
    "option": "⌥",
    "shift": "⇧",
    "cmd": "⌘",
    "meta": "⌘",
    "command": "⌘",
}
_KEY_NAMES: Final = {
    "right": "→",
    "left": "←",
    "up": "↑",
    "down": "↓",
    "return": "↵",
    "enter": "↵",
    "space": "Space",
    "esc": "Esc",
    "escape": "Esc",
    "tab": "Tab",
    "page_up": "PgUp",
    "page_down": "PgDn",
    "pgup": "PgUp",
    "pgdown": "PgDn",
    "backspace": "⌫",
    "delete": "Del",
}


def shortcut_keys(shortcut: str) -> list[str]:
    """Split a shortcut into display keys.

    Accepts Qt style (``"Ctrl+Shift+K"``) and pynput style (``"<ctrl>+<alt>+o"``). On
    macOS, Qt's ``Ctrl`` means the Command key, as in every Mac app; pynput's
    ``<ctrl>`` stays Control because that's the key the global hotkey listens for.
    """
    mac = current_platform() == "darwin"
    pynput_style = "<" in shortcut
    keys: list[str] = []
    for raw in shortcut.split("+"):
        part = raw.strip().strip("<>").lower()
        if not part:
            continue
        if mac:
            if part == "ctrl" and not pynput_style:
                keys.append("⌘")
                continue
            if part in _MAC_SYMBOLS:
                keys.append(_MAC_SYMBOLS[part])
                continue
        elif part in {"cmd", "meta", "command"}:
            keys.append("Win")
            continue
        elif part in {"ctrl", "control", "alt", "shift"}:
            keys.append("Ctrl" if part == "control" else part.capitalize())
            continue
        keys.append(_KEY_NAMES.get(part, part.upper() if len(part) == 1 else part.capitalize()))
    return keys


def shortcut_text(shortcut: str) -> str:
    keys = shortcut_keys(shortcut)
    return "".join(keys) if current_platform() == "darwin" else "+".join(keys)


class Keycaps(QWidget):
    """A shortcut drawn as small key caps: ⌘ K, or Ctrl K."""

    def __init__(self, shortcut: str, parent: QWidget | None = None, *, dark: bool = False) -> None:
        super().__init__(parent)
        self._keys = shortcut_keys(shortcut)
        self._dark = dark
        self._font = ui_font(TYPE.caption, QFont.Weight.Medium)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("Shortcut " + " ".join(self._keys))
        manager().changed.connect(self.update)

    def set_shortcut(self, shortcut: str) -> None:
        self._keys = shortcut_keys(shortcut)
        self.updateGeometry()
        self.update()

    def _cap_widths(self) -> list[float]:
        metrics = QFontMetricsF(self._font)
        return [max(18.0, metrics.horizontalAdvance(k) + 10) for k in self._keys]

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        widths = self._cap_widths()
        return QSize(round(sum(widths) + 3 * max(0, len(widths) - 1)) + 1, 20)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt override
        p = current()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(self._font)
        x = 0.5
        fill = QColor("#FFFFFF" if self._dark else p.text)
        fill.setAlphaF(0.08 if self._dark else 0.06)
        border = QColor("#FFFFFF" if self._dark else p.text)
        border.setAlphaF(0.14 if self._dark else 0.12)
        text = QColor("#C9C9C5" if self._dark else p.text_secondary)
        for key, width in zip(self._keys, self._cap_widths(), strict=True):
            rect = QRectF(x, 0.5, width, 18)
            painter.setPen(QPen(border, 1))
            painter.setBrush(fill)
            painter.drawRoundedRect(rect, RADIUS.xs, RADIUS.xs)
            painter.setPen(text)
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, key)
            x += width + 3
