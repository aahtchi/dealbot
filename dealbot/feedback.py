"""Your 👍 / 👎 taps on alerts.

Each alert has two buttons. Tapping one posts a tiny message to your private feedback
topic on ntfy. Next run, the bot reads those, saves them, and shows your recent ratings
to the AI so its FLIP / SKIP calls drift toward your own judgment."""
from __future__ import annotations

import json
import os

from .http import get
from .models import Deal


def buttons(deal: Deal, cfg: dict) -> list[dict]:
    topic = os.environ.get(cfg.get("feedback", {}).get("topic_env", "NTFY_TOPIC_FEEDBACK"))
    if not topic:
        return []
    server = cfg.get("ntfy", {}).get("server", "https://ntfy.sh").rstrip("/")
    base = {"k": deal.fingerprint, "t": deal.title[:90],
            "v": deal.verdict.verdict if deal.verdict else "", "p": deal.price}
    return [
        {"action": "http", "label": "👍 Good", "url": f"{server}/{topic}",
         "method": "POST", "body": json.dumps({**base, "r": "up"}), "clear": True},
        {"action": "http", "label": "👎 Not for me", "url": f"{server}/{topic}",
         "method": "POST", "body": json.dumps({**base, "r": "down"}), "clear": True},
    ]


def collect(cfg: dict, seen, state) -> int:
    """Pull new ratings from ntfy into the database. Returns how many were new."""
    topic = os.environ.get(cfg.get("feedback", {}).get("topic_env", "NTFY_TOPIC_FEEDBACK"))
    if not topic or seen is None:
        return 0
    server = cfg.get("ntfy", {}).get("server", "https://ntfy.sh").rstrip("/")
    since = state.get("feedback_since") or "12h"     # ntfy keeps messages ~12 hours
    raw = get(f"{server}/{topic}/json?poll=1&since={since}").decode("utf-8", "replace")
    new = 0
    for line in raw.splitlines():
        try:
            ev = json.loads(line)
            if ev.get("event") != "message":
                continue
            body = json.loads(ev.get("message", "{}"))
        except ValueError:
            continue
        if seen.add_feedback(ev["id"], body.get("r", ""), body.get("k", ""), body.get("t", ""),
                             body.get("v", ""), str(body.get("p", "")), ev.get("time", 0)):
            new += 1
        state.set("feedback_since", ev["id"])
    return new


def prompt_examples(seen, limit: int = 20) -> str:
    """Recent ratings, written for the AI."""
    rows = seen.recent_feedback(limit) if seen else []
    if not rows:
        return ""
    lines = []
    for rating, title, verdict, price in rows:
        mine = "liked it" if rating == "up" else "did NOT like it"
        ai = f"you said {verdict}" if verdict else "unscored"
        lines.append(f"- {title} (${price}): {ai}; the reseller {mine}")
    return ("The reseller's recent ratings of your past calls (learn their taste from these):\n"
            + "\n".join(lines))

