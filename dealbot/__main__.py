"""Run the bot:  python -m dealbot            (real run: sends alerts)
              python -m dealbot --dry-run  (prints what it WOULD send, sends nothing)
              python -m dealbot --test-alert  (sends one sample alert to every route)"""
from __future__ import annotations

import argparse
import os
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from . import pipeline, results_log
from .models import Deal
from .notifiers import NOTIFIERS
from .sources import REGISTRY
from .store import SeenStore

ROOT = Path(__file__).resolve().parent.parent


def load_env_file(path: Path) -> None:
    """Read KEY=value lines from .env (local runs). Real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def route_matches(deal: Deal, route: dict) -> bool:
    if deal.fulfillment not in route.get("fulfillment", [deal.fulfillment]):
        return False
    pct = deal.pct_off or 0
    if pct < route.get("min_pct", 0) or pct >= route.get("max_pct", 1000):
        return False
    stores = route.get("stores", [])
    if stores and deal.store not in stores:
        return False
    sources = route.get("sources", [])
    return not sources or deal.source in sources


def collect(cfg: dict, only: str | None = None) -> list[Deal]:
    deals = []
    for name, fetch in REGISTRY.items():
        scfg = cfg.get("sources", {}).get(name, {})
        if not scfg.get("enabled") or (only and name != only):
            continue
        try:
            got = fetch(scfg)
            print(f"[source] {name}: {len(got)} items")
            deals.extend(got)
        except Exception as e:  # one broken feed must not stop the others
            print(f"[source] {name}: FAILED ({type(e).__name__}: {e})")
    return deals


def sample_deal() -> Deal:
    return Deal(title="TEST ALERT - DeWalt 20V Drill Kit (Model DCD777C2)", url="https://ntfy.sh",
                source="test", store="Home Depot", price=59.0, normal_price=159.0, pct_off=62.9,
                fulfillment="in_store", sku="DCD777C2", tags=["clearance"],
                posted_at=datetime.now(timezone.utc))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="dealbot")
    ap.add_argument("--dry-run", action="store_true", help="print alerts instead of sending")
    ap.add_argument("--test-alert", action="store_true", help="send one sample alert to every route")
    ap.add_argument("--source", help="only run this one source")
    ap.add_argument("--show-rejects", action="store_true", help="with --dry-run, list skipped deals")
    ap.add_argument("--config", default=str(ROOT / "config.toml"))
    ap.add_argument("--db", default=str(ROOT / "state" / "seen.sqlite"))
    args = ap.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    load_env_file(ROOT / ".env")
    cfg = tomllib.loads(Path(args.config).read_text(encoding="utf-8"))
    routes = cfg.get("route", [])

    if args.test_alert:
        ok = True
        for r in routes:
            target = os.environ.get(r.get("target_env", ""), "")
            try:
                NOTIFIERS[r["notifier"]](sample_deal(), r, target, cfg)
                print(f"sent test to {r['name']}")
            except Exception as e:
                ok = False
                print(f"FAILED {r['name']}: {e}")
        return 0 if ok else 1

    deals = [pipeline.enrich(d, cfg) for d in collect(cfg, args.source)]
    passed = []
    for d in deals:
        why = pipeline.reject_reason(d, cfg)
        if why is None:
            passed.append(d)
        elif args.dry_run and args.show_rejects:
            print(f"  skip ({why}): {d.title[:90]}")
    # Best first; posts with a known normal price win ties (more trustworthy % off).
    passed.sort(key=lambda d: (d.pct_off or 0, d.normal_price is not None), reverse=True)
    unique, fps = [], set()
    for d in passed:                      # same item on DealNews AND Slickdeals -> keep one
        if d.fingerprint not in fps:
            fps.add(d.fingerprint)
            unique.append(d)
    print(f"[filter] {len(unique)} of {len(deals)} deals pass the rule"
          + (f" ({len(passed) - len(unique)} duplicates merged)" if len(passed) > len(unique) else ""))

    seen = None if args.dry_run else SeenStore(args.db)
    log_path = Path(args.db).parent / "alerts_log.csv"
    cap = cfg["deal_rule"].get("max_alerts_per_run", 15)
    sent = failures = 0
    sent_rows = []
    for r in routes:
        count = 0
        for d in unique:
            if count >= cap or not route_matches(d, r):
                continue
            if seen and (seen.was_sent(r["name"], d.key, d.price)
                         or seen.was_sent(r["name"], d.fingerprint, d.price)):
                continue
            if args.dry_run:
                NOTIFIERS["console"](d, r, None, cfg)
                count += 1
                continue
            try:
                if NOTIFIERS[r["notifier"]](d, r, os.environ.get(r.get("target_env", ""), ""), cfg):
                    seen.mark_sent(r["name"], d.key, d.price)
                    seen.mark_sent(r["name"], d.fingerprint, d.price)
                    results_log.append(log_path, r["name"], d)
                    sent_rows.append((r["name"], d))
                    count += 1
            except Exception as e:
                failures += 1
                print(f"[send] {r['name']} FAILED: {type(e).__name__}: {e}")
        sent += count
    if seen:
        seen.prune()
        seen.close()
        results_log.write_github_summary(sent_rows)
    print(f"[done] {'would send' if args.dry_run else 'sent'} {sent} alerts, {failures} failures")
    return 1 if failures and not sent else 0


if __name__ == "__main__":
    raise SystemExit(main())
