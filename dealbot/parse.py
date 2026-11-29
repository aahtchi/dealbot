"""Pull prices, normal prices, % off and store out of deal-post text."""
from __future__ import annotations

import html
import re

_MONEY = r"\$\s?(\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)"


def money(s: str) -> float:
    return float(s.replace(",", "").replace("$", "").strip())


def clean_html(s: str) -> str:
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = html.unescape(s)
    s = s.translate(_QUOTES)          # curly quotes -> straight, so "Macy’s" matches "Macy's"
    return re.sub(r"\s+", " ", s).strip()


_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                         "–": "-", "—": "-", " ": " "})


def price_from_title(title: str) -> float | None:
    """Last $ amount in the title that isn't a discount ("$20 off") or a threshold ("w/ $35")."""
    best = None
    for m in re.finditer(_MONEY, title):
        before = title[max(0, m.start() - 6):m.start()].lower()
        after = title[m.end():m.end() + 9].lower()
        if re.match(r"\s*(off|savings|back|credit|gift)", after):
            continue
        if re.search(r"(w/|with|over|orders?|spend)\s*$", before):
            continue
        best = money(m.group(1))
    if best is None and re.search(r"\bfree\b(?!\s+(s&h|shipping|ship))", title, re.I):
        return None  # freebies: no price to compare
    return best


# Normal-price phrases, strongest evidence first.
_NORMAL_PATTERNS = [
    rf"(?:regular(?:ly)?(?: price)?|reg\.?|list(?: price)?|was|originally|orig\.?|msrp|retail(?:s)? for)\s*(?:of|at|is|:)?\s*{_MONEY}",
    rf"{_MONEY}\s*(?:list|regular|reg\.?|msrp)\b",
    rf"(?:\d+-day|typical|average|avg\.?)\s*(?:price|average)?\s*(?:of|is|:)?\s*{_MONEY}",
]
_SAVINGS_PATTERNS = [
    rf"{_MONEY}\s*(?:savings|off (?:the )?(?:regular|list|retail))",
    rf"(?:save|saving|savings of)\s*{_MONEY}",
]


def normal_price(text: str, price: float | None) -> float | None:
    for pat in _NORMAL_PATTERNS:
        for m in re.finditer(pat, text, re.I):
            val = money(m.group(1))
            if price is None or val > price:
                return val
    if price is not None:
        for pat in _SAVINGS_PATTERNS:
            m = re.search(pat, text, re.I)
            if m:
                return round(price + money(m.group(1)), 2)
    return None


def stated_pct(text: str) -> tuple[float | None, bool]:
    """Explicit "NN% off". Returns (pct, is_sale_event) where "up to NN%" = sale event."""
    item_pct, saw_up_to = None, False
    for m in re.finditer(r"(up to\s*|as much as\s*)?(\d{1,3})\s?%\s*(?:off|below|less|discount|savings)", text, re.I):
        pct = float(m.group(2))
        if pct > 100:
            continue
        # "Extra 20% off" stacks on another discount, so it isn't the total % below normal.
        if re.search(r"(extra|additional|another|plus|\+)\s*$", text[max(0, m.start() - 12):m.start()], re.I):
            continue
        if m.group(1):
            saw_up_to = True
        elif item_pct is None:
            item_pct = pct
    return item_pct, (saw_up_to and item_pct is None)


def pct_off(price: float | None, normal: float | None) -> float | None:
    if price is None or not normal or normal <= 0 or price >= normal:
        return None
    return round((1 - price / normal) * 100, 1)


# Store names as they appear in posts, mapped to one canonical name.
STORE_ALIASES = {
    "amazon": "Amazon", "woot": "Woot", "walmart": "Walmart", "target": "Target",
    "best buy": "Best Buy", "bestbuy": "Best Buy", "home depot": "Home Depot",
    "homedepot": "Home Depot", "lowe's": "Lowe's", "lowes": "Lowe's", "costco": "Costco",
    "sam's club": "Sam's Club", "samsclub": "Sam's Club", "kohl's": "Kohl's", "kohls": "Kohl's",
    "macy's": "Macy's", "macys": "Macy's", "dick's sporting goods": "Dick's Sporting Goods",
    "dickssportinggoods": "Dick's Sporting Goods", "academy": "Academy Sports",
    "staples": "Staples", "office depot": "Office Depot", "officedepot": "Office Depot",
    "ulta": "Ulta", "sephora": "Sephora", "nike": "Nike", "adidas": "Adidas", "lego": "Lego",
    "gamestop": "GameStop", "wayfair": "Wayfair", "dell": "Dell", "lenovo": "Lenovo",
    "newegg": "Newegg", "b&h": "B&H", "bhphotovideo": "B&H", "ebay": "eBay",
}
_STORE_RE = re.compile(
    r"(?<![\w'])(" + "|".join(sorted((re.escape(k) for k in STORE_ALIASES), key=len, reverse=True)) + r")(?![\w'])",
    re.I,
)


def find_store(*texts: str) -> str | None:
    """First known store mentioned, checking texts in order (e.g. lead sentence, then rest)."""
    for t in texts:
        if not t:
            continue
        m = _STORE_RE.search(t)
        if m:
            return STORE_ALIASES[m.group(1).lower()]
    return None


def canonical_store(name: str | None) -> str | None:
    if not name:
        return None
    return STORE_ALIASES.get(name.strip().lower(), name.strip())


_SKU_RE = re.compile(r"\b(?:sku|upc|item|model|dpci|tcin)\s*(?:#|no\.?|number)?\s*:?\s*([A-Z0-9-]{5,20})\b", re.I)
# Product ids inside store links (these are what store stock checkers search by).
_URL_SKU_RES = [
    re.compile(r"bestbuy\.com/\S*?/sku/(\d{6,8})"),
    re.compile(r"bestbuy\.com/site/\S*?/(\d{7})\.p"),
    re.compile(r"walmart\.com/ip/\S*?/(\d{6,12})"),
    re.compile(r"target\.com/p/\S*?/A-(\d{6,10})"),
    re.compile(r"homedepot\.com/p/\S*?/(\d{9})"),
    re.compile(r"lowes\.com/pd/\S*?/(\d{6,10})"),
    re.compile(r"amazon\.com/(?:\S*?/)?dp/([A-Z0-9]{10})"),
]


def find_sku(text: str) -> str | None:
    for rx in _URL_SKU_RES:
        m = rx.search(text)
        if m:
            return m.group(1)
    m = _SKU_RE.search(text)
    return m.group(1) if m and any(ch.isdigit() for ch in m.group(1)) else None


_SALE_TITLE_RE = re.compile(r"\bfrom\s+\$|\bdeals\b|\bsale\s*[:\-–]|\bsitewide\b|\bstorewide\b", re.I)


def looks_like_sale_event(title: str) -> bool:
    """A page of many items ("Deals at Amazon from $20"), not one item."""
    return bool(_SALE_TITLE_RE.search(title))
