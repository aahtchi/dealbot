# Deal Bot

Watches deal feeds for items **50%+ below normal price** and pushes them to your phone,
split into **In-store** and **Online** streams. Runs every 30 minutes on GitHub, so it
works while your laptop is off.

## Everyday use

| What you want | Do this |
|---|---|
| Change the % off, stores, blocked words | Edit `config.toml` (notes inside explain each line) |
| See what it would send, without sending | `python -m dealbot --dry-run` |
| See why deals were skipped | `python -m dealbot --dry-run --show-rejects` |
| Send a sample alert to your phone | `python -m dealbot --test-alert` |
| Run the checks | `python -m pytest tests -q` |

## Phone setup (ntfy)

1. Open the **ntfy** app (same one as your shoe alerts).
2. Tap **+**, enter the in-store topic name from your `.env` file, tap **Subscribe**.
3. Tap **+** again and add the online topic.
4. Optional: long-press the in-store topic and set it to a louder sound (it's the one worth running out for).

Topic names act like passwords. Don't post them anywhere.

## How it decides

1. **Sources** (`dealbot/sources/`): DealNews and Slickdeals public feeds (front page,
   popular, plus "clearance", "price error" and "in-store" searches). No keys, no cost.
2. **Reading the post** (`parse.py`): finds price, normal price ("regular $135",
   "90-day average of $97", "a $130 savings"), % off, store, and SKU from store links.
3. **In-store vs Online** (`classify.py`): words like *in-store, in-warehouse, YMMV, B&M,
   hidden clearance* mean In-store; shipping / promo-code wording means Online; both = Both.
4. **Filter** (`pipeline.py`): too old, blocked words, store not on your list,
   store-wide "up to X%" sales, or under your % threshold are skipped.
5. **Routes** (`config.toml` → `[[route]]`): each alert stream. A deal goes to every route
   it matches (by In-store/Online, % range, store). Discord tiers later are just more routes.
6. **No repeats** (`store.py`): remembers item + price per stream. Same price never re-alerts;
   a further price drop does.

## Adding things later

- **Discord channel:** add a `[[route]]` with `notifier = "discord"` and put the webhook in a secret.
- **Discord % tiers:** one route per tier using `min_pct` / `max_pct` (e.g. 60–70, 70–80, 80–90, 90+).
- **New source:** add a file in `dealbot/sources/` with `fetch(cfg) -> list[Deal]` and list it in
  `sources/__init__.py`.
