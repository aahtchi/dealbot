"""The one shape every source turns its items into."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlsplit, urlunsplit

IN_STORE, ONLINE, BOTH = "in_store", "online", "both"
_FILLER = {"the", "a", "an", "and", "for", "with", "w", "of", "new", "men", "mens", "women", "womens",
           "s", "in", "pack", "pk", "pc", "piece", "set", "ymmv", "clearance"}
FULFILLMENT_LABEL = {IN_STORE: "In-store", ONLINE: "Online", BOTH: "In-store + Online"}


@dataclass
class Deal:
    title: str
    url: str
    source: str                      # e.g. "dealnews", "slickdeals"
    source_id: str | None = None     # the feed's own id for the post, if any
    store: str | None = None
    price: float | None = None
    normal_price: float | None = None
    pct_off: float | None = None
    fulfillment: str = ONLINE
    image: str | None = None
    posted_at: datetime | None = None
    description: str = ""
    category: str | None = None
    sku: str | None = None
    score: int | None = None         # community votes, if the source has them
    tags: list[str] = field(default_factory=list)   # price_error, clearance, ymmv...
    sale_event: bool = False         # "up to X% off" store-wide sale, not one item
    source_label: str | None = None  # how the source is shown ("Hip2Save", "X @PriceErrors")
    trusted: bool = False            # from an account you trust: skips the % off / store rules
    fixed_fulfillment: bool = False  # source already knows in-store vs online (e.g. Best Buy API)
    verdict: object = None           # AI FLIP/MAYBE/SKIP call (ai_score.Verdict), if scored

    @property
    def label(self) -> str:
        return self.source_label or self.source.title()

    @property
    def key(self) -> str:
        """Stable identity for dedup: source + its id, else the cleaned URL."""
        if self.source_id:
            return f"{self.source}:{self.source_id}"
        parts = urlsplit(self.url)
        return f"{self.source}:{urlunsplit((parts.scheme, parts.netloc, parts.path, '', ''))}"

    @property
    def fingerprint(self) -> str:
        """Same item posted on two sites -> same fingerprint (store + price + first name words)."""
        words = re.findall(r"[a-z0-9]+", self.short_name(12).lower())
        words = [w for w in words if w not in _FILLER][:5]
        price = "" if self.price is None else f"{round(self.price)}"
        return f"fp:{(self.store or '').lower()}|{price}|{' '.join(words)}"

    @property
    def text(self) -> str:
        return f"{self.title}\n{self.description}"

    def short_name(self, words: int = 8) -> str:
        title = re.sub(r"\*[^*]{1,15}\*", " ", self.title)          # "*HOT*", "*RARE*"
        if " | " in title:                                           # "Brand Sale | Item ONLY $10"
            parts = title.split(" | ")
            title = next((p for p in parts if "$" in p), parts[0])
        head, sep, tail = title.partition(":")
        if sep and len(head) <= 45 and tail.strip():   # drop "Costco In-Warehouse Offer:" style labels
            title = tail
        title = re.sub(r"^\s*(?:\[[^\]]*\]\s*)+", "", title)  # drop "[YMMV][Sam's Club]"
        name = re.sub(r"\s*[\$(].*$", "", title)
        name = re.sub(r"(?:\s+(?:only|just|now|for|from|starting at|as low as|under))+\s*$", "", name, flags=re.I)
        name = name.strip() or title.strip()
        return " ".join(name.split()[:words])
