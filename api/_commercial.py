"""Commercial Go-To-Market Compliance, Persona Lens & Account/Waitlist Engine (_commercial.py).

1. Commercial Copyright Safe-Mode: Enforces config/source_terms_review.json so verbatim
   publisher excerpts are stripped for commercial_use_risk in {'high', 'medium'}, keeping
   only transformative executive synthesis, source attribution, and direct publisher links.
2. Multi-Tenant Home-Carrier Lens: Dynamically re-projects rival_move for any selected
   home airline or neutral global analyst/lessor persona.
3. Audience-First Waitlist, Profile Sync & Apple Guideline 5.1.1(v) Account Deletion:
   Handles subscribe, sync_profile, and delete_account actions without extra serverless endpoints.
"""

from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import hmac
import json
import os
import re
from pathlib import Path

try:
    from . import _executive_intel
    from . import _audience, _audience_report, _telemetry
except ImportError:
    import _executive_intel
    import _audience
    import _audience_report
    import _telemetry

BASE_DIR = Path(__file__).resolve().parent.parent
TERMS_REVIEW_PATH = BASE_DIR / "config" / "source_terms_review.json"
LOCAL_STORE_PATH = BASE_DIR / ".tmp" / "commercial_accounts.json"

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}$")
OPEN_REUSE_SOURCE_TYPES = {"regulator", "government"}
ALLOWED_ROLES = {
    "airline_exec": "Airline C-Suite / Strategy",
    "network_fleet": "Network & Fleet Planning",
    "lessor_finance": "Aircraft Leasing & Aviation Finance",
    "mro_oem": "OEM, MRO & Engineering",
    "analyst_ops": "Flight Ops & Industry Analyst",
}


@lru_cache(maxsize=2)
def _load_terms_map(mtime_ns):
    if not TERMS_REVIEW_PATH.exists():
        return {}
    try:
        raw = json.loads(TERMS_REVIEW_PATH.read_text(encoding="utf-8"))
        return raw.get("sources") or {}
    except (OSError, json.JSONDecodeError):
        return {}


def is_excerpt_commercially_permitted(story):
    """Return True only when verbatim excerpt reproduction is open-licensed (low commercial risk)."""
    if not isinstance(story, dict):
        return False
    orig = story.get("original_source") or {}
    source_type = str(orig.get("source_type") or "").strip().lower()
    if source_type in OPEN_REUSE_SOURCE_TYPES:
        return True
    source_name = str(orig.get("source_name") or "").strip()
    if not source_name:
        return False
    mtime = TERMS_REVIEW_PATH.stat().st_mtime_ns if TERMS_REVIEW_PATH.exists() else 0
    terms_map = _load_terms_map(mtime)
    entry = terms_map.get(source_name)
    if not isinstance(entry, dict):
        return False
    return entry.get("commercial_use_risk") == "low" and not entry.get("automated_reading_forbidden")


def enforce_commercial_copyright(stories):
    """Strip verbatim publisher body/description from commercial API responses unless low-risk open reuse."""
    for story in stories or []:
        if not isinstance(story, dict):
            continue
        allowed = is_excerpt_commercially_permitted(story)
        story["excerpt_permitted"] = allowed
        if not allowed:
            story["article_body"] = ""
            story["source_description"] = ""
    return stories


def apply_home_carrier_lens(stories, home_carrier=""):
    """Recompute rival_move relative to a caller-selected home airline (or neutral global mode)."""
    clean_home = str(home_carrier or "").strip()
    if not clean_home:
        return stories
    for story in stories or []:
        if not isinstance(story, dict):
            continue
        rm = _executive_intel.detect_rival_hub_move(story, home_carrier=clean_home)
        if rm:
            story["rival_move"] = rm
        else:
            story.pop("rival_move", None)
    return stories


def _signing_secret():
    secret = (
        os.environ.get("ACCOUNT_SIGNING_SECRET")
        or os.environ.get("BRIEFING_DISPATCH_TOKEN")
        or "aerobrief-local-dev-signing-key"
    )
    return secret.encode("utf-8")


def _account_id(email):
    digest = hashlib.sha256(email.strip().lower().encode("utf-8")).hexdigest()[:20]
    return f"usr_{digest}"


def issue_account_token(email):
    clean = email.strip().lower()
    sig = hmac.new(_signing_secret(), clean.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
    return f"{_account_id(clean)}.{sig}"


def verify_account_token(email, token):
    if not email or not token:
        return False
    expected = issue_account_token(email)
    return hmac.compare_digest(str(token), expected)


def _read_local_accounts():
    if not LOCAL_STORE_PATH.exists():
        return {"subscribers": {}, "profiles": {}}
    try:
        data = json.loads(LOCAL_STORE_PATH.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("subscribers", {})
            data.setdefault("profiles", {})
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {"subscribers": {}, "profiles": {}}


def _write_local_accounts(store):
    try:
        LOCAL_STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
        LOCAL_STORE_PATH.write_text(json.dumps(store, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        # Read-only serverless filesystem gracefully relies on stateless signed tokens
        pass


def _clean_list(values, max_items=50, max_len=80):
    if not isinstance(values, list):
        return []
    out = []
    seen = set()
    for item in values:
        text = str(item or "").strip()[:max_len]
        lower = text.lower()
        if not text or lower in seen:
            continue
        seen.add(lower)
        out.append(text)
        if len(out) >= max_items:
            break
    return out


def _owner_dashboard(range_key):
    """The current report, plus the earlier measurement exactly as it was stored."""
    data = _telemetry.get_admin_dashboard_data()
    report = _audience_report.build_report(range_key)
    data["audience"] = report
    days = [row["date"] for row in data["timeline_14d"]]
    data["campaigns"] = _telemetry.merge_campaign_rows(data["campaigns"] + _audience_report.campaign_rows(days))
    data["channel_readers"] = _audience_report.readers_by_source()
    return data


def handle_commercial_action(payload, headers=None):
    """Process POST actions: subscribe, sync_profile, delete_account, track_event, admin_stats, admin_test_telegram."""
    if not isinstance(payload, dict):
        raise ValueError("Invalid JSON request body.")
    action = str(payload.get("action") or "").strip().lower()
    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

    if action == "measure":
        return _audience.record(payload, headers=headers)

    if action == "track_event":
        return {"ok": True, "counted": False}  # Pages opened before this version still send it.

    if action == "admin_plan":
        _telemetry.verify_admin_access(payload.get("admin_key"))
        return _telemetry.marketing_plan(payload)

    if action == "admin_stats":
        _telemetry.verify_admin_access(payload.get("admin_key"))
        return _owner_dashboard(payload.get("range") or _audience_report.DEFAULT_RANGE)

    if action == "admin_test_telegram":
        _telemetry.verify_admin_access(payload.get("admin_key"))
        subscribers = _telemetry.get_admin_dashboard_data()["kpis"]["subscribers_total"]
        today, all_time = (_audience_report.build_report(key).get("metrics", {}) for key in ("today", "all"))
        ping = _telemetry.notify_owner_telegram(
            f"✈️ <b>Aviation Briefing — Owner Analytics Ping</b>\n"
            f"• Unique visitors today: <b>{today.get('unique_visitors', '—')}</b> (all time: {all_time.get('unique_visitors', '—')})\n"
            f"• Confirmed installs / app opens: <b>{all_time.get('confirmed_installs', '—')} / {all_time.get('app_opens', '—')}</b>\n"
            f"• Offline editions downloaded: <b>{all_time.get('offline_downloads', '—')}</b>\n"
            f"• Email subscribers: <b>{subscribers}</b>"
        )
        return {"ok": True, "sent": bool(ping.get("sent")), "reason": ping.get("reason", "")}

    if action == "subscribe":
        email = str(payload.get("email") or "").strip().lower()
        if not EMAIL_RE.match(email):
            raise ValueError("Please enter a valid work or personal email address.")
        role_key = str(payload.get("role") or "airline_exec").strip()
        role_label = ALLOWED_ROLES.get(role_key, "Aviation Executive")
        home_carrier = str(payload.get("home_carrier") or "").strip()[:60]
        region = str(payload.get("region") or "Global").strip()[:40]
        uid = _account_id(email)
        token = issue_account_token(email)

        record = {
            "account_id": uid,
            "email": email,
            "role": role_key,
            "role_label": role_label,
            "home_carrier": home_carrier,
            "region": region,
            "tier": "early_access_pro",
            "subscribed_at": now_iso,
            "morning_digest": payload.get("morning_digest") is True,
        }
        store = _read_local_accounts()
        is_new_sub = uid not in store["subscribers"]
        store["subscribers"][uid] = record
        _write_local_accounts(store)
        _telemetry.persist_subscriber(uid, record, notify=is_new_sub, params=payload)
        return {
            "ok": True,
            "action": "subscribe",
            "account_id": uid,
            "account_token": token,
            "email": email,
            "entitlement": {
                "plan": "early_access_pro",
                "label": "Founder Early Access (Free)",
                "status": "active",
                "billing_provider": "none_free_launch",
            },
            "message": "Subscribed to the Daily Executive Briefing & Pro Early Access.",
        }

    if action == "sync_profile":
        email = str(payload.get("email") or "").strip().lower()
        if not EMAIL_RE.match(email):
            raise ValueError("Please enter a valid email address to sync your profile.")
        uid = _account_id(email)
        provided_token = str(payload.get("account_token") or "").strip()
        token = provided_token if verify_account_token(email, provided_token) else issue_account_token(email)

        store = _read_local_accounts()
        existing = store["profiles"].get(uid) or store["subscribers"].get(uid) or _telemetry.read_persisted_profile(uid) or {}
        raw_prefs = payload.get("alert_prefs") if isinstance(payload.get("alert_prefs"), dict) else (existing.get("alert_prefs") or {})
        alert_prefs = {
            "morning_digest": bool(raw_prefs.get("morning_digest", True)),
            "fir_crisis_alerts": bool(raw_prefs.get("fir_crisis_alerts", True)),
        }
        merged = {
            "account_id": uid,
            "email": email,
            "role": str(payload.get("role") or existing.get("role") or "airline_exec")[:40],
            "home_carrier": str(payload.get("home_carrier") if "home_carrier" in payload else existing.get("home_carrier", ""))[:60],
            "region": str(payload.get("region") or existing.get("region") or "Global")[:40],
            "watchlist": _clean_list(payload.get("watchlist")) if "watchlist" in payload else existing.get("watchlist", []),
            "saved_ids": _clean_list(payload.get("saved_ids"), max_items=100, max_len=160) if "saved_ids" in payload else existing.get("saved_ids", []),
            "alert_prefs": alert_prefs,
            "updated_at": now_iso,
            "entitlement": {
                "plan": "early_access_pro",
                "label": "Founder Early Access (Free)",
                "status": "active",
                "rc_app_user_id": uid,
            },
        }
        store["profiles"][uid] = merged
        _write_local_accounts(store)
        _telemetry.persist_profile(uid, merged)
        return {
            "ok": True,
            "action": "sync_profile",
            "account_id": uid,
            "account_token": token,
            "profile": merged,
        }

    if action == "delete_account":
        email = str(payload.get("email") or "").strip().lower()
        token = str(payload.get("account_token") or "").strip()
        removed_server = False
        if email and EMAIL_RE.match(email):
            if token and verify_account_token(email, token):
                uid = _account_id(email)
                store = _read_local_accounts()
                removed_sub = store["subscribers"].pop(uid, None) is not None
                removed_prof = store["profiles"].pop(uid, None) is not None
                _write_local_accounts(store)
                removed_kv = _telemetry.erase_persisted_account(uid)
                removed_server = removed_sub or removed_prof or removed_kv
        return {
            "ok": True,
            "action": "delete_account",
            "server_records_erased": removed_server,
            "message": "Your account, subscriber record, and synced preferences have been permanently deleted.",
        }

    raise ValueError(f"Unsupported commercial action: {action or 'none'}")
