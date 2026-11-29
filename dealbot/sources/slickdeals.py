"""Slickdeals public RSS (front page, popular, and keyword searches). No key needed."""
from __future__ import annotations

import re
from email.utils import parsedate_to_datetime

from .. import parse
from ..http import each_feed, first
from ..models import Deal

_DOMAIN_RE = re.compile(r"\[\s*([a-z0-9.-]+\.[a-z]{2,})\s*\]", re.I)


def _store(title: str, desc: str) -> str | None:
    m = _DOMAIN_RE.search(desc)
    if m:
        dom = m.group(1).lower().removeprefix("www.").split(".")[0]
        if dom in parse.STORE_ALIASES:
            return parse.STORE_ALIASES[dom]
    lead = desc.split(".")[0] if desc else ""
    return parse.find_store(lead, title, desc)


def fetch(cfg: dict, state=None) -> list[Deal]:
    deals, seen = [], set()
    min_thumbs = cfg.get("min_thumbs", 0)
    for _url, items in each_feed(cfg.get("feeds", [])):
        for it in items:
            sid = first(it, "guid") or first(it, "link")
            if sid in seen:
                continue
            seen.add(sid)
            title = parse.clean_html(first(it, "title"))
            encoded = first(it, "encoded")
            # The full post ("encoded") has more detail (store links, SKUs) than the summary.
            full = re.sub(r"^\s*Thumb Score:\s*[+-]?\d+\s*", "", parse.clean_html(encoded))
            desc = full or parse.clean_html(first(it, "description"))
            img = re.search(r'<img[^>]+src="([^"]+)"', encoded)
            thumbs = re.search(r"Thumb Score:\s*([+-]?\d+)", encoded)
            score = int(thumbs.group(1)) if thumbs else None
            if score is not None and score < min_thumbs:
                continue
            posted = first(it, "pubDate")
            deals.append(Deal(
                title=title,
                url=first(it, "link"),
                source="slickdeals",
                source_id=sid,
                store=_store(title, desc),
                price=parse.price_from_title(title),
                image=img.group(1) if img else None,
                posted_at=parsedate_to_datetime(posted) if posted else None,
                description=desc,
                score=score,
            ))
    return deals
