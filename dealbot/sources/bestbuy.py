"""Best Buy official Products + Stores API. Needs a free key in BESTBUY_API_KEY.
Finds recent price drops at a big % off, then checks which stores near your zip have it."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from ..http import get_json
from ..models import BOTH, IN_STORE, ONLINE, Deal

BASE = "https://api.bestbuy.com/v1"
CENTRAL = timezone(timedelta(hours=-6))   # Best Buy timestamps are Minneapolis time
FIELDS = ("sku,name,salePrice,regularPrice,percentSavings,url,image,priceUpdateDate,"
          "inStoreAvailability,onlineAvailability,upc,clearance,condition")


def _float(v) -> float | None:
    try:
        return float(v)          # Best Buy sends percentSavings as text, e.g. "71.43"
    except (TypeError, ValueError):
        return None


def _q(expr: str) -> str:
    return quote(expr, safe="()&=<>,.:-")


def _nearby_stores(sku: int, zip_code: str, miles: int, key: str) -> list[str]:
    url = (f"{BASE}/stores(area({zip_code},{miles}))+products(sku={sku})"
           f"?apiKey={key}&format=json&show=name,city,distance&pageSize=5")
    data = get_json(url)
    return [f"{s.get('name')} ({s.get('distance', '?')} mi)" for s in data.get("stores", [])]


def fetch(cfg: dict, state=None) -> list[Deal]:
    key = os.environ.get(cfg.get("key_env", "BESTBUY_API_KEY"))
    if not key:
        print("   bestbuy: waiting for BESTBUY_API_KEY (skipped)")
        return []
    since = (datetime.now(CENTRAL) - timedelta(hours=cfg.get("lookback_hours", 24))).strftime("%Y-%m-%dT%H:%M:%S")
    query = f"products(onSale=true&percentSavings>={cfg.get('min_pct', 50)}&priceUpdateDate>{since})"
    url = (f"{BASE}/{_q(query)}?apiKey={key}&format=json&pageSize={cfg.get('page_size', 100)}"
           f"&sort=priceUpdateDate.dsc&show={FIELDS}")
    data = get_json(url)
    zip_code = cfg.get("_area", {}).get("zip")
    lookups = cfg.get("stock_lookups_per_run", 5)
    deals = []
    for p in data.get("products", []):
        sells_in_store, online = bool(p.get("inStoreAvailability")), bool(p.get("onlineAvailability"))
        desc = [f"Condition: {p.get('condition') or 'new'}."]
        if p.get("clearance"):
            desc.append("Clearance.")
        # Only call it an in-store deal when a store near you actually shows stock.
        near_you = False
        if sells_in_store and zip_code and lookups > 0:
            lookups -= 1
            try:
                stores = _nearby_stores(p["sku"], zip_code, cfg.get("radius_miles", 15), key)
                if stores:
                    near_you = True
                    desc.append("In stock near you: " + "; ".join(stores))
            except Exception as e:
                desc.append(f"(store check failed: {type(e).__name__})")
        if not online and not near_you:
            continue            # can't be bought online and not near you: not useful
        where = BOTH if near_you and online else IN_STORE if near_you else ONLINE
        updated = p.get("priceUpdateDate")
        deals.append(Deal(
            title=p.get("name", ""), url=p.get("url", ""), source="bestbuy", source_label="Best Buy API",
            source_id=f"{p.get('sku')}", store="Best Buy", price=p.get("salePrice"),
            normal_price=p.get("regularPrice"), pct_off=_float(p.get("percentSavings")), image=p.get("image"),
            posted_at=datetime.fromisoformat(updated).replace(tzinfo=CENTRAL) if updated else None,
            description=" ".join(desc), sku=str(p.get("sku")), fulfillment=where, fixed_fulfillment=True,
        ))
    return deals
