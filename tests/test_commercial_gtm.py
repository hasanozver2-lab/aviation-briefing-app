"""Commercial Go-To-Market (App Store / Play Store / SaaS) verification suite."""

import io
import json
from pathlib import Path

import pytest

from api import _commercial, _engine, _executive_intel, earnings_calendar, fleet_watch
from api.index import handler as index_handler
from tests.test_premium_features import NestedButtonChecker

PROJECT_DIR = Path(__file__).resolve().parents[1]
PUBLIC_DIR = PROJECT_DIR / "public"


def _invoke_index_handler(method, path, body_bytes=b""):
    """Invoke api.index.handler in-memory without opening sockets."""
    sent = {"status": None, "headers": {}, "body": b""}

    class DummyHandler(index_handler):
        def __init__(self):
            self.path = path
            self.command = method
            self.headers = {"Content-Length": str(len(body_bytes)), "Content-Type": "application/json"}
            self.rfile = io.BytesIO(body_bytes)
            self.wfile = io.BytesIO()

        def send_response(self, code, message=None):
            sent["status"] = code

        def send_header(self, keyword, value):
            sent["headers"][keyword] = value

        def end_headers(self):
            pass

    h = DummyHandler()
    getattr(h, f"do_{method}")()
    sent["body"] = h.wfile.getvalue()
    return sent


def test_commercial_copyright_safe_mode_strips_restricted_excerpts_and_keeps_open_regulator():
    stories = [
        {
            "story_id": "s-aerotime",
            "headline": "Airline orders 20 narrowbody aircraft",
            "lead": "Synthesized executive summary.",
            "article_body": "Verbatim publisher paragraph from AeroTime that must not be redistributed commercially.",
            "source_description": "Verbatim RSS description from AeroTime.",
            "original_source": {"source_name": "AeroTime", "source_type": "trade_media", "url": "https://aerotime.aero/x"},
        },
        {
            "story_id": "s-bbc",
            "headline": "European carrier reports summer earnings",
            "lead": "Synthesized executive summary.",
            "article_body": "BBC News Business non-commercial RSS body.",
            "source_description": "BBC News Business summary.",
            "original_source": {"source_name": "BBC News Business", "source_type": "mainstream", "url": "https://bbc.co.uk/x"},
        },
        {
            "story_id": "s-aaib",
            "headline": "AAIB publishes safety bulletin on landing gear actuator",
            "lead": "Regulator safety summary.",
            "article_body": "Open Government Licence v3.0 official bulletin excerpt permitted for commercial reuse.",
            "source_description": "Official AAIB safety bulletin.",
            "original_source": {"source_name": "AAIB UK", "source_type": "regulator", "url": "https://gov.uk/aaib/x"},
        },
    ]
    _commercial.enforce_commercial_copyright(stories)

    assert stories[0]["excerpt_permitted"] is False
    assert stories[0]["article_body"] == ""
    assert stories[0]["source_description"] == ""
    assert stories[0]["lead"] == "Synthesized executive summary."

    assert stories[1]["excerpt_permitted"] is False
    assert stories[1]["article_body"] == ""
    assert stories[1]["source_description"] == ""

    assert stories[2]["excerpt_permitted"] is True
    assert "Open Government Licence" in stories[2]["article_body"]


def test_dynamic_home_carrier_lens_adapts_rival_moves_for_global_users():
    thy_expansion = {
        "story_id": "s-tk",
        "headline": "Turkish Airlines launches daily flights to Sydney",
        "lead": "Carrier expands Australia network.",
        "event_type": "route_network",
        "entities": {"carriers": [{"name": "Turkish Airlines", "iata": "TK"}]},
        "original_source": {"title": "Turkish Airlines launches Sydney", "source_name": "Official"},
    }
    lh_expansion = {
        "story_id": "s-lh",
        "headline": "Lufthansa adds 5 weekly A350 flights to Seoul",
        "lead": "Hub capacity expansion in Munich.",
        "event_type": "route_network",
        "entities": {"carriers": [{"name": "Lufthansa", "iata": "LH"}]},
        "original_source": {"title": "Lufthansa adds Seoul", "source_name": "Official"},
    }

    # Legacy default (None) excludes Turkish Airlines and flags Lufthansa
    assert _executive_intel.detect_rival_hub_move(thy_expansion) is None
    assert _executive_intel.detect_rival_hub_move(lh_expansion)["carrier"] == "Lufthansa"

    # Lufthansa executive lens: excludes Lufthansa as home, flags Turkish Airlines as rival!
    assert _executive_intel.detect_rival_hub_move(lh_expansion, home_carrier="Lufthansa Group") is None
    tk_rival = _executive_intel.detect_rival_hub_move(thy_expansion, home_carrier="Lufthansa Group")
    assert tk_rival is not None and tk_rival["carrier"] == "Turkish Airlines"

    # Global neutral lens (lessor/analyst): flags both major hub moves
    assert _executive_intel.detect_rival_hub_move(lh_expansion, home_carrier="Global")["carrier"] == "Lufthansa"
    assert _executive_intel.detect_rival_hub_move(thy_expansion, home_carrier="Global")["carrier"] == "Turkish Airlines"


def test_subscribe_sync_profile_and_apple_5_1_1_account_deletion(tmp_path, monkeypatch):
    store_file = tmp_path / "commercial_accounts.json"
    monkeypatch.setattr(_commercial, "LOCAL_STORE_PATH", store_file)

    with pytest.raises(ValueError, match="email"):
        _commercial.handle_commercial_action({"action": "subscribe", "email": "not-an-email"})

    sub = _commercial.handle_commercial_action({
        "action": "subscribe",
        "email": "VP.Fleet@Lufthansa.com",
        "role": "network_fleet",
        "home_carrier": "Lufthansa Group",
        "region": "Europe",
    })
    assert sub["ok"] is True
    assert sub["entitlement"]["plan"] == "early_access_pro"
    token = sub["account_token"]

    synced = _commercial.handle_commercial_action({
        "action": "sync_profile",
        "email": "vp.fleet@lufthansa.com",
        "account_token": token,
        "watchlist": ["Lufthansa", "A350", "PW1100G"],
        "saved_ids": ["story-1", "story-2"],
    })
    assert synced["ok"] is True
    assert synced["profile"]["home_carrier"] == "Lufthansa Group"
    assert synced["profile"]["watchlist"] == ["Lufthansa", "A350", "PW1100G"]

    # Forged token must not delete server records
    forged = _commercial.handle_commercial_action({
        "action": "delete_account",
        "email": "vp.fleet@lufthansa.com",
        "account_token": "usr_fake.invalid",
    })
    assert forged["server_records_erased"] is False

    # Valid token permanently deletes subscriber & profile records
    erased = _commercial.handle_commercial_action({
        "action": "delete_account",
        "email": "vp.fleet@lufthansa.com",
        "account_token": token,
    })
    assert erased["ok"] is True
    assert erased["server_records_erased"] is True
    saved_disk = json.loads(store_file.read_text(encoding="utf-8"))
    assert saved_disk["subscribers"] == {}
    assert saved_disk["profiles"] == {}


def test_legal_routes_cors_options_and_post_endpoint_work_in_index_handler(tmp_path, monkeypatch):
    monkeypatch.setattr(_commercial, "LOCAL_STORE_PATH", tmp_path / "accounts.json")

    priv = _invoke_index_handler("GET", "/privacy")
    assert priv["status"] == 200
    assert b"Privacy Policy" in priv["body"]
    assert b"Guideline 5.1.1(v)" in priv["body"]

    terms = _invoke_index_handler("GET", "/terms")
    assert terms["status"] == 200
    assert b"Terms of Use" in terms["body"]
    assert b"NOTAM" in terms["body"]

    opt = _invoke_index_handler("OPTIONS", "/api/briefing")
    assert opt["status"] == 204
    assert opt["headers"].get("Access-Control-Allow-Origin") == "*"
    assert "POST" in opt["headers"].get("Access-Control-Allow-Methods", "")

    payload = json.dumps({"action": "subscribe", "email": "exec@emirates.com", "role": "airline_exec"}).encode("utf-8")
    post_res = _invoke_index_handler("POST", "/api/briefing", body_bytes=payload)
    assert post_res["status"] == 200
    body = json.loads(post_res["body"].decode("utf-8"))
    assert body["ok"] is True and body["email"] == "exec@emirates.com"


def test_global_neutral_fleet_calendar_capacitor_and_ui_contracts():
    fw = fleet_watch.load_fleet_watch()
    assert fw["total_programs"] >= 6
    for prog in fw["programs"]:
        assert prog.get("severity_badge_en")
        assert prog.get("operator_exposure_en")
        assert prog.get("timeline_horizon_en")
        assert prog.get("source_reference_en")

    from datetime import date
    cal = earnings_calendar.load_calendar(now=date(2026, 11, 20))
    entities_en = {e["entity_en"] for e in cal["events"]}
    assert {"Emirates Group", "Singapore Airlines Group", "IndiGo (InterGlobe Aviation)", "Turkish Airlines"}.issubset(entities_en)

    cap_cfg = json.loads((PROJECT_DIR / "capacitor.config.json").read_text(encoding="utf-8"))
    assert cap_cfg["appId"] == "com.aviationbriefing.executive"
    assert cap_cfg["webDir"] == "public"

    html = (PUBLIC_DIR / "index.html").read_text(encoding="utf-8")
    for required in (
        'id="account-dialog"',
        "Delete Account &amp; Erase All Data",
        "Operator & Fleet Exposure:",
        'href="/privacy"',
        'href="/terms"',
        "data-cal-ics",
        "function downloadCalendarIcs",
        "Operational Dispatch Notice:",
    ):
        assert required in html, f"Missing commercial GTM UI element: {required}"
    assert "THY & Pegasus Operational Impact:" not in html
    assert "THY & Pegasus (TR)" not in html

    checker = NestedButtonChecker()
    checker.feed(html)
    assert not checker.nested_found
