"""Each source module exposes fetch(cfg: dict) -> list[Deal]."""
from . import dealnews, slickdeals

REGISTRY = {
    "dealnews": dealnews.fetch,
    "slickdeals": slickdeals.fetch,
}
