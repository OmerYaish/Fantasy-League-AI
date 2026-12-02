"""Read side of the local UEFA-portrait mapping (see `portrait_sync`).

The API attaches `portrait_url` to players when the mapping file for the current season exists and
portraits are enabled. Only portraits whose image is known to load (or was not checked) are served;
missing and low-resolution ones are left out so the Sport5 photo is shown instead.
"""
from __future__ import annotations

import json
from pathlib import Path

from app.services.portrait_sync import mapping_path

SERVED_STATUSES = {"ok", "unchecked"}


class PortraitStore:
    def __init__(self, directory: Path, enabled: bool = True):
        self._directory = directory
        self._enabled = enabled
        self._cache: dict[int, tuple[float, dict[int, str]]] = {}

    def urls(self, sport5_season_id: int) -> dict[int, str]:
        """Sport5 player id -> portrait URL; empty when disabled or when no mapping file exists."""
        if not self._enabled:
            return {}
        path = mapping_path(self._directory, sport5_season_id)
        try:
            mtime = path.stat().st_mtime
        except FileNotFoundError:
            return {}
        cached = self._cache.get(sport5_season_id)
        if cached and cached[0] == mtime:
            return cached[1]
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        urls = {int(pid): p["url"] for pid, p in doc.get("portraits", {}).items() if p.get("image_status") in SERVED_STATUSES}
        self._cache[sport5_season_id] = (mtime, urls)
        return urls
