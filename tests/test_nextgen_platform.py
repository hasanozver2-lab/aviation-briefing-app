"""Verification tests for the 4-Layer Commercial & Platform Expansion:
1. Mobile UX layout fixes, Offline PWA Service Worker (sw.js), and dev_server HTTPS fallback.
2. Airline & OEM Equities and Fuel Cost Sensitivity Radar (_equities.py).
3. Automated Morning Executive Digest & Flash FIR Crisis Alerts (_alert_dispatch.py).
4. Custom Domain Universal/App Links & Mobile Store Release Packager (prepare_mobile_release.py).
"""

import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from api import _alert_dispatch, _equities, github_store
from scripts import build_pages, dev_server, prepare_mobile_release
from tests.test_commercial_gtm import _invoke_index_handler

PROJECT_DIR = Path(__file__).resolve().parents[1]
PUBLIC_DIR = PROJECT_DIR / "public"


def test_layer1_mobile_css_service_worker_and_dev_server_https_fallback(monkeypatch, tmp_path):
    html = (PUBLIC_DIR / "index.html").read_text(encoding="utf-8")
    assert "header.mast #menu-btn-label { display: none; }" in html
    assert ".article { position: fixed; inset: 0; z-index: 75;" in html
    assert 'navigator.serviceWorker.register("./sw.js")' in html

    sw_res = _invoke_index_handler("GET", "/sw.js")
    assert sw_res["status"] == 200
    assert "javascript" in sw_res["headers"].get("Content-Type", "")
    assert sw_res["headers"].get("Cache-Control") == "no-cache"
    assert b"aerobrief-shell-v1" in sw_res["body"]

    # Verify build_pages copies sw.js too
    from tests.test_pages_export import Snapshots
    build_pages.build(tmp_path, Snapshots())
    assert (tmp_path / "sw.js").is_file()

    # Verify dev_server falls back to HTTPS raw JSON when git fetch fails (e.g. corporate schannel block)
    monkeypatch.setattr(dev_server, "_last_git_fetch", 0)
    monkeypatch.setattr(dev_server, "_last_git_fetch_ok", False)
    dev_server._http_json_cache.clear()
    monkeypatch.setattr(dev_server.github_store, "_git", lambda *a, **kw: SimpleNamespace(returncode=128, stdout=b"", stderr=b"schannel error"))
    monkeypatch.setattr(dev_server.github_store, "get_public_json", lambda pathname, timeout=6: {"date": "2026-12-25", "status": "ok", "path": pathname})

    fallback_payload = dev_server.fast_read_branch_json("briefings/latest.json")
    assert fallback_payload == {"date": "2026-12-25", "status": "ok", "path": "briefings/latest.json"}


def test_layer2_equities_quote_parser_and_zero_network_fuel_sensitivity_presenter():
    base_ts = 1765000000
    chart_payload = {
        "chart": {
            "result": [{
                "meta": {"currency": "EUR"},
                "timestamp": [base_ts + i * 86400 for i in range(30)],
                "indicators": {"quote": [{"close": [6.0 + i * 0.1 for i in range(30)]}]},
            }]
        }
    }

    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps(chart_payload).encode("utf-8")

    snap = _equities.fetch_equities_snapshot(opener=lambda req, timeout=8: FakeResp())
    assert "LHA.DE" in snap["quotes"]
    lha_q = snap["quotes"]["LHA.DE"]
    assert lha_q["close"] == 8.9
    assert lha_q["low_52_weeks"] == 6.0
    assert lha_q["high_52_weeks"] == 8.9
    assert lha_q["position_52_weeks_pct"] == 100.0
    assert len(lha_q["sparkline"]) == 30

    # Present with a +5.0% weekly jet fuel jump -> HEADWIND & negative margin bps on unhedged carriers
    market = {
        "items": [{
            "series_id": "us_gulf_coast_jet_fuel",
            "name": "U.S. Gulf Coast Jet Fuel",
            "value": 2.45,
            "changes": {"weekly_pct": 5.0},
        }]
    }
    stories = [{"headline": "Lufthansa expands Munich A350 long-haul bank", "original_source": {"title": "LH Munich"}}]
    presented = _equities.present_equities_watch(snap, market=market, stories=stories)
    assert presented["fuel_regime"] == "HEADWIND"
    assert presented["quotes_available"] == len(_equities.TRACKED_EQUITIES)

    by_sym = {it["symbol"]: it for it in presented["items"]}
    assert by_sym["LHA.DE"]["catalyst_count"] == 1
    assert by_sym["LHA.DE"]["est_weekly_margin_bps"] < 0
    # United is 100% unhedged so its bps headwind is sharper than heavily hedged Ryanair
    assert by_sym["UAL"]["est_weekly_margin_bps"] < by_sym["RYAAY"]["est_weekly_margin_bps"]
    assert by_sym["AIR.PA"]["est_weekly_margin_bps"] is None


def test_layer3_morning_digest_and_flash_fir_crisis_alert_idempotency_and_delivery():
    briefing = {
        "date": "2026-12-25",
        "date_str": "25 December 2026",
        "market": {"items": [
            {"series_id": "brent_spot", "value": 93.05, "changes": {"daily_pct": 1.1}},
            {"series_id": "jet_fuel_brent_crack_spread", "value": 21.40},
        ]},
        "executive_digest": {"items": [
            {"label_en": "Operations & Agenda", "summary": "LATAM orders Embraer E195-E2 jets.", "metric": "74 aircraft"},
        ]},
        "airspace_radar": {
            "do_not_operate_count": 2,
            "zones": [
                {"id": "fir-iran", "country_en": "Iran", "fir": "OIIX", "risk_level": "DO_NOT_OPERATE", "restriction_en": "Closed to civil ops"},
                {"id": "fir-lebanon", "country_en": "Lebanon", "fir": "OLBB", "risk_level": "DO_NOT_OPERATE", "restriction_en": "All altitudes closed"},
            ],
        },
        "stories": [
            {
                "story_id": "st-1",
                "headline": "Emergency EASA CZIB issued for OLBB FIR",
                "why_it_matters": "Immediate rerouting required across Eastern Mediterranean corridors.",
                "level": "critical",
                "badges": ["breaking"],
                "original_source": {"source_name": "EASA", "url": "https://easa.europa.eu/czib"},
            }
        ],
    }

    # Prior state already knew fir-iran, so fir-lebanon + st-1 are newly detected crisis triggers!
    prior_state = {
        "last_morning_digest_date": "2026-12-24",
        "alerted_closed_firs": ["fir-iran"],
        "alerted_breaking_ids": [],
    }
    sent_tg = []
    sent_emails = []

    class FakeTgResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({"ok": True, "result": {"message_id": 42}}).encode("utf-8")

    def fake_tg_opener(req, timeout=12):
        sent_tg.append(json.loads(req.data.decode("utf-8")))
        return FakeTgResp()

    class FakeSMTP:
        def __init__(self, host, port, timeout=12):
            self.host = host

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def ehlo(self):
            pass

        def starttls(self, context=None):
            pass

        def login(self, u, p):
            pass

        def send_message(self, msg):
            sent_emails.append(msg)

    env = {
        "TELEGRAM_BOT_TOKEN": "123:test-token",
        "TELEGRAM_CHAT_ID": "@aviation_exec",
        "SMTP_HOST": "smtp.example.com",
        "SMTP_PORT": "587",
        "SMTP_FROM": "briefing@aviationbriefing.app",
        "ALERT_EMAIL_RECIPIENTS": "ceo@carrier.com, vp.ops@carrier.com",
        "PUBLIC_APP_URL": "https://aviationbriefing.app",
    }

    res1 = _alert_dispatch.dispatch_scheduled_alerts(
        briefing,
        prior_state,
        force_morning=True,
        env_override=env,
        telegram_opener=fake_tg_opener,
        smtp_factory=FakeSMTP,
    )
    assert res1["morning_scheduled"] is True
    assert res1["crisis_scheduled"] is True
    assert len(sent_tg) == 2
    assert "Morning Executive Dispatch" in sent_tg[0]["text"]
    assert "Lebanon (OLBB)" in sent_tg[1]["text"]
    assert "https://aviationbriefing.app" in sent_tg[0]["text"]
    assert len(sent_emails) == 2

    # Second run on same day with updated state must NOT resend morning digest or duplicate FIR alert!
    res2 = _alert_dispatch.dispatch_scheduled_alerts(
        briefing,
        res1["next_state"],
        force_morning=False,
        env_override=env,
        telegram_opener=fake_tg_opener,
        smtp_factory=FakeSMTP,
    )
    assert res2["morning_scheduled"] is False
    assert res2["crisis_scheduled"] is False
    assert len(sent_tg) == 2


def test_layer4_well_known_universal_links_and_mobile_release_packager(tmp_path):
    aasa = _invoke_index_handler("GET", "/.well-known/apple-app-site-association")
    assert aasa["status"] == 200
    assert "application/json" in aasa["headers"].get("Content-Type", "")
    assert b"com.aviationbriefing.executive" in aasa["body"]

    assetlinks = _invoke_index_handler("GET", "/.well-known/assetlinks.json")
    assert assetlinks["status"] == 200
    assert b"com.aviationbriefing.executive" in assetlinks["body"]

    audit = prepare_mobile_release.audit_release_readiness(PROJECT_DIR)
    assert audit["ok"] is True, audit["errors"]

    stage_out = tmp_path / "cap_www"
    original_html = (PUBLIC_DIR / "index.html").read_text(encoding="utf-8")
    staged = prepare_mobile_release.stage_capacitor_bundle(stage_out, api_origin="https://aviationbriefing.app")
    assert staged["api_origin"] == "https://aviationbriefing.app"
    staged_html = (stage_out / "index.html").read_text(encoding="utf-8")
    assert '<meta name="aerobrief-api-origin" content="https://aviationbriefing.app">' in staged_html
    # Original source file must remain untouched (no external https:// URLs injected into source control)
    assert (PUBLIC_DIR / "index.html").read_text(encoding="utf-8") == original_html

    with pytest.raises(ValueError, match="https://"):
        prepare_mobile_release.stage_capacitor_bundle(tmp_path / "bad_www", api_origin="http://insecure.example.com")
