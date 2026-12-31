"""Exception hierarchy.

Every error a user can hit derives from :class:`ThroughlineError` and carries
a plain-language ``message`` plus a ``fix`` telling them what to do. Technical
detail belongs in the chained ``__cause__`` and the log, not in the UI.
"""

from __future__ import annotations


class ThroughlineError(Exception):
    """Base class for expected, user-explainable failures."""

    def __init__(self, message: str, *, fix: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.fix = fix

    def user_text(self) -> str:
        return f"{self.message} {self.fix}".strip()


class DeckImportError(ThroughlineError):
    """A deck or script file could not be read."""


class AudioDeviceError(ThroughlineError):
    """The microphone is missing, busy or not permitted."""


class ModelUnavailableError(ThroughlineError):
    """A speech or embedding model could not be downloaded or loaded."""


class ProviderError(ThroughlineError):
    """An optional summary provider (Ollama, OpenAI, Anthropic) failed."""
