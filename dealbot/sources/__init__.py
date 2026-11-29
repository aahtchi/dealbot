"""Each source module exposes fetch(cfg: dict, state) -> list[Deal]."""
from . import bestbuy, dealnews, discord_feed, rss, slickdeals, woot, x_accounts

REGISTRY = {
    "dealnews": dealnews.fetch,
    "slickdeals": slickdeals.fetch,
    "rss": rss.fetch,
    "bestbuy": bestbuy.fetch,
    "woot": woot.fetch,
    "x": x_accounts.fetch,
    "discord": discord_feed.fetch,
}
