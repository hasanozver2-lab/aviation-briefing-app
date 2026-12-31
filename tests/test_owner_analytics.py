"""Tests for Password-Protected Owner Analytics (/admin), Persistent KV Store & Telegram Subscriber Alerts."""

import json
from pathlib import Path

import pytest

from api import _commercial, _telemetry
from tests.test_commercial_gtm import _invoke_index_handler

PROJECT_DIR = Path(__file__).resolve().parents[1]


def test_admin_page_headers_and_strict_auth_protection(monkeypatch, tmp_path):
    monkeypatch.setenv("AEROBRIEF_TELEMETRY_PATH", str(tmp_path / "telemetry.json"))
    monkeypatch.setenv("ADMIN_STATS_KEY", "super-secret-owner-key-2026")

    page_res = _invoke_index_handler("GET", "/admin")
    assert page_res["status"] == 200
    assert page_res["headers"].get("Cache-Control") == "no-store"
    assert "noindex" in page_res["headers"].get("X-Robots-Tag", "")
    assert b"Owner Analytics" in page_res["body"]

    # Wrong password -> 403
    bad_body = json.dumps({"action": "admin_stats", "admin_key": "wrong-key"}).encode("utf-8")
    bad_res = _invoke_index_handler("POST", "/api/briefing", body_bytes=bad_body)
    assert bad_res["status"] == 403

    # Correct password -> 200 with KPIs
    ok_body = json.dumps({"action": "admin_stats", "admin_key": "super-secret-owner-key-2026"}).encode("utf-8")
    ok_res = _invoke_index_handler("POST", "/api/briefing", body_bytes=ok_body)
    assert ok_res["status"] == 200
    payload = json.loads(ok_res["body"].decode("utf-8"))
    assert payload["ok"] is True
    assert "kpis" in payload and "timeline_14d" in payload

    # Cloud production without ADMIN_STATS_KEY must NEVER fall back to local-dev
    monkeypatch.delenv("ADMIN_STATS_KEY", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    monkeypatch.delenv("REFRESH_SECRET", raising=False)
    monkeypatch.setattr(_telemetry, "_FALLBACK_ENV", {})
    monkeypatch.setenv("VERCEL", "1")
    unconf_body = json.dumps({"action": "admin_stats", "admin_key": "local-dev"}).encode("utf-8")
    unconf_res = _invoke_index_handler("POST", "/api/briefing", body_bytes=unconf_body)
    assert unconf_res["status"] == 403


def test_visitor_deduplication_linkedin_referrer_client_events_and_zero_raw_ip(monkeypatch, tmp_path):
    store_file = tmp_path / "telemetry.json"
    monkeypatch.setenv("AEROBRIEF_TELEMETRY_PATH", str(store_file))
    monkeypatch.delenv("KV_REST_API_URL", raising=False)
    monkeypatch.delenv("UPSTASH_REDIS_REST_URL", raising=False)
    monkeypatch.setattr(_telemetry, "_FALLBACK_ENV", {})

    iphone_headers = {
        "X-Forwarded-For": "203.0.113.45",
        "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4 like Mac OS X) Mobile/15E148",
        "X-Vercel-IP-Country": "DE",
        "Referer": "https://www.linkedin.com/feed/",
    }
    # Same iPhone reloads twice on the same day -> 1 unique visitor, 2 pageviews
    assert _telemetry.record_visit(iphone_headers, day_override="2026-12-30") is True
    assert _telemetry.record_visit(iphone_headers, day_override="2026-12-30") is True

    # Bot User-Agent is ignored
    assert _telemetry.record_visit({"User-Agent": "Googlebot/2.1"}, day_override="2026-12-30") is False

    # Raw IP must NEVER appear anywhere in stored file
    raw_disk = store_file.read_text(encoding="utf-8")
    assert "203.0.113.45" not in raw_disk

    # Client events
    for ev in ("pwa_install", "standalone_open", "offline_download", "qr_share", "story_open"):
        ev_body = json.dumps({"action": "track_event", "event": ev}).encode("utf-8")
        res = _invoke_index_handler("POST", "/api/briefing", body_bytes=ev_body)
        assert res["status"] == 200

    bad_ev = json.dumps({"action": "track_event", "event": "unknown_hack"}).encode("utf-8")
    assert _invoke_index_handler("POST", "/api/briefing", body_bytes=bad_ev)["status"] == 400

    dash = _telemetry.get_admin_dashboard_data()
    k = dash["kpis"]
    assert k["pageviews_all_time"] == 2
    assert k["unique_all_time"] == 1
    assert k["pwa_installs"] == 1
    assert k["standalone_opens"] == 1
    assert k["offline_downloads"] == 1
    assert k["qr_shares"] == 1
    assert k["story_opens"] == 1
    assert dash["countries"][0] == {"key": "DE", "count": 2}
    assert dash["platforms"][0] == {"key": "ios", "count": 2}
    assert dash["referrers"][0] == {"key": "linkedin", "count": 2}


def test_subscriber_telegram_alert_and_upstash_kv_pipeline_adapter(monkeypatch, tmp_path):
    monkeypatch.setattr(_commercial, "LOCAL_STORE_PATH", tmp_path / "accounts.json")
    monkeypatch.setenv("AEROBRIEF_TELEMETRY_PATH", str(tmp_path / "telemetry.json"))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "999:test-bot")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "-100123456")

    tg_messages = []

    class FakeResp:
        def __init__(self, obj):
            self._obj = obj

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps(self._obj).encode("utf-8")

    monkeypatch.setattr(
        _telemetry.urllib.request,
        "urlopen",
        lambda req, timeout=6: (tg_messages.append(json.loads(req.data.decode("utf-8"))), FakeResp({"ok": True}))[1],
    )

    sub = _commercial.handle_commercial_action({
        "action": "subscribe",
        "email": "head.network@qatarairways.com.qa",
        "role": "network_fleet",
        "home_carrier": "Qatar Airways",
    })
    assert sub["ok"] is True
    assert len(tg_messages) == 1
    assert "head.network@qatarairways.com.qa" not in tg_messages[0]["text"]
    assert "Qatar Airways" not in tg_messages[0]["text"]
    assert "New Briefing Subscriber" in tg_messages[0]["text"]

    # Erase account wipes subscriber from telemetry store too
    _commercial.handle_commercial_action({
        "action": "delete_account",
        "email": "head.network@qatarairways.com.qa",
        "account_token": sub["account_token"],
    })
    assert _telemetry.get_admin_dashboard_data()["kpis"]["subscribers_total"] == 0


@pytest.mark.parametrize("bad_row", [{"error": "internal details"}, {}, None])
def test_dashboard_rejects_partial_pipeline_success(monkeypatch, tmp_path, bad_row):
    import io

    monkeypatch.setenv("AEROBRIEF_TELEMETRY_PATH", str(tmp_path / "fallback.json"))
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setattr(_telemetry, "kv_credentials", lambda: ("https://redis.test", "fixture"))
    calls = []

    def reply(req, timeout):
        commands = json.loads(req.data)
        calls.append(commands)
        rows = [{"result": 0 if c[0] == "PFCOUNT" else []} for c in commands]
        rows[-1] = bad_row
        return io.BytesIO(json.dumps(rows).encode())

    monkeypatch.setattr(_telemetry.urllib.request, "urlopen", reply)
    out = _telemetry.get_admin_dashboard_data()
    assert out["storage"]["status"] == "read_failed"
    assert not out["storage"]["persistent"]
    assert len(calls) == 1
    assert "internal details" not in json.dumps(out)


@pytest.mark.parametrize("probe, daily, source, status", [
    (["OK", "ok", -1, -1, -1], 3, 3, "verified"),
    (["OK", "ok", -1, -1, -1], 2, 3, "check_counts"),
    (["OK", "ok", -1, -1, -1], 3, 4, "check_counts"),
    (["OK", "ok", -1, -1, 300], 3, 3, "check_expiry"),
    (["OK", "ok", -2, -1, -1], 3, 3, "check_expiry"),
    (["OK", None, -1, -1, -1], 3, 3, "probe_failed"),
    (None, 3, 3, "probe_failed"),
])
def test_admin_storage_health_preserves_readable_totals(monkeypatch, probe, daily, source, status):
    monkeypatch.setattr(_telemetry, "is_kv_configured", lambda: True)
    totals = {"aerobrief:totals": ["pageviews", "3"], "aerobrief:daily_views": ["2026-01-01", str(daily)],
              "aerobrief:referrers": ["direct", str(source)]}

    def pipeline(commands):
        if commands[0][0] == "SET":
            key = commands[0][1]
            assert key.startswith("aerobrief:probe:")
            assert commands == [
                ["SET", key, "ok", "EX", 30], ["GET", key], ["TTL", "aerobrief:totals"],
                ["TTL", "aerobrief:daily_views"], ["TTL", "aerobrief:readers:v2"],
            ]
            return probe
        assert all(c[0] in ("HGETALL", "PFCOUNT") for c in commands)
        return [2 if op == "PFCOUNT" else totals.get(key, []) for op, key in commands]

    monkeypatch.setattr(_telemetry, "_kv_pipeline", pipeline)
    out = _telemetry.get_admin_dashboard_data()
    assert out["storage"]["status"] == status
    assert out["storage"]["persistent"] == (status == "verified")
    assert out["storage"]["daily_sum"] == daily
    assert out["storage"]["source_sum"] == source
    assert out["kpis"]["pageviews_all_time"] == 3


def test_empty_redis_and_mismatched_credentials(monkeypatch):
    env = {"KV_REST_API_URL": "https://first.test", "UPSTASH_REDIS_REST_TOKEN": "second"}
    monkeypatch.setattr(_telemetry, "_env", lambda name: env.get(name, ""))
    assert not _telemetry.is_kv_configured()
    env["UPSTASH_REDIS_REST_URL"] = "https://second.test"
    assert _telemetry.kv_credentials() == ("https://second.test", "second")
    monkeypatch.setattr(_telemetry, "_kv_pipeline", lambda cmds: ["OK", "ok", -2, -2, -2])
    assert _telemetry._check_counter_storage(0, 0, 0, 0)["status"] == "awaiting_views"
