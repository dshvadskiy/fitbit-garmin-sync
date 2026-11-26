"""Optional local record of uploaded measurements.

Deduplication against Garmin's own list is the primary guard. The state file
adds a second one for local/cron use: an entry you deleted in Garmin on purpose
won't be uploaded again.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path


class SyncState:
    def __init__(self, path: Path | None, keep_days: int = 120):
        self.path = path
        self.keep_days = keep_days
        self.uploaded: dict[str, str] = {}
        if path and path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            self.uploaded = dict(data.get("uploaded", {}))

    def __contains__(self, key: str) -> bool:
        return key in self.uploaded

    def mark(self, key: str) -> None:
        self.uploaded[key] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    def save(self) -> None:
        if not self.path:
            return
        cutoff = datetime.now(UTC) - timedelta(days=self.keep_days)
        kept = {
            k: v
            for k, v in self.uploaded.items()
            if datetime.fromisoformat(k.replace("Z", "+00:00")) >= cutoff
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".state-", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"uploaded": kept}, fh, indent=2, sort_keys=True)
        os.replace(tmp, self.path)
