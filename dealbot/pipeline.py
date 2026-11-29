"""Fill in missing fields on a raw Deal, then decide if it passes the deal rule."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from . import classify, parse
from .models import Deal


def enrich(deal: Deal, cfg: dict) -> Deal:
    text = deal.text
    if deal.price is None:
        deal.price = parse.price_from_title(deal.title)
    if deal.normal_price is None:
        deal.normal_price = parse.normal_price(text, deal.price)
    computed = deal.pct_off if deal.pct_off is not None else parse.pct_off(deal.price, deal.normal_price)
    stated, sale_event = parse.stated_pct(text)
    deal.pct_off = computed if computed is not None else stated
    if stated is not None and deal.normal_price is None and deal.price is not None and stated < 100:
        deal.normal_price = round(deal.price / (1 - stated / 100), 2)
    deal.sale_event = (deal.sale_event or (sale_event and computed is None)
                       or parse.looks_like_sale_event(deal.title))
    if deal.store is None:
        deal.store = parse.find_store(deal.title, deal.description)
    deal.sku = deal.sku or parse.find_sku(text)
    if not deal.fixed_fulfillment:
        deal.fulfillment = classify.fulfillment(deal)
    deal.tags = classify.tag(deal, cfg["deal_rule"].get("price_error_pct", 85))
    return deal


def reject_reason(deal: Deal, cfg: dict, now: datetime | None = None) -> str | None:
    """None if the deal passes, else a short reason (shown in --dry-run)."""
    rule = cfg["deal_rule"]
    now = now or datetime.now(timezone.utc)
    if deal.posted_at and now - deal.posted_at > timedelta(hours=rule.get("max_age_hours", 12)):
        return "too old"
    text = deal.text.lower()
    flt = cfg.get("filters", {})
    for word in flt.get("exclude_keywords", []):
        if re.search(r"(?<!\w)" + re.escape(word.lower()) + r"(?!\w)", text):
            return f"excluded word '{word}'"
    inc = flt.get("include_keywords", [])
    if inc and not any(w.lower() in text for w in inc):
        return "no include word"
    if deal.trusted:
        return None          # an account you trust: send whatever it posts
    allow = cfg.get("stores", {}).get("allow", [])
    if allow and deal.store not in allow:
        return f"store not allowed ({deal.store or 'unknown'})"
    if deal.sale_event and not rule.get("include_sale_events", False):
        return "store-wide sale, not one item"
    if deal.price is not None and deal.price < rule.get("min_price", 0):
        return f"under ${rule.get('min_price')} (not worth reselling)"
    if deal.pct_off is None:
        return "no normal price found"
    if deal.pct_off < rule.get("min_pct_off", 50):
        return f"only {deal.pct_off:.0f}% off"
    return None
