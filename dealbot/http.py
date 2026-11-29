"""Tiny HTTP helpers (standard library only, so there is nothing extra to install)."""
from __future__ import annotations

import json
import urllib.request
import xml.etree.ElementTree as ET

USER_AGENT = "Mozilla/5.0 (compatible; personal-deal-alerts/1.0)"


def get(url: str, timeout: int = 20, headers: dict | None = None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def post_json(url: str, payload: dict, timeout: int = 20, headers: dict | None = None) -> int:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, method="POST",
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT, **(headers or {})},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status


def rss_items(xml_bytes: bytes) -> list[dict]:
    """RSS <item>s as dicts: {tag_without_namespace: [(text, attrs), ...]}."""
    root = ET.fromstring(xml_bytes)
    items = []
    for it in root.iter("item"):
        d: dict[str, list] = {}
        for child in it:
            d.setdefault(child.tag.split("}")[-1], []).append((child.text or "", child.attrib))
        items.append(d)
    return items


def get_json(url: str, timeout: int = 20, headers: dict | None = None):
    return json.loads(get(url, timeout=timeout, headers={"Accept": "application/json", **(headers or {})}))


def each_feed(urls: list[str]):
    """Yield (url, items) per feed; a broken feed is reported and skipped, not fatal."""
    for url in urls:
        try:
            yield url, rss_items(get(url))
        except Exception as e:
            print(f"   feed failed ({type(e).__name__}: {str(e)[:80]}): {url}")


def first(item: dict, tag: str, default: str = "") -> str:
    vals = item.get(tag)
    return vals[0][0].strip() if vals else default
