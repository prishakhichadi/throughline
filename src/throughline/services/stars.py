"""Remember which points the presenter starred as must-say, per deck.

Only hashes are written, never script text or file names. Points are matched by
their wording, so stars survive slides being added, removed or reordered.
"""

from __future__ import annotations

import hashlib
import json
import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from throughline.domain.model import Deck

logger = logging.getLogger(__name__)


def _digest(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()[:32]


class StarStore:
    """Reads and writes ``stars.json``. Losing it only loses stars, never a deck."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def restore(self, deck: Deck) -> Deck:
        """Return ``deck`` with its remembered points starred."""
        if deck.source_path is None:
            return deck
        starred = set(self._load().get(_digest(str(deck.source_path)), ()))
        return deck.with_must_say([p.id for p in deck.points if _digest(p.text) in starred])

    def remember(self, deck: Deck) -> None:
        if deck.source_path is None:
            return
        stars = self._load()
        key = _digest(str(deck.source_path))
        starred = [_digest(p.text) for p in deck.points if p.must_say]
        if starred:
            stars[key] = starred
        else:
            stars.pop(key, None)
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self._path.with_suffix(".tmp")
            temporary.write_text(json.dumps(stars, indent=2), encoding="utf-8")
            temporary.replace(self._path)
        except OSError:
            logger.exception("Could not save must-say stars")

    def _load(self) -> dict[str, list[str]]:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            logger.warning("Must-say stars unreadable (%s); starting fresh", exc)
            return {}
        if not isinstance(raw, dict):
            return {}
        return {str(k): [str(s) for s in v] for k, v in raw.items() if isinstance(v, list)}
