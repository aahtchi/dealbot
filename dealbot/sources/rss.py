"""Any ordinary deal-blog RSS feed (Hip2Save, 9to5Toys, ...). No key needed.
Each feed in config is {name = "...", url = "..."}; the name is shown as "via <name>"."""
from __future__ import annotations

import re
from email.utils import parsedate_to_datetime

from .. import parse
from ..http import each_feed, first
from ..models import Deal


def _image(it: dict, html: str) -> str | None:
    for tag in ("content", "thumbnail", "enclosure"):
        for _, attrs in it.get(tag, []):
            url = attrs.get("url")
            if url and (attrs.get("medium") == "image" or re.search(r"\.(jpe?g|png|webp)", url, re.I)):
                return url
    m = re.search(r'<img[^>]+src="([^"]+)"', html)
    return m.group(1) if m else None


def fetch(cfg: dict, state=None) -> list[Deal]:
    deals, seen = [], set()
    feeds = cfg.get("feeds", [])
    names = {f["url"]: f.get("name", "RSS") for f in feeds}
    for url, items in each_feed([f["url"] for f in feeds]):
        label = names[url]
        for it in items:
            link = first(it, "link")
            sid = first(it, "guid") or link
            if sid in seen:
                continue
            seen.add(sid)
            html = first(it, "encoded") or first(it, "description")
            title = parse.clean_html(first(it, "title"))
            desc = parse.clean_html(html)[:3000]
            posted = first(it, "pubDate")
            try:
                when = parsedate_to_datetime(posted) if posted else None
            except (TypeError, ValueError):
                when = None
            deals.append(Deal(
                title=title, url=link, source=label.lower().replace(" ", ""), source_label=label,
                source_id=sid, store=parse.find_store(title, desc), price=parse.price_from_title(title),
                image=_image(it, html), posted_at=when, description=desc,
            ))
    return deals
