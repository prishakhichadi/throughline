"""Where Throughline keeps its files on each OS."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from throughline.branding import APP_ID, ORGANIZATION

_DATA_DIR_OVERRIDE = "THROUGHLINE_DATA_DIR"


@dataclass(frozen=True, slots=True)
class AppPaths:
    data: Path
    cache: Path
    logs: Path

    @property
    def settings_file(self) -> Path:
        return self.data / "settings.json"

    @property
    def history(self) -> Path:
        return self.data / "history"

    @property
    def stars_file(self) -> Path:
        return self.data / "stars.json"

    @property
    def models(self) -> Path:
        return self.cache / "models"

    @property
    def embeddings(self) -> Path:
        return self.cache / "embeddings"

    @classmethod
    def default(cls) -> AppPaths:
        """Platform-standard locations; ``THROUGHLINE_DATA_DIR`` overrides all of them."""
        override = os.environ.get(_DATA_DIR_OVERRIDE)
        if override:
            root = Path(override)
            return cls(root / "data", root / "cache", root / "logs")
        from platformdirs import PlatformDirs

        dirs = PlatformDirs(APP_ID, ORGANIZATION)
        return cls(Path(dirs.user_data_dir), Path(dirs.user_cache_dir), Path(dirs.user_log_dir))
