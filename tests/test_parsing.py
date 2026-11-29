"""Parser + classifier checks, using real post wording seen in the feeds."""
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import tomllib

from dealbot import parse, pipeline
from dealbot.__main__ import route_matches
from dealbot.models import BOTH, IN_STORE, ONLINE, Deal
from dealbot.store import SeenStore

CFG = tomllib.loads((Path(__file__).resolve().parent.parent / "config.toml").read_text(encoding="utf-8"))


def make(title, desc="", **kw):
    kw.setdefault("posted_at", datetime.now(timezone.utc))
    return pipeline.enrich(Deal(title=title, url="https://x.test/1", source="t", description=desc, **kw), CFG)


def test_price_from_title_skips_discounts_and_thresholds():
    assert parse.price_from_title("Lee Sneakers for $18 + free shipping w/ $35") == 18
    assert parse.price_from_title("Turkey Dinner Kits Extra $20 Off (May Vary)") is None
    assert parse.price_from_title("Excavator for $13,498 + free shipping") == 13498


def test_normal_price_phrases():
    assert parse.normal_price("is $55 off the regular price of $135.", 80) == 135
    assert parse.normal_price("below its 90-day average of $97", 57) == 97
    assert parse.normal_price("for $79.99. That's a $130 savings.", 79.99) == 209.99
    assert parse.normal_price("That's an $8 low.", 17.5) is None   # "$8 low" is not a saving


def test_pct_and_sale_events():
    assert parse.stated_pct("About 50% off depending") == (50, False)
    assert parse.stated_pct("Up to 75% off + free shipping") == (None, True)
    assert parse.stated_pct("Extra 20% off Clearance") == (None, False)
    d = make("HyperX Black Friday Deals at Amazon for From $20 + free shipping", "save up to 55% off")
    assert d.sale_event and pipeline.reject_reason(d, CFG) == "store-wide sale, not one item"


def test_good_deal_passes_and_is_online():
    d = make("Ktaxon Tool Chest for $80 + free shipping",
             "Walmart offers it for $79.99. That's a $130 savings. Shipping is free.", store="Walmart", price=79.99)
    assert round(d.pct_off) == 62 and d.fulfillment == ONLINE
    assert pipeline.reject_reason(d, CFG) is None


def test_in_store_detection():
    assert make("Apple Airtag $12 walmart clearance in store YMMV").fulfillment == IN_STORE
    assert make("YMMV: Lexar USB 2-pack @ Costco In-Store").fulfillment == IN_STORE
    d = make("Drill $40", "Available in-store and online with free shipping")
    assert d.fulfillment == BOTH
    assert "clearance" in make("Walmart clearance slippers $3").tags


def test_skus_from_store_links():
    assert parse.find_sku("https://www.bestbuy.com/product/apple-magic-keyboard/JJGC/sku/6311616") == "6311616"
    assert parse.find_sku("https://www.amazon.com/dp/B0DH1MKVQV") == "B0DH1MKVQV"
    assert parse.find_sku("https://www.target.com/p/some-item/-/A-12345678") == "12345678"


def test_filters():
    old = make("Thing $10", "regular price of $100", store="Walmart",
               posted_at=datetime.now(timezone.utc) - timedelta(days=2))
    assert pipeline.reject_reason(old, CFG) == "too old"
    gc = make("$100 Mastercard Gift Card $80", "list price $100", store="Amazon")
    assert "excluded" in pipeline.reject_reason(gc, CFG)


def test_routes_split_by_fulfillment_and_tier():
    instore, online = CFG["route"][0], CFG["route"][1]
    d = make("Airtag $12 clearance in store", "reg. $29", store="Walmart")
    assert route_matches(d, instore) and not route_matches(d, online)
    tier = {"fulfillment": [IN_STORE, ONLINE, BOTH], "min_pct": 60, "max_pct": 70}
    assert route_matches(Deal("a", "u", "s", pct_off=65), tier)
    assert not route_matches(Deal("a", "u", "s", pct_off=70), tier)


def test_dedup_same_item_same_price(tmp_path):
    s = SeenStore(tmp_path / "seen.sqlite")
    s.mark_sent("r", "k", 12.0)
    assert s.was_sent("r", "k", 12.0)
    assert not s.was_sent("r", "k", 9.99)      # price dropped again -> alert again
    s.close()


def test_same_item_on_two_sites_shares_fingerprint():
    a = Deal("Ktaxon 4-Drawer 2-in-1 Rolling Tool Chest for $80 + free shipping", "u1", "dealnews",
             store="Walmart", price=79.99)
    b = Deal("Ktaxon 4-Drawer 2-in-1 Rolling Tool Chest (Various Colors) $80", "u2", "slickdeals",
             store="Walmart", price=80)
    c = Deal("Ktaxon 4-Drawer 2-in-1 Rolling Tool Chest $80", "u3", "slickdeals", store="Target", price=80)
    assert a.fingerprint == b.fingerprint
    assert a.fingerprint != c.fingerprint


def test_results_log_writes_header_once(tmp_path):
    from dealbot import results_log
    p = tmp_path / "log.csv"
    d = Deal("Thing", "https://x.test", "t", store="Walmart", price=10, normal_price=30, pct_off=66.7)
    results_log.append(p, "Phone - Online", d)
    results_log.append(p, "Phone - Online", d)
    lines = p.read_text(encoding="utf-8-sig").splitlines()
    assert lines[0].startswith("sent_at,stream") and len(lines) == 3
    assert "| Walmart | 67% |" in results_log.summary_markdown([("Phone - Online", d)])
