"""AI "is this worth flipping?" verdict for each deal, from Claude (Anthropic API).
Needs ANTHROPIC_API_KEY. Without it, deals are sent unscored, exactly as before."""
from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .models import FULFILLMENT_LABEL, Deal

SYSTEM = """You are a sharp retail-arbitrage advisor for a reseller in Arlington, VA who \
buys discounted items and resells them on eBay, Facebook Marketplace and Mercari. \
They have years of flipping experience and want quick, honest calls, not hype.

For each deal, estimate whether buying it to resell is worth it:
- Resale value: what this exact item (new, sealed) realistically sells for on the secondary \
market today. Be conservative. Brand, model and demand matter most.
- Fees: eBay about 13.6% + $0.40, Mercari about 10%, Facebook Marketplace local about 0%.
- Shipping: estimate a realistic cost for the item's size and weight if shipped. \
Bulky or heavy items (furniture, mattresses, large appliances, big TVs) are local \
Facebook Marketplace flips with no shipping cost but slower sales.
- Profit = expected sale price - buy price - fees - shipping. Include sales tax of about 6% \
on the buy price (Virginia).
- Red flags: no-name brands with inflated "list prices", items with little resale demand, \
clothing in random sizes, food, consumables near expiry, items retailers commonly cancel \
(obvious price errors are worth buying anyway since cancellation costs nothing, but say so), \
purchase limits that cap profit, and deals that need a membership.

Verdicts:
- FLIP: clear demand, profit at least about $20 per unit (or strong % return), sells in days to weeks.
- MAYBE: some profit or demand but real risk or thin margin; worth a look if nearby.
- SKIP: little or no profit, weak demand, or likely a fake discount.

If you are unsure of an item's resale value, say so in the reason and lean toward MAYBE \
rather than guessing high. Keep the reason to one short sentence a busy person can read \
on a phone lock screen."""

SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["FLIP", "MAYBE", "SKIP"]},
        "resale_low": {"type": "number", "description": "Low end of realistic resale price, USD"},
        "resale_high": {"type": "number", "description": "High end of realistic resale price, USD"},
        "est_profit": {"type": "number", "description": "Estimated profit per unit after fees, shipping, tax, USD"},
        "best_platform": {"type": "string",
                          "enum": ["eBay", "Facebook Marketplace", "Mercari", "Amazon", "None"]},
        "sell_speed": {"type": "string", "enum": ["days", "weeks", "slow"]},
        "reason": {"type": "string", "description": "One short sentence"},
    },
    "required": ["verdict", "resale_low", "resale_high", "est_profit", "best_platform",
                 "sell_speed", "reason"],
    "additionalProperties": False,
}


@dataclass
class Verdict:
    verdict: str
    resale_low: float
    resale_high: float
    est_profit: float
    best_platform: str
    sell_speed: str
    reason: str

    @property
    def emoji(self) -> str:
        return {"FLIP": "🟢", "MAYBE": "🟡", "SKIP": "🔴"}.get(self.verdict, "⚪")

    def line(self) -> str:
        if self.verdict == "SKIP":
            return f"{self.emoji} SKIP: {self.reason}"
        return (f"{self.emoji} {self.verdict}: resale ${self.resale_low:,.0f}-{self.resale_high:,.0f} on "
                f"{self.best_platform}, ~${self.est_profit:,.0f} profit, sells in {self.sell_speed}. {self.reason}")


def describe(deal: Deal) -> str:
    def money(v):
        return "unknown" if v is None else f"${v:,.2f}"
    return "\n".join([
        f"Item: {deal.title}",
        f"Store: {deal.store or 'unknown'} ({FULFILLMENT_LABEL.get(deal.fulfillment, deal.fulfillment)})",
        f"Price now: {money(deal.price)}",
        f"Stated normal price: {money(deal.normal_price)}"
        + (f" ({deal.pct_off:.0f}% off)" if deal.pct_off is not None else ""),
        f"Tags: {', '.join(deal.tags) or 'none'}",
        f"Source: {deal.label}",
        f"Post details: {deal.description[:1500]}",
        f"Link: {deal.url}",
    ])


class Scorer:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.enabled = bool(cfg.get("enabled")) and bool(os.environ.get("ANTHROPIC_API_KEY"))
        self.client = None
        if self.enabled:
            import anthropic   # only needed when scoring is on
            self.client = anthropic.Anthropic(max_retries=2, timeout=90.0)

    def score_one(self, deal: Deal, examples: str = "") -> Verdict | None:
        resp = self.client.beta.messages.create(
            model=self.cfg.get("model", "claude-opus-5-5"),
            max_tokens=4000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",            # if one model declines, another finishes the answer
            output_config={"effort": self.cfg.get("effort", "low"),
                           "format": {"type": "json_schema", "schema": SCHEMA}},
            system=[{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": (examples + "\n\n" if examples else "") + describe(deal)}],
        )
        if resp.stop_reason == "refusal":
            return None
        text = next((b.text for b in resp.content if b.type == "text"), None)
        return Verdict(**json.loads(text)) if text else None

    def score_all(self, deals: list[Deal], seen=None, examples: str = "") -> tuple[int, set[str]]:
        """Puts a verdict on each deal (in place), in parallel for fast turnaround.
        Reuses saved verdicts so the same item at the same price is never paid for twice.
        Returns (how many were newly scored, keys of deals left for next run by the cap)."""
        if not self.enabled or not deals:
            return 0, set()
        todo = []
        for d in deals:
            cached = seen.get_verdict(d.fingerprint, d.price) if seen else None
            if cached:
                d.verdict = Verdict(**json.loads(cached))
            else:
                todo.append(d)
        cap = self.cfg.get("max_per_run", 25)
        pending = {d.key for d in todo[cap:]}
        todo = todo[:cap]

        def safe(d):
            try:
                return d, self.score_one(d, examples)
            except Exception as e:      # AI trouble must never block an alert
                print(f"[ai] scoring failed for {d.title[:50]}: {type(e).__name__}: {str(e)[:120]}")
                return d, None

        with ThreadPoolExecutor(max_workers=self.cfg.get("parallel", 6)) as pool:
            for d, v in pool.map(safe, todo):
                d.verdict = v
                if v and seen:
                    seen.put_verdict(d.fingerprint, d.price, json.dumps(v.__dict__))
        return len(todo), pending
