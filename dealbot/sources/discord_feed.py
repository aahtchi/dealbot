"""Deals from channels in YOUR OWN Discord server (e.g. a paid group's announcement
channel you clicked "Follow" on). Read by your own bot via Discord's official API.
Needs DISCORD_BOT_TOKEN. Never connect a personal Discord login: that breaks Discord's rules."""
from __future__ import annotations

import os
import re
from datetime import datetime
from urllib.parse import urlencode

from .. import parse
from ..http import get_json
from ..models import Deal

API = "https://discord.com/api/v10"


def _message_text(m: dict) -> tuple[str, str, str | None, str | None]:
    """(title, full text, first link, image) from a message and its embeds."""
    parts = [m.get("content") or ""]
    title, link, image = "", None, None
    for e in m.get("embeds", []):
        title = title or e.get("title") or ""
        link = link or e.get("url")
        if e.get("description"):
            parts.append(e["description"])
        for f in e.get("fields", []):
            parts.append(f"{f.get('name', '')}: {f.get('value', '')}")
        image = image or (e.get("image") or {}).get("url") or (e.get("thumbnail") or {}).get("url")
    for a in m.get("attachments", []):
        if (a.get("content_type") or "").startswith("image/"):
            image = image or a.get("url")
    text = parse.clean_html("\n".join(p for p in parts if p))
    if not link:
        found = re.search(r"https?://\S+", text)
        link = found.group(0).rstrip(")>") if found else None
    title = parse.clean_html(title) or text.split("\n")[0][:200]
    return title, text, link, image


def _all_my_channels(headers: dict, skip: list[str]) -> list[dict]:
    """Every text/announcement channel in the server(s) your bot was added to.
    Add a new followed channel in Discord and it is picked up automatically."""
    out = []
    for g in get_json(f"{API}/users/@me/guilds", headers=headers):
        for c in get_json(f"{API}/guilds/{g['id']}/channels", headers=headers):
            if c.get("type") in (0, 5) and c.get("name") not in skip:   # 0 = text, 5 = announcement
                out.append({"id": c["id"], "name": f"Discord #{c['name']}"})
    return out


def fetch(cfg: dict, state=None) -> list[Deal]:
    token = os.environ.get(cfg.get("key_env", "DISCORD_BOT_TOKEN"))
    if not token:
        print("   discord: waiting for DISCORD_BOT_TOKEN (skipped)")
        return []
    headers = {"Authorization": f"Bot {token}",
               "User-Agent": "DiscordBot (https://github.com/aahtchi/dealbot, 1.0)"}
    deals = []
    channels = cfg.get("channels") or _all_my_channels(headers, cfg.get("skip_channels", []))
    for ch in channels:
        cid, label = str(ch["id"]), ch.get("name", "Discord")
        after = state.get(f"discord_after:{cid}") if state else None
        params = {"limit": 50 if after else cfg.get("first_run_limit", 10)}
        if after:
            params["after"] = after
        msgs = get_json(f"{API}/channels/{cid}/messages?{urlencode(params)}", headers=headers)
        if msgs and state:
            state.set(f"discord_after:{cid}", max(msgs, key=lambda m: int(m["id"]))["id"])
        for m in msgs:
            title, text, link, image = _message_text(m)
            if not title:
                continue
            deals.append(Deal(
                title=title, url=link or f"https://discord.com/channels/@me/{cid}/{m['id']}",
                source="discord", source_label=label, source_id=m["id"],
                store=parse.find_store(title, text), price=parse.price_from_title(title) or parse.price_from_title(text),
                image=image, description=text,
                posted_at=datetime.fromisoformat(m["timestamp"]) if m.get("timestamp") else None,
                trusted=bool(ch.get("trust_all", True)),
            ))
    return deals
