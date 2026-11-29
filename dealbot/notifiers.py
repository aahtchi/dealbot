"""Alert channels. Add a new one by writing a send_x(deal, route, target, cfg) function
and registering it in NOTIFIERS; routes in config.toml pick it by name."""
from __future__ import annotations

from datetime import datetime
from urllib.parse import quote_plus

from . import feedback
from .http import post_json
from .models import FULFILLMENT_LABEL, IN_STORE, BOTH, Deal

NTFY_PRIORITY = {"min": 1, "low": 2, "default": 3, "high": 4, "urgent": 5}


def _money(v: float | None) -> str:
    return "?" if v is None else (f"${v:,.0f}" if v == int(v) else f"${v:,.2f}")


def stock_link(deal: Deal, cfg: dict) -> str | None:
    tpl = cfg.get("stock_links", {}).get(deal.store or "")
    if not tpl:
        return None
    return tpl.replace("{q}", quote_plus(deal.sku or deal.short_name()))


def headline(deal: Deal) -> str:
    bits = [f"{deal.pct_off:.0f}% off" if deal.pct_off is not None else "Deal", deal.store or "Unknown store"]
    if "price_error" in deal.tags:
        bits.insert(0, "PRICE ERROR?")
    elif "clearance" in deal.tags:
        bits.insert(0, "CLEARANCE")
    if deal.verdict:
        bits.insert(0, f"{deal.verdict.emoji} {deal.verdict.verdict}")
    return " · ".join(bits)


def body_lines(deal: Deal, cfg: dict) -> list[str]:
    lines = [deal.verdict.line()] if deal.verdict else []
    lines += [deal.title,
             f"{_money(deal.price)}  (normally {_money(deal.normal_price)})",
             f"{FULFILLMENT_LABEL.get(deal.fulfillment, deal.fulfillment)} · via {deal.label}"]
    if deal.fulfillment in (IN_STORE, BOTH):
        if deal.sku:
            lines.append(f"SKU/UPC: {deal.sku}")
        area = cfg.get("area", {}).get("city")
        link = stock_link(deal, cfg)
        if link:
            lines.append(f"Check stock{' near ' + area if area else ''}: {link}")
    if "ymmv" in deal.tags:
        lines.append("YMMV: price may vary by store")
    if deal.posted_at:
        lines.append(f"Posted {deal.posted_at.astimezone().strftime('%a %I:%M %p')}")
    return lines


def send_console(deal: Deal, route: dict, target: str | None, cfg: dict) -> bool:
    print(f"\n[{route['name']}] {headline(deal)}")
    for line in body_lines(deal, cfg):
        print("   " + line)
    print("   " + deal.url)
    return True


def send_ntfy(deal: Deal, route: dict, target: str | None, cfg: dict) -> bool:
    if not target:
        raise ValueError(f"no ntfy topic set in secret {route.get('target_env')}")
    server = cfg.get("ntfy", {}).get("server", "https://ntfy.sh").rstrip("/")
    tags = ["shopping_cart"]
    if deal.fulfillment in (IN_STORE, BOTH):
        tags = ["round_pushpin"]
    if "price_error" in deal.tags:
        tags.insert(0, "rotating_light")
    priority = NTFY_PRIORITY.get(route.get("priority", "default"), 3)
    if deal.verdict and deal.verdict.verdict == "FLIP":
        priority = min(5, priority + 1)          # FLIPs buzz louder
        tags.insert(0, "money_with_wings")
    payload = {
        "topic": target,
        "title": headline(deal),
        "message": "\n".join(body_lines(deal, cfg)),
        "click": deal.url,                       # tapping the alert opens the deal
        "tags": tags,
        "priority": priority,
        "actions": [],
    }
    link = stock_link(deal, cfg) if deal.fulfillment in (IN_STORE, BOTH) else None
    if link:
        payload["actions"].append({"action": "view", "label": "Check stock", "url": link})
    payload["actions"] += feedback.buttons(deal, cfg)     # ntfy shows up to 3 buttons
    payload["actions"] = (payload["actions"][:3]
                          or [{"action": "view", "label": "Open deal", "url": deal.url}])
    if deal.image:
        payload["attach"] = deal.image
    return 200 <= post_json(server, payload) < 300


def send_discord(deal: Deal, route: dict, target: str | None, cfg: dict) -> bool:
    if not target:
        raise ValueError(f"no Discord webhook set in secret {route.get('target_env')}")
    fields = [
        {"name": "Price", "value": _money(deal.price), "inline": True},
        {"name": "Normally", "value": _money(deal.normal_price), "inline": True},
        {"name": "% off", "value": f"{deal.pct_off:.0f}%" if deal.pct_off is not None else "?", "inline": True},
        {"name": "Store", "value": deal.store or "?", "inline": True},
        {"name": "Where", "value": FULFILLMENT_LABEL.get(deal.fulfillment, deal.fulfillment), "inline": True},
    ]
    if deal.verdict:
        fields.insert(0, {"name": "AI call", "value": deal.verdict.line()[:1000], "inline": False})
    if route.get("tier_label"):
        fields.append({"name": "Tier", "value": route["tier_label"], "inline": True})
    link = stock_link(deal, cfg) if deal.fulfillment in (IN_STORE, BOTH) else None
    if link:
        fields.append({"name": "Check stock", "value": link, "inline": False})
    embed = {
        "title": deal.title[:250],
        "url": deal.url,
        "description": headline(deal),
        "fields": fields,
        "timestamp": (deal.posted_at or datetime.now().astimezone()).isoformat(),
    }
    if deal.image:
        embed["thumbnail"] = {"url": deal.image}
    if route.get("disclosure"):
        embed["footer"] = {"text": route["disclosure"]}
    return 200 <= post_json(target, {"embeds": [embed]}) < 300


NOTIFIERS = {"console": send_console, "ntfy": send_ntfy, "discord": send_discord}
