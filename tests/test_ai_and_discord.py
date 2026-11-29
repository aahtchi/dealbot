"""AI verdict routing, verdict caching, 👍/👎 ratings and the Discord reader (no network, no cost)."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import tomllib

from dealbot import ai_score, feedback, notifiers
from dealbot.__main__ import route_matches
from dealbot.ai_score import Scorer, Verdict
from dealbot.models import Deal
from dealbot.sources import discord_feed
from dealbot.state import State
from dealbot.store import SeenStore

CFG = tomllib.loads((Path(__file__).resolve().parent.parent / "config.toml").read_text(encoding="utf-8"))
ROUTES = {r["name"]: r for r in CFG["route"]}

FLIP = dict(verdict="FLIP", resale_low=190, resale_high=220, est_profit=45, best_platform="eBay",
            sell_speed="days", reason="Strong demand, easy ship.")
SKIP = dict(FLIP, verdict="SKIP", est_profit=-5, reason="No-name brand, fake list price.")


class FakeClient:
    """Stands in for the Anthropic client: answers FLIP for Dyson, SKIP for everything else."""
    def __init__(self):
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kw):
        self.calls.append(kw)
        item = kw["messages"][0]["content"]
        body = FLIP if "Dyson" in item else SKIP
        return SimpleNamespace(stop_reason="end_turn",
                               content=[SimpleNamespace(type="text", text=json.dumps(body))])


def scorer(monkeypatch, **cfg):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    s = Scorer({"enabled": True, **cfg})
    s.client = FakeClient()
    return s


def deal(title, price=100.0, **kw):
    return Deal(title=title, url="https://x.test/" + title.replace(" ", ""), source="t",
                store="Walmart", price=price, pct_off=60, **kw)


def test_verdicts_route_flip_to_phone_and_skip_to_skipped(monkeypatch, tmp_path):
    s = scorer(monkeypatch)
    good, junk = deal("Dyson V8 Vacuum"), deal("Generic Robot Vacuum")
    s.score_all([good, junk], SeenStore(tmp_path / "db.sqlite"))
    assert good.verdict.verdict == "FLIP" and junk.verdict.verdict == "SKIP"
    assert route_matches(good, ROUTES["Phone - Online"]) and not route_matches(good, ROUTES["Phone - Skipped"])
    assert route_matches(junk, ROUTES["Phone - Skipped"]) and not route_matches(junk, ROUTES["Phone - Online"])
    unscored = deal("Anything")
    assert route_matches(unscored, ROUTES["Phone - Online"])        # AI off/failed -> still alerts


def test_request_shape(monkeypatch, tmp_path):
    s = scorer(monkeypatch)
    s.score_all([deal("Dyson V8 Vacuum")], SeenStore(tmp_path / "db.sqlite"), "past ratings here")
    kw = s.client.calls[0]
    assert kw["model"] == "claude-opus-5-5"
    assert kw["output_config"]["format"]["type"] == "json_schema"
    assert kw["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in kw["betas"]
    assert kw["messages"][0]["content"].startswith("past ratings here")


def test_same_item_same_price_is_never_paid_for_twice(monkeypatch, tmp_path):
    db = SeenStore(tmp_path / "db.sqlite")
    s = scorer(monkeypatch)
    s.score_all([deal("Dyson V8 Vacuum")], db)
    again = deal("Dyson V8 Vacuum")
    n, _ = s.score_all([again], db)
    assert n == 0 and again.verdict.verdict == "FLIP" and len(s.client.calls) == 1
    cheaper = deal("Dyson V8 Vacuum", price=80)
    n, _ = s.score_all([cheaper], db)                                  # price dropped -> fresh look
    assert n == 1


def test_cap_leaves_extras_for_next_run(monkeypatch, tmp_path):
    s = scorer(monkeypatch, max_per_run=2)
    ds = [deal(f"Item {i}") for i in range(5)]
    n, pending = s.score_all(ds, SeenStore(tmp_path / "db.sqlite"))
    assert n == 2 and len(pending) == 3


def test_ai_off_without_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert not Scorer({"enabled": True}).enabled


def test_alert_text_and_buttons(monkeypatch):
    monkeypatch.setenv("NTFY_TOPIC_FEEDBACK", "fb-topic")
    d = deal("Dyson V8 Vacuum")
    d.verdict = Verdict(**FLIP)
    assert notifiers.headline(d).startswith("🟢 FLIP")
    assert "~$45 profit" in notifiers.body_lines(d, CFG)[0]
    btns = feedback.buttons(d, CFG)
    assert [b["label"] for b in btns] == ["👍 Good", "👎 Not for me"]
    assert json.loads(btns[0]["body"])["v"] == "FLIP"


def test_feedback_is_collected_once_and_shown_to_ai(monkeypatch, tmp_path):
    monkeypatch.setenv("NTFY_TOPIC_FEEDBACK", "fb-topic")
    lines = "\n".join(json.dumps({"id": f"m{i}", "time": 100 + i, "event": "message",
                                  "message": json.dumps({"r": r, "k": "fp:x", "t": "Dyson V8", "v": "FLIP", "p": 130})})
                      for i, r in enumerate(["up", "down"]))
    monkeypatch.setattr(feedback, "get", lambda url: lines.encode())
    db, st = SeenStore(tmp_path / "db.sqlite"), State(tmp_path / "s.json")
    assert feedback.collect(CFG, db, st) == 2
    assert feedback.collect(CFG, db, st) == 0                         # same messages: not double counted
    text = feedback.prompt_examples(db)
    assert "Dyson V8" in text and "liked it" in text and "did NOT like it" in text


def test_discord_reads_embeds_from_all_my_channels(monkeypatch, tmp_path):
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "t")
    msg = {"id": "555", "timestamp": "2026-11-28T20:00:00+00:00", "content": "",
           "embeds": [{"title": "Ninja Creami $99.99 at Target", "url": "https://www.target.com/p/x/-/A-12345678",
                       "fields": [{"name": "Retail", "value": "$229.99"}, {"name": "Store", "value": "Target"}],
                       "thumbnail": {"url": "https://img/x.png"}}]}

    def fake(url, headers=None):
        if url.endswith("/users/@me/guilds"):
            return [{"id": "g1"}]
        if "/guilds/g1/channels" in url:
            return [{"id": "c1", "name": "divine-announcements", "type": 0},
                    {"id": "c2", "name": "general", "type": 0}, {"id": "v1", "name": "voice", "type": 2}]
        assert "/channels/c1/" in url, url                            # general + voice are skipped
        return [msg]

    monkeypatch.setattr(discord_feed, "get_json", fake)
    st = State(tmp_path / "s.json")
    deals = discord_feed.fetch({"skip_channels": ["general"]}, st)
    d = deals[0]
    assert d.label == "Discord #divine-announcements" and d.store == "Target" and d.price == 99.99
    assert d.url.startswith("https://www.target.com") and d.image == "https://img/x.png" and d.trusted
    assert "Retail: $229.99" in d.description and st.get("discord_after:c1") == "555"
