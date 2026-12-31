"""Small reusable widgets built on the design tokens."""

from __future__ import annotations

from typing import Final

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QFont, QFontMetrics
from PySide6.QtWidgets import (
    QLabel,
    QSizePolicy,
    QWidget,
)

from throughline.ui.assets import display_font, mono_font, ui_font
from throughline.ui.tokens import TRACK, TYPE

_ROLE_TONES: Final = {"secondary": "secondary", "muted": "muted", "caption": "muted"}


def role_font(role: str) -> QFont:
    """The font for a text role. Fonts live in code, never in the stylesheet."""
    weight = QFont.Weight
    if role == "display":
        return display_font(TYPE.display)
    if role == "micro":
        return mono_font(TYPE.micro)
    sizes: dict[str, tuple[int, QFont.Weight, float]] = {
        "title": (TYPE.title, weight.DemiBold, TRACK.title),
        "heading": (TYPE.heading, weight.DemiBold, TRACK.heading),
        "subtitle": (TYPE.heading, weight.DemiBold, TRACK.heading),
        "strong": (TYPE.body, weight.DemiBold, 0.0),
        "body": (TYPE.body, weight.Normal, 0.0),
        "small": (TYPE.small, weight.Normal, 0.0),
        "secondary": (TYPE.body, weight.Normal, 0.0),
        "muted": (TYPE.body, weight.Normal, 0.0),
        "caption": (TYPE.caption, weight.Normal, 0.0),
    }
    px, w, tracking = sizes.get(role, sizes["body"])
    font = ui_font(px, w)
    if tracking:
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, tracking)
    return font


def apply_role(widget: QWidget, role: str) -> None:
    widget.setFont(role_font(role))
    tone = _ROLE_TONES.get(role)
    if tone:
        widget.setProperty("tone", tone)


def label(text: str = "", role: str | None = None, *, wrap: bool = False) -> QLabel:
    widget = QLabel(text.upper() if role == "micro" else text)
    if role:
        apply_role(widget, role)
    widget.setWordWrap(wrap)
    widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return widget


class FitLabel(QLabel):
    """Word-wrapped label that shrinks its font (within limits) to fit its box.

    Long sentences stay fully readable instead of being clipped; short ones
    get the largest size, which is what you want when glancing from a metre away.
    """

    def __init__(self, max_px: int, min_px: int, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._max_px = max_px
        self._min_px = min_px
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(min_px * 2)

    def set_limits(self, max_px: int, min_px: int) -> None:
        self._max_px, self._min_px = max_px, min_px
        self._fit()

    def setText(self, text: str) -> None:  # noqa: N802 - Qt override
        super().setText(text)
        self._fit()

    def resizeEvent(self, event: object) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)  # type: ignore[arg-type]
        self._fit()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(self._min_px * 4, self._min_px * 2)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(self._max_px * 10, self._max_px * 2)

    def _fit(self) -> None:
        # A little slack, because QLabel lays text out slightly taller than the
        # metrics say and the last line's descenders would otherwise be clipped.
        width, height = max(self.width(), 1), max(self.height() - 6, 1)
        font = self.font()
        size = self._max_px
        while size > self._min_px:
            font.setPixelSize(size)
            bounds = QFontMetrics(font).boundingRect(
                QRect(0, 0, width, 10_000), Qt.TextFlag.TextWordWrap, self.text()
            )
            if bounds.height() <= height:
                break
            size -= 1
        font.setPixelSize(size)
        self.setFont(font)
