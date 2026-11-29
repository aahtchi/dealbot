"""A running spreadsheet (CSV) of every alert sent, with blank columns for you to fill in
when you actually buy/sell, so you can see which sources and stores make money."""
from __future__ import annotations

import csv
import os
from datetime import datetime
from pathlib import Path

from .models import FULFILLMENT_LABEL, Deal

COLUMNS = ["sent_at", "stream", "store", "where", "item", "price", "normal_price", "pct_off",
           "tags", "source", "sku", "link", "ai_verdict", "ai_resale", "ai_profit", "ai_reason",
           # yours to fill in:
           "bought_y_n", "qty", "total_cost", "sold_price", "fees_shipping", "profit", "notes"]


def append(path: str | Path, route: str, deal: Deal) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        with path.open(encoding="utf-8-sig") as f:
            header = f.readline().strip()
        if header != ",".join(COLUMNS):       # columns changed: keep the old file, start fresh
            path.replace(path.with_name(path.stem + f"_until_{datetime.now():%Y%m%d%H%M}.csv"))
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        if new:
            w.writerow(COLUMNS)
        w.writerow([
            datetime.now().astimezone().strftime("%Y-%m-%d %H:%M"), route, deal.store or "",
            FULFILLMENT_LABEL.get(deal.fulfillment, deal.fulfillment), deal.title,
            "" if deal.price is None else deal.price,
            "" if deal.normal_price is None else deal.normal_price,
            "" if deal.pct_off is None else round(deal.pct_off),
            " ".join(deal.tags), deal.label, deal.sku or "", deal.url, *_ai(deal.verdict),
        ])


def _ai(v) -> list:
    if not v:
        return ["", "", "", ""]
    return [v.verdict, f"{v.resale_low:.0f}-{v.resale_high:.0f}", round(v.est_profit), v.reason]


def summary_markdown(rows: list[tuple[str, Deal]]) -> str:
    """Table shown on the GitHub Actions run page."""
    if not rows:
        return "No new alerts this run.\n"
    out = ["| Stream | AI | Store | % off | Price | Item |", "|---|---|---|---|---|---|"]
    for route, d in rows:
        title = d.title.replace("|", "/")[:80]
        pct = "?" if d.pct_off is None else f"{d.pct_off:.0f}%"
        price = "?" if d.price is None else f"${d.price:,.2f}"
        ai = f"{d.verdict.emoji} {d.verdict.verdict} ~${d.verdict.est_profit:,.0f}" if d.verdict else "-"
        out.append(f"| {route} | {ai} | {d.store or '?'} | {pct} | {price} | [{title}]({d.url}) |")
    return "\n".join(out) + "\n"


def write_github_summary(rows: list[tuple[str, Deal]]) -> None:
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if target:
        with open(target, "a", encoding="utf-8") as f:
            f.write("## Deal Bot alerts\n\n" + summary_markdown(rows))
