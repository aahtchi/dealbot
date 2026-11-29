"""Woot official developer API (developer.woot.com). Needs a free key in WOOT_API_KEY.
Limits: 1 request/second, 1,000 requests/day, so this source runs every `every_minutes`."""
from __future__ import annotations

import os
import time
from datetime import datetime

from ..http import get_json
from ..models import Deal

API = "https://developer.woot.com/feed/{feed}?page={page}"


def _num(obj, which="Minimum"):
    if isinstance(obj, dict):
        return obj.get(which)
    return obj if isinstance(obj, (int, float)) else None


def fetch(cfg: dict, state=None) -> list[Deal]:
    key = os.environ.get(cfg.get("key_env", "WOOT_API_KEY"))
    if not key:
        print("   woot: waiting for WOOT_API_KEY (skipped)")
        return []
    deals, seen = [], set()
    for feed in cfg.get("feeds", ["Clearance", "All"]):
        for page in range(1, cfg.get("max_pages", 3) + 1):
            data = get_json(API.format(feed=feed, page=page), headers={"x-api-key": key})
            time.sleep(1.1)   # stay under 1 request/second
            for it in data.get("Items", []):
                oid = it.get("OfferId")
                if not oid or oid in seen or it.get("IsSoldOut"):
                    continue
                seen.add(oid)
                price, normal = _num(it.get("SalePrice")), _num(it.get("ListPrice"))
                start = it.get("StartDate")
                cond = it.get("Condition") or ""
                deals.append(Deal(
                    title=it.get("Title", ""), url=it.get("Url", ""), source="woot", source_label="Woot",
                    source_id=str(oid), store="Woot", price=price, normal_price=normal,
                    image=it.get("Photo"),
                    posted_at=datetime.fromisoformat(start.replace("Z", "+00:00")) if start else None,
                    description=f"{it.get('Subtitle') or ''} Condition: {cond}. Ships from Woot. Online.",
                    category=(it.get("Categories") or [None])[0],
                ))
            if page >= data.get("TotalPages", 1):
                break
    return deals
