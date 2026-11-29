"""DealNews public RSS: comes with store, price, category and an image. No key needed."""
from __future__ import annotations

import re
from email.utils import parsedate_to_datetime

from .. import parse
from ..http import first, get, rss_items
from ..models import Deal


def fetch(cfg: dict) -> list[Deal]:
    deals, seen = [], set()
    for url in cfg.get("feeds", []):
        for it in rss_items(get(url)):
            link = first(it, "link")
            guid = first(it, "guid") or link
            m = re.search(r"/(\d+)\.html", guid)
            sid = m.group(1) if m else guid
            if sid in seen:
                continue
            seen.add(sid)
            raw_desc = first(it, "description")
            img = next((a.get("url") for _, a in it.get("content", []) if a.get("url")), None)
            price_txt = first(it, "price")
            try:
                price = float(price_txt) if price_txt else None
            except ValueError:
                price = None
            posted = first(it, "pubDate")
            deals.append(Deal(
                title=parse.clean_html(first(it, "title")),
                url=link,
                source="dealnews",
                source_id=sid,
                store=parse.canonical_store(first(it, "retailer")),
                price=price,
                image=img,
                posted_at=parsedate_to_datetime(posted) if posted else None,
                description=parse.clean_html(raw_desc),
                category=first(it, "category") or None,
                sale_event=first(it, "dealType") == "sale",
            ))
    return deals
