"""Decide In-store vs Online vs Both, and add tags like clearance / price error."""
from __future__ import annotations

import re

from .models import BOTH, IN_STORE, ONLINE, Deal

_IN_STORE = [
    r"in[- ]store", r"in[- ]warehouse", r"\bb&m\b", r"brick (?:and|&) mortar", r"\bymmv\b",
    r"store pickup only", r"pick (?:it )?up in[- ]store", r"store only", r"in stores?\b",
    r"local(?:ly)? (?:stores?|clearance)", r"hidden clearance", r"check (?:your )?local",
    r"may vary by (?:location|store)", r"varies by (?:location|store)", r"\bin[- ]club\b",
]
_ONLINE_ONLY = [r"online[- ]only", r"online exclusive", r"\bonline\b.*\bonly\b"]
_ONLINE = [
    r"free (?:s&h|shipping|ship)", r"shipping is free", r"ships? free", r"\bw/ code\b",
    r"\bcoupon code\b", r"at checkout", r"\bshipping\b", r"\bprime\b", r"\bonline\b", r"\bdelivery\b",
]

_TAGS = {
    "clearance": r"clearance",
    "ymmv": r"\bymmv\b|may vary",
    "price_error": r"price (?:error|mistake|glitch)|pricing error|glitch",
}


def _any(patterns: list[str], text: str) -> bool:
    return any(re.search(p, text, re.I) for p in patterns)


def fulfillment(deal: Deal) -> str:
    t = deal.text
    in_store = _any(_IN_STORE, t)
    if _any(_ONLINE_ONLY, t):
        return ONLINE
    online = _any(_ONLINE, t)
    if in_store and online:
        return BOTH
    if in_store:
        return IN_STORE
    return ONLINE


def tag(deal: Deal, price_error_pct: float) -> list[str]:
    tags = [name for name, pat in _TAGS.items() if re.search(pat, deal.text, re.I)]
    if deal.pct_off is not None and deal.pct_off >= price_error_pct and "price_error" not in tags:
        tags.append("price_error")
    return tags
