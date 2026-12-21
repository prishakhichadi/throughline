"""User settings: validated, versioned and migrated."""

from __future__ import annotations

from enum import Enum
from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from throughline.models.registry import SPEECH_MODELS

SETTINGS_VERSION: Final = 2


class Mode(Enum):
    REHEARSAL = "rehearsal"
    """Rich feedback: live transcript, every missed point, pace hints."""
    LIVE = "live"
    """Calm: current and next point, key points only, nothing flashing."""


class Sensitivity(Enum):
    """How readily a spoken sentence counts as matching the script."""

    RELAXED = "relaxed"
    """Accepts loose paraphrases; may occasionally match the wrong point."""
    BALANCED = "balanced"
    STRICT = "strict"
    """Only close matches; fewer false matches, more 'low confidence'."""


class SummaryProvider(Enum):
    LOCAL = "local"
    OLLAMA = "ollama"
    OPENAI = "openai"
    ANTHROPIC = "anthropic"

    @property
    def is_cloud(self) -> bool:
        return self in {SummaryProvider.OPENAI, SummaryProvider.ANTHROPIC}


class OverlayCorner(Enum):
    TOP_LEFT = "top_left"
    TOP_RIGHT = "top_right"
    BOTTOM_LEFT = "bottom_left"
    BOTTOM_RIGHT = "bottom_right"
    TOP_CENTER = "top_center"
    BOTTOM_CENTER = "bottom_center"


class _Section(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True, validate_default=True)


class SpeechSettings(_Section):
    model: str = "base.en"
    language: str = "en"
    """ISO 639-1 code, or "auto" to detect (requires a multilingual model)."""
    microphone: str | None = None
    """Device name; ``None`` uses the system default."""
    cpu_threads: Annotated[int, Field(ge=1, le=16)] = 4

    @field_validator("model")
    @classmethod
    def _known_model(cls, value: str) -> str:
        if value not in SPEECH_MODELS:
            raise ValueError(f"unknown speech model {value!r}")
        return value


class TrackingSettings(_Section):
    sensitivity: Sensitivity = Sensitivity.BALANCED
    calibration_offset: Annotated[float, Field(ge=-0.15, le=0.15)] = 0.0
    """Shift applied to the match threshold by the onboarding calibration."""
    auto_advance: bool = False
    ghost_mode: bool = True


class OverlaySettings(_Section):
    corner: OverlayCorner = OverlayCorner.TOP_RIGHT
    """Where a new or reset overlay goes, until the presenter drags it."""
    x: int | None = None
    y: int | None = None
    width: Annotated[int, Field(ge=280, le=2400)] = 560
    height: Annotated[int, Field(ge=96, le=1400)] = 168
    opacity: Annotated[float, Field(ge=0.3, le=1.0)] = 0.92
    screen: str | None = None
    """Screen name to show the overlay on; ``None`` uses the primary screen."""
    click_through: bool = False
    compact: bool = False
    text_scale: Annotated[float, Field(ge=0.75, le=2.0)] = 1.0


class HotkeySettings(_Section):
    toggle_overlay: str = "<ctrl>+<alt>+o"
    next_slide: str = "<ctrl>+<alt>+<right>"
    previous_slide: str = "<ctrl>+<alt>+<left>"
    pause_listening: str = "<ctrl>+<alt>+p"
    skip_point: str = "<ctrl>+<alt>+s"
    follow_presentation_keys: bool = True
    """Advance with the arrow/space keys pressed in PowerPoint or Keynote."""


class PrivacySettings(_Section):
    summary_provider: SummaryProvider = SummaryProvider.LOCAL
    ollama_model: str = "llama3.2:3b"
    ollama_url: str = "http://127.0.0.1:11434"
    openai_model: str = "gpt-4o-mini"
    anthropic_model: str = "claude-haiku-5-5"
    keep_history: bool = True
    usage_analytics: bool = False
    crash_reports: bool = False


class Settings(_Section):
    version: Literal[2] = SETTINGS_VERSION
    mode: Mode = Mode.REHEARSAL
    onboarding_complete: bool = False
    check_for_updates: bool = True
    speech: SpeechSettings = SpeechSettings()
    tracking: TrackingSettings = TrackingSettings()
    overlay: OverlaySettings = OverlaySettings()
    hotkeys: HotkeySettings = HotkeySettings()
    privacy: PrivacySettings = PrivacySettings()

    @property
    def cloud_enabled(self) -> bool:
        """True when any text may leave the device (shown in the privacy badge)."""
        return self.privacy.summary_provider.is_cloud
