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
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS verdicts (deal_key TEXT, price TEXT, verdict TEXT, scored_at REAL,"
            " PRIMARY KEY (deal_key, price))"
        )
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS feedback (msg_id TEXT PRIMARY KEY, rating TEXT, deal_key TEXT,"
            " title TEXT, verdict TEXT, price TEXT, at REAL)"
        )
        self.db.commit()

    # ── AI verdict cache: same item at same price is never scored (or paid for) twice ──
    def get_verdict(self, key: str, price: float | None) -> str | None:
        row = self.db.execute("SELECT verdict FROM verdicts WHERE deal_key=? AND price=?",
                              (key, self._p(price))).fetchone()
        return row[0] if row else None

    def put_verdict(self, key: str, price: float | None, verdict_json: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO verdicts VALUES (?,?,?,?)",
                        (key, self._p(price), verdict_json, time.time()))
        self.db.commit()

    # ── Your thumbs up / down ratings ──
    def add_feedback(self, msg_id: str, rating: str, key: str, title: str, verdict: str,
                     price: str, at: float) -> bool:
        cur = self.db.execute("INSERT OR IGNORE INTO feedback VALUES (?,?,?,?,?,?,?)",
                              (msg_id, rating, key, title, verdict, price, at))
        self.db.commit()
        return cur.rowcount > 0

    def recent_feedback(self, limit: int = 20) -> list[tuple]:
        return self.db.execute("SELECT rating, title, verdict, price FROM feedback ORDER BY at DESC LIMIT ?",
                               (limit,)).fetchall()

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
        self.db.execute("DELETE FROM verdicts WHERE scored_at < ?", (time.time() - days * 86400,))
        self.db.commit()

    def close(self) -> None:
        self.db.close()
