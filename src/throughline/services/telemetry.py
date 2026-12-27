"""Opt-in, anonymous usage counts. Off by default; never text, audio or paths.

Events are reduced to a fixed allow-list of names and numeric properties and
queued in a local file. Nothing is sent unless the user opted in *and* an
endpoint has been configured (none is configured in this repository). The
local queue lets users inspect exactly what would be sent.
"""

from __future__ import annotations

import json
import logging
import time
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from pathlib import Path

logger = logging.getLogger(__name__)

ENDPOINT: Final[str | None] = None
ALLOWED_EVENTS: Final = frozenset(
    {"app_started", "onboarding_completed", "session_finished", "report_exported"}
)
ALLOWED_PROPERTIES: Final = frozenset(
    {"version", "os", "mode", "duration_min", "slides", "coverage", "speech_model", "format"}
)
MAX_QUEUE_LINES: Final = 500


def sanitize(properties: dict[str, object]) -> dict[str, str | int | float | bool]:
    """Keep allow-listed keys with scalar values; strings are capped short."""
    clean: dict[str, str | int | float | bool] = {}
    for key, value in properties.items():
        if key not in ALLOWED_PROPERTIES:
            continue
        if isinstance(value, bool | int | float):
            clean[key] = round(value, 2) if isinstance(value, float) else value
        elif isinstance(value, str):
            clean[key] = value[:24]
    return clean


class Telemetry:
    def __init__(self, queue_file: Path, *, enabled: bool) -> None:
        self._queue_file = queue_file
        self.enabled = enabled

    def track(self, event: str, **properties: object) -> bool:
        """Queue an event if the user opted in. Returns whether it was queued."""
        if not self.enabled or event not in ALLOWED_EVENTS:
            return False
        record = {"event": event, "day": time.strftime("%Y-%m-%d"), **sanitize(properties)}
        try:
            self._queue_file.parent.mkdir(parents=True, exist_ok=True)
            lines = self.queued()[-(MAX_QUEUE_LINES - 1) :]
            lines.append(json.dumps(record, sort_keys=True))
            self._queue_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        except OSError:
            logger.debug("Could not queue usage event", exc_info=True)
            return False
        return True

    def queued(self) -> list[str]:
        if not self._queue_file.exists():
            return []
        return [line for line in self._queue_file.read_text(encoding="utf-8").splitlines() if line]

    def clear(self) -> None:
        self._queue_file.unlink(missing_ok=True)
