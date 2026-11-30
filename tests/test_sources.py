"""Source checks with sample API replies (no keys or network needed)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import tomllib

from dealbot import parse, pipeline
from dealbot.__main__ import route_matches
from dealbot.models import BOTH, ONLINE, Deal
from dealbot.sources import bestbuy, woot, x_accounts
from dealbot.state import State

from datetime import datetime, timedelta, timezone

# Always "an hour ago", so tests never go stale as real days pass.
RECENT = (datetime.now(timezone.utc) - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S.000Z")

CFG = tomllib.loads((Path(__file__).resolve().parent.parent / "config.toml").read_text(encoding="utf-8"))


def test_woot(monkeypatch):
    monkeypatch.setenv("WOOT_API_KEY", "k")
    monkeypatch.setattr(woot.time, "sleep", lambda s: None)
    page = {"TotalPages": 1, "Items": [
        {"OfferId": "a1", "Title": "Dyson V8 Vacuum", "Url": "https://www.woot.com/offers/dyson",
         "SalePrice": {"Minimum": 129.99, "Maximum": 129.99}, "ListPrice": {"Minimum": 349.99, "Maximum": 349.99},
         "Photo": "https://img/x.jpg", "StartDate": "2026-11-28T15:00:00Z", "IsSoldOut": False, "Condition": "New"},
        {"OfferId": "a2", "Title": "Sold out thing", "IsSoldOut": True},
    ]}
    monkeypatch.setattr(woot, "get_json", lambda url, headers=None: page)
    deals = woot.fetch({"feeds": ["Clearance"], "max_pages": 1})
    assert len(deals) == 1
    d = pipeline.enrich(deals[0], CFG)
    assert d.store == "Woot" and round(d.pct_off) == 63 and d.fulfillment == ONLINE


def test_woot_without_key_is_skipped(monkeypatch):
    monkeypatch.delenv("WOOT_API_KEY", raising=False)
    assert woot.fetch({}) == []


def test_bestbuy_marks_in_store_only_when_near_you(monkeypatch):
    monkeypatch.setenv("BESTBUY_API_KEY", "k")
    products = {"products": [
        {"sku": 111, "name": "Sony Headphones", "salePrice": 99.99, "regularPrice": 349.99, "percentSavings": "71.43",
         "url": "https://bestbuy.com/111", "priceUpdateDate": "2026-11-28T10:00:00",
         "inStoreAvailability": True, "onlineAvailability": True},
        {"sku": 222, "name": "LG Monitor", "salePrice": 100, "regularPrice": 250, "percentSavings": "60",
         "url": "https://bestbuy.com/222", "priceUpdateDate": "2026-11-28T10:00:00",
         "inStoreAvailability": True, "onlineAvailability": True},
    ]}

    def fake(url, headers=None):
        if "/stores(" in url:
            return {"stores": [{"name": "Pentagon City", "distance": 2.1}]} if "sku=111" in url else {"stores": []}
        return products

    monkeypatch.setattr(bestbuy, "get_json", fake)
    deals = bestbuy.fetch({"_area": {"zip": "22201"}})
    by_sku = {d.sku: pipeline.enrich(d, CFG) for d in deals}
    assert by_sku["111"].fulfillment == BOTH and "Pentagon City" in by_sku["111"].description
    assert by_sku["222"].fulfillment == ONLINE
    assert round(by_sku["111"].pct_off) == 71


def test_x_reads_only_new_posts_and_trusts_them(monkeypatch, tmp_path):
    monkeypatch.setenv("X_BEARER_TOKEN", "t")
    calls = []

    def fake(url, headers=None):
        calls.append(url)
        if "/users/by/username/" in url:
            return {"data": {"id": "42"}}
        return {"data": [{"id": "900", "text": "PRICE ERROR: Ninja Air Fryer $14.99 at Walmart https://t.co/abc",
                          "created_at": RECENT,
                          "entities": {"urls": [{"expanded_url": "https://www.walmart.com/ip/ninja/123456789"}]}}]}

    monkeypatch.setattr(x_accounts, "get_json", fake)
    st = State(tmp_path / "s.json")
    deals = x_accounts.fetch({"accounts": ["PriceErrors"], "trust_all": True}, st)
    d = pipeline.enrich(deals[0], CFG)
    assert d.url.startswith("https://www.walmart.com") and d.store == "Walmart" and d.price == 14.99
    assert "price_error" in d.tags and d.trusted
    assert pipeline.reject_reason(d, CFG) is None            # no normal price, still sent
    assert route_matches(d, CFG["route"][1])
    assert st.get("x_since:PriceErrors") == "900"
    x_accounts.fetch({"accounts": ["PriceErrors"]}, st)       # 2nd check: since_id, no user lookup
    assert "since_id=900" in calls[-1] and sum("/by/username/" in c for c in calls) == 1


def test_state_due(tmp_path):
    st = State(tmp_path / "s.json")
    assert st.due("woot", 15)
    st.ran("woot")
    assert not st.due("woot", 15)
    st.save()
    assert not State(tmp_path / "s.json").due("woot", 15)


def test_titles_and_quotes():
    assert parse.find_store(parse.clean_html("Up to 65% Off Kohl&#8217;s Boots")) == "Kohl's"
    d = Deal("*HOT* Mini Keychain Digital Camera Only $9.99 at Target", "u", "t")
    assert d.short_name() == "Mini Keychain Digital Camera"
    assert Deal("Fahlo Sale | Tracking Bracelets ONLY $10 Shipped", "u", "t").short_name() == "Tracking Bracelets"


def test_min_price():
    d = pipeline.enrich(Deal("Hand Soap Just $2.97 (Reg. $9)", "u", "t", store="Amazon"), CFG)
    assert "not worth reselling" in pipeline.reject_reason(d, CFG)
