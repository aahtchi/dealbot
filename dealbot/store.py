"""Remembers what was already sent, so the same item at the same price never alerts twice."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path


class SeenStore:
    def __init__(self, path: str | Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS sent (route TEXT, deal_key TEXT, price TEXT, sent_at REAL,"
            " PRIMARY KEY (route, deal_key, price))"
        )
        self.db.commit()

    @staticmethod
    def _p(price: float | None) -> str:
        return "" if price is None else f"{price:.2f}"

    def was_sent(self, route: str, key: str, price: float | None) -> bool:
        row = self.db.execute(
            "SELECT 1 FROM sent WHERE route=? AND deal_key=? AND price=?", (route, key, self._p(price))
        ).fetchone()
        return row is not None

    def mark_sent(self, route: str, key: str, price: float | None) -> None:
        self.db.execute(
            "INSERT OR IGNORE INTO sent VALUES (?,?,?,?)", (route, key, self._p(price), time.time())
        )
        self.db.commit()

    def prune(self, days: int = 45) -> None:
        self.db.execute("DELETE FROM sent WHERE sent_at < ?", (time.time() - days * 86400,))
        self.db.commit()

    def close(self) -> None:
        self.db.close()
