"""Sentence embedding interface and the production implementation."""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

import numpy as np

from throughline.errors import ModelUnavailableError

if TYPE_CHECKING:
    from collections.abc import Sequence

    import numpy.typing as npt

logger = logging.getLogger(__name__)


@runtime_checkable
class Embedder(Protocol):
    """Maps texts to L2-normalised vectors so a dot product is cosine similarity."""

    @property
    def model_id(self) -> str:
        """Stable identifier used as part of the embedding cache key."""
        ...

    def encode(self, texts: Sequence[str]) -> npt.NDArray[np.float32]:
        """Return an array of shape ``(len(texts), dim)`` with unit-length rows."""
        ...


def normalize_rows(vectors: npt.NDArray[np.float32]) -> npt.NDArray[np.float32]:
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    normalized: npt.NDArray[np.float32] = (vectors / norms).astype(np.float32, copy=False)
    return normalized


class Model2VecEmbedder:
    """Static (distilled) sentence embeddings via model2vec.

    Encoding is ~0.1 ms per sentence on a laptop CPU with
    no ONNX or torch runtime, and on our fixtures it separates paraphrases
    from ad-libs better than MiniLM. Loading is lazy and thread-safe.
    """

    def __init__(self, model_id: str) -> None:
        self._model_id = model_id
        self._model: Any = None
        self._lock = threading.Lock()

    @property
    def model_id(self) -> str:
        return self._model_id

    def load(self) -> Any:
        """Load (and download on first use) the model. Safe to call repeatedly."""
        with self._lock:
            if self._model is not None:
                return self._model
            try:
                from model2vec import StaticModel

                self._model = StaticModel.from_pretrained(self._model_id)
            except (OSError, ValueError) as exc:
                raise ModelUnavailableError(
                    f"Couldn't load the language model {self._model_id}.",
                    fix="Check your internet connection for the one-time download, then retry.",
                ) from exc
            logger.info("Loaded embedding model %s", self._model_id)
            return self._model

    def encode(self, texts: Sequence[str]) -> npt.NDArray[np.float32]:
        if not texts:
            return np.zeros((0, 0), dtype=np.float32)
        vectors = np.asarray(self.load().encode(list(texts)), dtype=np.float32)
        return normalize_rows(vectors)
