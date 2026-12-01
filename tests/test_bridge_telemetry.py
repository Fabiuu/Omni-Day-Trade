import copy

import pytest

from engine.bridge import contract as c
from engine.bridge import telemetry as t

KEY = b"k" * 32
GOOD = {
    "engine_state": "RUNNING", "mode": "DEMO", "stop_all_active": False,
    "uptime_s": 3600, "last_activity_age_s": 1.5,
    "services": {"ws_connected": True, "deriv_ticks": "ok",
                 "deriv_candles": "ok", "rss_sentiment": "stale",
                 "economic_calendar": "ok", "market_context": "unknown"},
    "pc": {"cpu_pct": 3.2, "ram_mb": 280, "queue_pending": 0},
    "usage": {"ai_calls_today": 40, "ai_calls_limit": 1000},
    "demo_entries": [{"contract_id": 1, "symbol": "R_100", "direction": "CALL",
                      "stake": 1.0, "opened_at": 1800000000, "status": "won",
                      "profit": 0.9}],
    "news": [{"source": "BCB", "title": "Selic mantida em reuniao",
              "published_at": 1800000000}],
    "errors": [{"ts": 1800000000, "code": "ws_timeout",
                "message": "sem tick por 30 s"}],
}


def mut(path, value):
    s = copy.deepcopy(GOOD)
    cur = s
    for k in path[:-1]:
        cur = cur[k]
    cur[path[-1]] = value
    return s


def test_good_snapshot_and_empty_snapshot_pass():
    assert t.validate_snapshot(GOOD) is None
    assert t.validate_snapshot({}) is None


def test_good_snapshot_goes_through_build_batch_and_verify():
    b = c.build_batch(1, [], KEY, event_ts=1, sent_ts=2, engine_version="x",
                      config_version=1, snapshot=GOOD)
    assert c.verify_batch(b, KEY, 0)["ok"] is True


@pytest.mark.parametrize("snap", [
    None, [], {"extra": 1}, {"mode": "REAL"}, {"mode": "real"},
    mut(["engine_state"], "RODANDO"), mut(["stop_all_active"], 1),
    mut(["uptime_s"], -1), mut(["uptime_s"], True),
    mut(["last_activity_age_s"], float("nan")),
    mut(["services", "deriv_ticks"], "great"),
    mut(["services", "ws_connected"], "yes"),
    mut(["services", "api_token"], "x"),
    mut(["pc", "cpu_pct"], 101), mut(["pc", "ram_mb"], 1.5),
    mut(["usage", "ai_calls_today"], -3),
    mut(["demo_entries"], [GOOD["demo_entries"][0]] * 51),
    mut(["demo_entries", 0, "direction"], "BUY"),
    mut(["demo_entries", 0, "status"], "pending"),
    mut(["demo_entries", 0, "loginid"], "VRTC1234"),
    mut(["demo_entries", 0, "is_virtual"], 0),
    mut(["news", 0, "title"], "veja http://evil.example/x"),
    mut(["news", 0, "title"], "A" * 141),
    mut(["news", 0, "source"], "x" * 41),
    mut(["errors", 0, "message"], "tok " + "a" * 40),
    mut(["errors", 0, "code"], "Bad Code!"),
    mut(["errors", 0, "message"], ""),
    mut(["news"], [GOOD["news"][0]] * 21),
])
def test_bad_snapshots_rejected(snap):
    assert t.validate_snapshot(snap) is not None


def test_reason_never_echoes_content():
    r = t.validate_snapshot(mut(["errors", 0, "message"], "tok " + "a" * 40))
    assert "aaaa" not in r
