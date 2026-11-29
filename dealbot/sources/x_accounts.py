"""Posts from deal accounts you follow on X, via the official X API (pay-per-use).
Needs X_BEARER_TOKEN. Cost control: only NEW posts since last check are requested
(X bills per post returned), at most `max_per_check` per account, every `every_minutes`."""
from __future__ import annotations

import os
import re
from datetime import datetime
from urllib.parse import urlencode

from .. import parse
from ..http import get_json
from ..models import Deal

API = "https://api.x.com/2"


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"https://t\.co/\S+", "", text)).strip()


def fetch(cfg: dict, state=None) -> list[Deal]:
    token = os.environ.get(cfg.get("key_env", "X_BEARER_TOKEN"))
    if not token:
        print("   x: waiting for X_BEARER_TOKEN (skipped)")
        return []
    auth = {"Authorization": f"Bearer {token}"}
    deals = []
    for handle in cfg.get("accounts", []):
        handle = handle.lstrip("@")
        uid = state.get(f"x_uid:{handle}") if state else None
        if not uid:
            uid = get_json(f"{API}/users/by/username/{handle}", headers=auth)["data"]["id"]
            if state:
                state.set(f"x_uid:{handle}", uid)
        params = {"max_results": max(5, min(cfg.get("max_per_check", 10), 100)),
                  "exclude": "retweets,replies",
                  "tweet.fields": "created_at,entities",
                  "expansions": "attachments.media_keys", "media.fields": "url,preview_image_url"}
        since = state.get(f"x_since:{handle}") if state else None
        if since:
            params["since_id"] = since
        data = get_json(f"{API}/users/{uid}/tweets?{urlencode(params)}", headers=auth)
        media = {m["media_key"]: m.get("url") or m.get("preview_image_url")
                 for m in data.get("includes", {}).get("media", [])}
        posts = data.get("data", [])
        if posts and state:
            state.set(f"x_since:{handle}", max(posts, key=lambda t: int(t["id"]))["id"])
        for t in posts:
            text = t.get("text", "")
            links = [u.get("expanded_url") for u in t.get("entities", {}).get("urls", [])
                     if u.get("expanded_url") and "x.com/" not in u["expanded_url"]
                     and "twitter.com/" not in u["expanded_url"]]
            keys = t.get("attachments", {}).get("media_keys", [])
            clean = _clean(text)
            deals.append(Deal(
                title=clean.split("\n")[0][:200] or clean[:200],
                url=links[0] if links else f"https://x.com/{handle}/status/{t['id']}",
                source="x", source_label=f"X @{handle}", source_id=t["id"],
                store=parse.find_store(clean, " ".join(links)), price=parse.price_from_title(clean),
                image=next((media[k] for k in keys if media.get(k)), None),
                posted_at=datetime.fromisoformat(t["created_at"].replace("Z", "+00:00")) if t.get("created_at") else None,
                description=clean + "\n" + " ".join(links),
                trusted=bool(cfg.get("trust_all", True)),
            ))
    return deals
