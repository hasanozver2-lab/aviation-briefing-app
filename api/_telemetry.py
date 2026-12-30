"""Privacy-first Telemetry, Persistent KV Store & Encrypted Admin Analytics (_telemetry.py).

Tracks anonymous aggregate metrics (cookie-free, zero raw IP storage, Apple ATT & GDPR safe):
- Daily & all-time unique visitors (salted daily SHA-256 hash) and pageviews
- Installed PWA opens (`standalone_open`) and `pwa_install` prompts
- Offline flight edition downloads (`offline_download`), QR shares (`qr_share`), story reads (`story_open`)
- Country (`X-Vercel-IP-Country`) and device platform (`ios`, `android`, `desktop`) breakdown
- Persistent newsletter subscribers & profiles (stored in Upstash Redis / Vercel KV when configured,
  with graceful local JSON fallback) + instant Telegram notification on new subscribers.
"""

from datetime import date, datetime, timedelta, timezone
from html import escape
import hashlib
import hmac
import json
import os
from pathlib import Path
import urllib.error
import urllib.request

BASE_DIR = Path(__file__).resolve().parent.parent
ROOT_ENV_PATH = BASE_DIR.parent / ".env"

ALLOWED_EVENTS = {
    "pwa_install",
    "standalone_open",
    "offline_download",
    "qr_share",
    "story_open",
}

KV_TIMEOUT_SECONDS = 3
TELEGRAM_TIMEOUT_SECONDS = 6
LOOKBACK_DAYS = 14
MAX_RECENT_SUBSCRIBERS = 200
TELEGRAM_API_BASE = "https://api.telegram.org"


def _load_root_env():
    values = {}
    if not ROOT_ENV_PATH.is_file():
        return values
    try:
        for raw_line in ROOT_ENV_PATH.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                values[k.strip()] = v.strip()
    except OSError:
        pass
    return values


_FALLBACK_ENV = _load_root_env()


def _env(name):
    return (os.environ.get(name) or _FALLBACK_ENV.get(name) or "").strip()


def _local_store_path():
    override = os.environ.get("AEROBRIEF_TELEMETRY_PATH", "").strip()
    if override:
        return Path(override)
    if os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        return Path("/tmp") / "aerobrief_telemetry.json"
    return BASE_DIR / ".tmp" / "aerobrief_telemetry.json"


def kv_credentials():
    """Return (rest_url, rest_token) when Vercel KV or Upstash Redis is configured."""
    url = _env("KV_REST_API_URL") or _env("UPSTASH_REDIS_REST_URL")
    token = _env("KV_REST_API_TOKEN") or _env("UPSTASH_REDIS_REST_TOKEN")
    if url and token:
        return url.rstrip("/"), token
    return "", ""


def is_kv_configured():
    url, token = kv_credentials()
    return bool(url and token)


def _kv_pipeline(commands):
    """Execute a list of Redis commands via Upstash REST /pipeline; returns list of result values or None."""
    url, token = kv_credentials()
    if not url or not token or not commands:
        return None
    req = urllib.request.Request(
        f"{url}/pipeline",
        data=json.dumps(commands).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=KV_TIMEOUT_SECONDS) as resp:
            rows = json.loads(resp.read().decode("utf-8"))
        if not isinstance(rows, list):
            return None
        return [row.get("result") if isinstance(row, dict) else None for row in rows]
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError, OSError):
        return None


def _empty_local_state():
    return {
        "totals": {},
        "daily_views": {},
        "daily_events": {},
        "daily_uv": {},
        "all_uv": [],
        "platforms": {},
        "countries": {},
        "referrers": {},
        "subscribers": {},
        "profiles": {},
    }


def _read_local_state():
    path = _local_store_path()
    if not path.is_file():
        return _empty_local_state()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            base = _empty_local_state()
            base.update(data)
            return base
    except (OSError, json.JSONDecodeError):
        pass
    return _empty_local_state()


def _write_local_state(data):
    path = _local_store_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def _today_utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _visitor_hash(day_str, ip_addr, user_agent):
    salt = _env("ACCOUNT_SIGNING_SECRET") or _env("ADMIN_STATS_KEY") or "aerobrief-anon-uv-salt"
    raw = f"{day_str}|{ip_addr}|{user_agent[:120]}|{salt}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _detect_platform(user_agent):
    ua = (user_agent or "").lower()
    if "iphone" in ua or "ipad" in ua or "ipod" in ua:
        return "ios"
    if "android" in ua:
        return "android"
    return "desktop"


def _extract_header(headers, name):
    if not headers:
        return ""
    if hasattr(headers, "get"):
        val = headers.get(name)
        if val:
            return str(val).strip()
        lower_map = {str(k).lower(): str(v) for k, v in headers.items()}
        return lower_map.get(name.lower(), "").strip()
    return ""


def _extract_referrer_host(referer):
    if not referer:
        return "direct"
    try:
        from urllib.parse import urlparse
        host = (urlparse(referer).hostname or "").lower()
    except ValueError:
        return "direct"
    if not host or "vercel.app" in host or host in {"localhost", "127.0.0.1"}:
        return "direct"
    if "linkedin" in host or "lnkd.in" in host:
        return "linkedin"
    if "t.co" in host or "twitter" in host or "x.com" in host:
        return "x_twitter"
    if "google" in host:
        return "google"
    if "whatsapp" in host:
        return "whatsapp"
    return host[:40]


def record_visit(headers=None, day_override=None):
    """Record an anonymous page load (unique daily visitor + platform + country + referrer)."""
    day_str = day_override or _today_utc()
    xff = _extract_header(headers, "X-Forwarded-For").split(",")[0].strip()
    real_ip = xff or _extract_header(headers, "X-Real-IP") or "0.0.0.0"
    ua = _extract_header(headers, "User-Agent")
    # Skip obvious automated health probes / bots
    ua_low = ua.lower()
    if any(bot in ua_low for bot in ("bot", "spider", "crawler", "github-actions", "vercel-screenshot")):
        return False

    country = (_extract_header(headers, "X-Vercel-IP-Country") or _extract_header(headers, "CF-IPCountry") or "UN")[:2].upper()
    platform = _detect_platform(ua)
    ref_bucket = _extract_referrer_host(_extract_header(headers, "Referer"))
    v_hash = _visitor_hash(day_str, real_ip, ua)

    kv_res = _kv_pipeline([
        ["HINCRBY", "aerobrief:totals", "pageviews", 1],
        ["HINCRBY", "aerobrief:daily_views", day_str, 1],
        ["PFADD", f"aerobrief:uv:{day_str}", v_hash],
        ["PFADD", "aerobrief:uv:all", v_hash],
        ["HINCRBY", "aerobrief:platforms", platform, 1],
        ["HINCRBY", "aerobrief:countries", country, 1],
        ["HINCRBY", "aerobrief:referrers", ref_bucket, 1],
    ])
    if kv_res is not None:
        return True

    state = _read_local_state()
    state["totals"]["pageviews"] = int(state["totals"].get("pageviews") or 0) + 1
    state["daily_views"][day_str] = int(state["daily_views"].get(day_str) or 0) + 1
    day_list = set(state["daily_uv"].get(day_str) or [])
    day_list.add(v_hash)
    state["daily_uv"][day_str] = sorted(day_list)[-5000:]
    all_set = set(state.get("all_uv") or [])
    all_set.add(v_hash)
    state["all_uv"] = sorted(all_set)[-20000:]
    state["platforms"][platform] = int(state["platforms"].get(platform) or 0) + 1
    state["countries"][country] = int(state["countries"].get(country) or 0) + 1
    state["referrers"][ref_bucket] = int(state["referrers"].get(ref_bucket) or 0) + 1
    _write_local_state(state)
    return True


def record_client_event(event_name, headers=None, day_override=None):
    """Record an explicit in-app engagement event (pwa_install, standalone_open, offline_download, qr_share, story_open)."""
    clean_event = str(event_name or "").strip().lower()
    if clean_event not in ALLOWED_EVENTS:
        raise ValueError(f"Unsupported telemetry event: {clean_event or 'empty'}")

    day_str = day_override or _today_utc()
    kv_res = _kv_pipeline([
        ["HINCRBY", "aerobrief:totals", clean_event, 1],
        ["HINCRBY", f"aerobrief:events:{day_str}", clean_event, 1],
    ])
    if kv_res is None:
        state = _read_local_state()
        state["totals"][clean_event] = int(state["totals"].get(clean_event) or 0) + 1
        day_ev = state["daily_events"].setdefault(day_str, {})
        day_ev[clean_event] = int(day_ev.get(clean_event) or 0) + 1
        _write_local_state(state)

    if clean_event == "pwa_install":
        ua = _extract_header(headers, "User-Agent")
        country = (_extract_header(headers, "X-Vercel-IP-Country") or "")[:2].upper()
        notify_owner_telegram(
            f"📲 <b>New PWA App Install</b>\nPlatform: <code>{escape(_detect_platform(ua))}</code>"
            + (f" · Country: <code>{escape(country)}</code>" if country else "")
        )
    return {"ok": True, "event": clean_event}


def notify_owner_telegram(html_message, opener=None):
    """Send an instant Telegram notification to the app owner if TELEGRAM_BOT_TOKEN & chat ID are set."""
    bot_token = _env("TELEGRAM_BOT_TOKEN")
    chat_id = _env("ADMIN_TELEGRAM_CHAT_ID") or _env("TELEGRAM_CHAT_ID")
    if not bot_token or not chat_id:
        return {"sent": False, "reason": "telegram_unconfigured"}

    payload = json.dumps({
        "chat_id": chat_id,
        "text": html_message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{TELEGRAM_API_BASE}/bot{bot_token}/sendMessage",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    open_fn = opener or urllib.request.urlopen
    try:
        with open_fn(req, timeout=TELEGRAM_TIMEOUT_SECONDS) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        return {"sent": bool(body.get("ok"))}
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError, OSError):
        return {"sent": False, "reason": "network_error"}


def persist_subscriber(uid, record, notify=True, opener=None):
    """Persist subscriber record to Vercel KV / Upstash Redis (and local fallback) + alert owner via Telegram."""
    kv_ok = _kv_pipeline([["HSET", "aerobrief:subscribers", uid, json.dumps(record, ensure_ascii=False)]])
    if kv_ok is None:
        state = _read_local_state()
        state["subscribers"][uid] = record
        _write_local_state(state)

    if notify:
        email = escape(str(record.get("email") or ""))
        role = escape(str(record.get("role_label") or record.get("role") or "Executive"))
        carrier = escape(str(record.get("home_carrier") or "Global"))
        notify_owner_telegram(
            f"🎉 <b>New Briefing Subscriber!</b>\n"
            f"• Email: <code>{email}</code>\n"
            f"• Role: <b>{role}</b>\n"
            f"• Lens: <b>{carrier}</b>",
            opener=opener,
        )


def persist_profile(uid, profile):
    kv_ok = _kv_pipeline([["HSET", "aerobrief:profiles", uid, json.dumps(profile, ensure_ascii=False)]])
    if kv_ok is None:
        state = _read_local_state()
        state["profiles"][uid] = profile
        _write_local_state(state)


def read_persisted_profile(uid):
    res = _kv_pipeline([
        ["HGET", "aerobrief:profiles", uid],
        ["HGET", "aerobrief:subscribers", uid],
    ])
    if res is not None:
        for raw in res:
            if isinstance(raw, str) and raw:
                try:
                    return json.loads(raw)
                except json.JSONDecodeError:
                    continue
        return {}
    state = _read_local_state()
    return state["profiles"].get(uid) or state["subscribers"].get(uid) or {}


def erase_persisted_account(uid):
    """Permanently delete subscriber and profile records from KV and local storage (Apple Guideline 5.1.1(v))."""
    removed_kv = False
    res = _kv_pipeline([
        ["HDEL", "aerobrief:subscribers", uid],
        ["HDEL", "aerobrief:profiles", uid],
    ])
    if res is not None:
        removed_kv = any(bool(r) for r in res)

    state = _read_local_state()
    r1 = state["subscribers"].pop(uid, None) is not None
    r2 = state["profiles"].pop(uid, None) is not None
    if r1 or r2:
        _write_local_state(state)
    return removed_kv or r1 or r2


def _parse_kv_hash(flat_list):
    if not isinstance(flat_list, list):
        return {}
    out = {}
    for idx in range(0, len(flat_list) - 1, 2):
        out[str(flat_list[idx])] = flat_list[idx + 1]
    return out


def configured_admin_secret():
    return _env("ADMIN_STATS_KEY") or _env("ADMIN_PASSWORD") or _env("REFRESH_SECRET")


def verify_admin_access(provided_key):
    """Verify admin password using constant-time HMAC comparison. Never allows blank keys in production."""
    secret = configured_admin_secret()
    is_cloud = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))
    if not secret:
        if is_cloud:
            raise PermissionError(
                "ADMIN_STATS_KEY is not configured yet. Add ADMIN_STATS_KEY in Vercel Project Settings -> Environment Variables."
            )
        # Local development convenience key when no .env key is defined
        secret = "local-dev"
    candidate = str(provided_key or "").strip()
    if not candidate or not hmac.compare_digest(candidate.encode("utf-8"), secret.encode("utf-8")):
        raise PermissionError("Invalid admin key.")
    return True


def get_admin_dashboard_data(today_date=None):
    """Aggregate 14-day traffic, PWA installs, offline downloads, countries, platforms, and subscriber list."""
    anchor = today_date or datetime.now(timezone.utc).date()
    days = [(anchor - timedelta(days=offset)).isoformat() for offset in range(LOOKBACK_DAYS - 1, -1, -1)]
    today_str = days[-1]
    tg_configured = bool(_env("TELEGRAM_BOT_TOKEN") and (_env("ADMIN_TELEGRAM_CHAT_ID") or _env("TELEGRAM_CHAT_ID")))

    if is_kv_configured():
        cmds = [
            ["HGETALL", "aerobrief:totals"],
            ["HGETALL", "aerobrief:daily_views"],
            ["PFCOUNT", "aerobrief:uv:all"],
            ["HGETALL", "aerobrief:platforms"],
            ["HGETALL", "aerobrief:countries"],
            ["HGETALL", "aerobrief:referrers"],
            ["HGETALL", "aerobrief:subscribers"],
        ]
        for d in days:
            cmds.append(["PFCOUNT", f"aerobrief:uv:{d}"])
        kv_res = _kv_pipeline(cmds)
        if kv_res is not None:
            totals_raw = {k: int(v) for k, v in _parse_kv_hash(kv_res[0]).items() if str(v).lstrip("-").isdigit()}
            views_map = {k: int(v) for k, v in _parse_kv_hash(kv_res[1]).items() if str(v).lstrip("-").isdigit()}
            all_uv = int(kv_res[2] or 0)
            platforms = {k: int(v) for k, v in _parse_kv_hash(kv_res[3]).items() if str(v).lstrip("-").isdigit()}
            countries = {k: int(v) for k, v in _parse_kv_hash(kv_res[4]).items() if str(v).lstrip("-").isdigit()}
            referrers = {k: int(v) for k, v in _parse_kv_hash(kv_res[5]).items() if str(v).lstrip("-").isdigit()}
            subs_map = _parse_kv_hash(kv_res[6])
            uv_by_day = {d: int(kv_res[7 + i] or 0) for i, d in enumerate(days)}

            subscribers = []
            for raw_json in subs_map.values():
                try:
                    obj = json.loads(raw_json)
                    if isinstance(obj, dict):
                        subscribers.append(obj)
                except (TypeError, json.JSONDecodeError):
                    continue
            subscribers.sort(key=lambda s: str(s.get("subscribed_at") or ""), reverse=True)
            return _format_dashboard_payload(
                storage_mode="vercel_kv_upstash",
                persistent=True,
                tg_configured=tg_configured,
                days=days,
                today_str=today_str,
                totals=totals_raw,
                views_map=views_map,
                uv_by_day=uv_by_day,
                all_uv=all_uv,
                platforms=platforms,
                countries=countries,
                referrers=referrers,
                subscribers=subscribers,
            )

    state = _read_local_state()
    # Also merge any legacy .tmp/commercial_accounts.json subscribers when using default local store
    merged_subs = dict(state.get("subscribers") or {})
    if not os.environ.get("AEROBRIEF_TELEMETRY_PATH"):
        legacy_path = BASE_DIR / ".tmp" / "commercial_accounts.json"
        if legacy_path.is_file():
            try:
                legacy = json.loads(legacy_path.read_text(encoding="utf-8"))
                for k, v in (legacy.get("subscribers") or {}).items():
                    merged_subs.setdefault(k, v)
            except (OSError, json.JSONDecodeError):
                pass

    uv_by_day = {d: len(state["daily_uv"].get(d) or []) for d in days}
    subscribers = sorted(merged_subs.values(), key=lambda s: str(s.get("subscribed_at") or ""), reverse=True)
    is_cloud = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))
    return _format_dashboard_payload(
        storage_mode="ephemeral_tmp" if is_cloud else "local_json",
        persistent=not is_cloud,
        tg_configured=tg_configured,
        days=days,
        today_str=today_str,
        totals={k: int(v) for k, v in (state.get("totals") or {}).items()},
        views_map={k: int(v) for k, v in (state.get("daily_views") or {}).items()},
        uv_by_day=uv_by_day,
        all_uv=len(state.get("all_uv") or []),
        platforms={k: int(v) for k, v in (state.get("platforms") or {}).items()},
        countries={k: int(v) for k, v in (state.get("countries") or {}).items()},
        referrers={k: int(v) for k, v in (state.get("referrers") or {}).items()},
        subscribers=subscribers,
    )


def _top_pairs(mapping, limit=10):
    items = [(k, int(v)) for k, v in (mapping or {}).items() if int(v) > 0]
    items.sort(key=lambda kv: (-kv[1], kv[0]))
    return [{"key": k, "count": c} for k, c in items[:limit]]


def _format_dashboard_payload(
    *,
    storage_mode,
    persistent,
    tg_configured,
    days,
    today_str,
    totals,
    views_map,
    uv_by_day,
    all_uv,
    platforms,
    countries,
    referrers,
    subscribers,
):
    timeline = [
        {
            "date": d,
            "unique_visitors": int(uv_by_day.get(d) or 0),
            "pageviews": int(views_map.get(d) or 0),
        }
        for d in days
    ]
    uv_7d = sum(row["unique_visitors"] for row in timeline[-7:])
    pv_7d = sum(row["pageviews"] for row in timeline[-7:])
    return {
        "ok": True,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "storage": {
            "mode": storage_mode,
            "persistent": persistent,
            "telegram_alerts_active": tg_configured,
        },
        "kpis": {
            "unique_today": int(uv_by_day.get(today_str) or 0),
            "pageviews_today": int(views_map.get(today_str) or 0),
            "unique_7d_sum": uv_7d,
            "pageviews_7d": pv_7d,
            "unique_all_time": max(int(all_uv), int(uv_by_day.get(today_str) or 0)),
            "pageviews_all_time": int(totals.get("pageviews") or 0),
            "pwa_installs": int(totals.get("pwa_install") or 0),
            "standalone_opens": int(totals.get("standalone_open") or 0),
            "offline_downloads": int(totals.get("offline_download") or 0),
            "qr_shares": int(totals.get("qr_share") or 0),
            "story_opens": int(totals.get("story_open") or 0),
            "subscribers_total": len(subscribers),
        },
        "timeline_14d": timeline,
        "platforms": _top_pairs(platforms, limit=6),
        "countries": _top_pairs(countries, limit=12),
        "referrers": _top_pairs(referrers, limit=10),
        "subscribers": subscribers[:MAX_RECENT_SUBSCRIBERS],
    }
