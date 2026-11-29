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

from . import feedback, pipeline, results_log
from .ai_score import Scorer
from .models import Deal
from .notifiers import NOTIFIERS
from .sources import REGISTRY
from .state import State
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


def verdict_matches(deal: Deal, route: dict) -> bool:
    """Routes can be limited to AI verdicts, e.g. verdicts = ["SKIP"]; "none" = not scored."""
    wanted = route.get("verdicts")
    if not wanted:
        return True
    return (deal.verdict.verdict if deal.verdict else "none") in wanted


def route_matches(deal: Deal, route: dict, check_verdict: bool = True) -> bool:
    if check_verdict and not verdict_matches(deal, route):
        return False
    if deal.fulfillment not in route.get("fulfillment", [deal.fulfillment]):
        return False
    if deal.trusted:
        pass                      # an account you trust: send everything it posts
    else:
        pct = deal.pct_off or 0
        if pct < route.get("min_pct", 0) or pct >= route.get("max_pct", 1000):
            return False
    stores = route.get("stores", [])
    if stores and deal.store not in stores and not deal.trusted:
        return False
    sources = route.get("sources", [])
    return not sources or deal.source in sources


def collect(cfg: dict, state: State, only: str | None = None) -> list[Deal]:
    deals = []
    for name, fetch in REGISTRY.items():
        scfg = dict(cfg.get("sources", {}).get(name, {}))
        if not scfg.get("enabled") or (only and name != only):
            continue
        every = scfg.get("every_minutes", 0)
        if not only and every and not state.due(name, every):
            print(f"[source] {name}: not due yet (runs every {every} min)")
            continue
        scfg["_area"] = cfg.get("area", {})
        try:
            got = fetch(scfg, state)
            state.ran(name)
            print(f"[source] {name}: {len(got)} items")
            deals.extend(got)
        except Exception as e:  # one broken source must not stop the others
            print(f"[source] {name}: FAILED ({type(e).__name__}: {str(e)[:200]})")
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

    state = State(Path(args.db).parent / "state.json")
    deals = [pipeline.enrich(d, cfg) for d in collect(cfg, state, args.source)]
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

    # The database also holds AI verdicts; a practice run reads/saves those but never marks alerts sent.
    db = SeenStore(args.db)
    seen = None if args.dry_run else db

    def already_sent(r, d):
        return seen and (seen.was_sent(r["name"], d.key, d.price)
                         or seen.was_sent(r["name"], d.fingerprint, d.price))

    # AI verdicts for everything that's new to at least one stream (one parallel batch).
    if not args.dry_run:
        try:
            got = feedback.collect(cfg, db, state)
            if got:
                print(f"[feedback] {got} new 👍/👎 ratings saved")
        except Exception as e:
            print(f"[feedback] could not read ratings: {type(e).__name__}: {e}")
    candidates = {d.key: d for r in routes for d in unique
                  if route_matches(d, r, check_verdict=False) and not already_sent(r, d)}
    scorer = Scorer(cfg.get("ai", {}))
    pending: set[str] = set()
    if scorer.enabled:
        n, pending = scorer.score_all(list(candidates.values()), db, feedback.prompt_examples(db))
        print(f"[ai] {n} newly scored, {len(candidates) - n - len(pending)} from saved verdicts"
              + (f", {len(pending)} waiting for next run" if pending else ""))
    else:
        print("[ai] off (no ANTHROPIC_API_KEY or [ai] enabled = false): sending unscored")

    log_path = Path(args.db).parent / "alerts_log.csv"
    cap = cfg["deal_rule"].get("max_alerts_per_run", 15)
    sent = failures = 0
    sent_rows = []
    for r in routes:
        count = 0
        target = os.environ.get(r.get("target_env", ""), "")
        if not args.dry_run and r.get("notifier") != "console" and not target:
            print(f"[send] {r['name']}: waiting for the {r.get('target_env')} secret (skipped)")
            continue
        for d in unique:
            if count >= cap or d.key in pending or not route_matches(d, r):
                continue
            if already_sent(r, d):
                continue
            if args.dry_run:
                NOTIFIERS["console"](d, r, None, cfg)
                count += 1
                continue
            try:
                if NOTIFIERS[r["notifier"]](d, r, target, cfg):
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
        state.save()
        results_log.write_github_summary(sent_rows)
    db.close()
    print(f"[done] {'would send' if args.dry_run else 'sent'} {sent} alerts, {failures} failures")
    return 1 if failures and not sent else 0


if __name__ == "__main__":
    raise SystemExit(main())
