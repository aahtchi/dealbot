"""Small JSON memory between runs: when each source last ran, X 'since' ids, etc.
Lives in state/ next to the alert memory, so GitHub keeps it between runs too."""
from __future__ import annotations

import json
import time
from pathlib import Path


class State:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            self.data = {}

    def get(self, key: str, default=None):
        return self.data.get(key, default)

    def set(self, key: str, value) -> None:
        self.data[key] = value

    def due(self, source: str, every_minutes: float) -> bool:
        """True if this source hasn't run in the last `every_minutes` (1 min of slack for cron drift)."""
        last = self.data.get(f"last_run:{source}", 0)
        return time.time() - last >= max(0, every_minutes - 1) * 60

    def ran(self, source: str) -> None:
        self.data[f"last_run:{source}"] = time.time()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=1), encoding="utf-8")
