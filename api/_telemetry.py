"""Cookie-free audience estimates, campaign events and subscriber storage.

No raw IP or user-agent is stored. Daily visits and longer-term estimates
use separate keys so historical daily hashes are never counted as people.
"""
from datetime import date, datetime, timedelta, timezone
from html import escape
import hashlib
import hmac
import json
import os
import re
import secrets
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
CHANNELS = ("linkedin", "x_twitter", "instagram", "whatsapp", "telegram", "reddit", "facebook",
            "google", "newsletter", "producthunt", "university", "partner", "direct", "other")
MEDIA = ("social", "qr", "email", "referral", "organic", "direct")
CAMPAIGN_DAYS = 14
# Whole domains only: "reddit.com" also contains the text "t.co".
REFERRER_DOMAINS = {
    "linkedin": ("linkedin.com", "lnkd.in"), "x_twitter": ("x.com", "t.co", "twitter.com"),
    "whatsapp": ("whatsapp.com", "wa.me"),
    "instagram": ("instagram.com",), "telegram": ("t.me", "telegram.org"),
    "facebook": ("facebook.com", "fb.me"), "reddit": ("reddit.com",), "producthunt": ("producthunt.com",),
}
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
    for prefix in ("KV_REST_API_", "UPSTASH_REDIS_REST_"):
        url, token = _env(prefix + "URL"), _env(prefix + "TOKEN")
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
    try:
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
        with urllib.request.urlopen(req, timeout=KV_TIMEOUT_SECONDS) as resp:
            rows = json.loads(resp.read().decode("utf-8"))
        if not isinstance(rows, list) or len(rows) != len(commands):
            return None
        # Upstash can return HTTP 200 with a command error. Never replay a partial
        # pipeline: some HINCRBY commands may already have completed.
        if any(not isinstance(row, dict) or "error" in row or "result" not in row for row in rows):
            return None
        return [row["result"] for row in rows]
    except (ValueError, OSError):
        return None


def _empty_local_state():
    return {
        "totals": {},
        "daily_views": {},
        "daily_events": {},
        "daily_uv": {},
        "readers_v2": [],
        "channel_uv": {},
        "campaigns": {},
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
    if re.search(r"(^|\.)google\.[a-z]{2,3}(\.[a-z]{2})?$", host):
        return "google"
    for source, domains in REFERRER_DOMAINS.items():
        if any(host == domain or host.endswith("." + domain) for domain in domains):
            return source
    return host[:40]


def attribution(params, headers=None):
    """Only retain channel codes and ordinary campaign slugs. Never save referring URLs."""
    def field(key):
        value = (params or {}).get(key, "")
        if isinstance(value, list):
            value = value[0] if value else ""
        return str(value).strip().lower()

    source = field("utm_source") or field("ref_source") or _extract_referrer_host(_extract_header(headers, "Referer"))
    source = {"twitter": "x_twitter", "x": "x_twitter", "email": "newsletter"}.get(source, source)
    source = source if source in CHANNELS else "other"
    campaign = field("utm_campaign")
    medium = field("utm_medium")
    if medium not in MEDIA:
        medium = "direct" if source == "direct" else "referral"
    return source, medium, campaign if re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", campaign) else "untracked"


def _metric(day, tags, event):
    field = "|".join((*tags, event))
    key = "aerobrief:marketing:" + day
    return field, [["HINCRBY", key, field, 1], ["EXPIRE", key, (CAMPAIGN_DAYS + 1) * 86400]]


def _local_metric(state, day, field):
    history = state["campaigns"]
    counts = history.setdefault(day, {})
    counts[field] = counts.get(field, 0) + 1
    for old in sorted(history)[:-CAMPAIGN_DAYS]:
        del history[old]


def _campaign_rows(daily):
    rows = {}
    for day, metrics in daily.items():
        for field, value in metrics.items():
            source, medium, name, event = field.split("|")
            row = rows.setdefault((day, source, medium, name),
                                  dict(day=day, source=source, medium=medium, campaign=name))
            row[event] = int(value)
    return list(rows.values())


def record_visit(headers=None, day_override=None, params=None):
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
    tags = attribution(params, headers)
    ref_bucket = tags[0]
    field, metrics = _metric(day_str, tags, "views")
    reader = _visitor_hash("reader-v2", real_ip, ua)
    v_hash = _visitor_hash(day_str, real_ip, ua)

    kv_res = _kv_pipeline([
        ["HINCRBY", "aerobrief:totals", "pageviews", 1],
        ["HINCRBY", "aerobrief:daily_views", day_str, 1],
        ["PFADD", f"aerobrief:uv:{day_str}", v_hash],
        ["PFADD", "aerobrief:readers:v2", reader],
        ["PFADD", "aerobrief:channel:" + ref_bucket, reader],
        *metrics,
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
    _local_metric(state, day_str, field)
    audience = set(state["channel_uv"].get(ref_bucket, []))
    audience.add(reader)
    state["channel_uv"][ref_bucket] = sorted(audience)[-20000:]
    all_set = set(state["readers_v2"])
    all_set.add(reader)
    state["readers_v2"] = sorted(all_set)[-20000:]
    state["platforms"][platform] = int(state["platforms"].get(platform) or 0) + 1
    state["countries"][country] = int(state["countries"].get(country) or 0) + 1
    state["referrers"][ref_bucket] = int(state["referrers"].get(ref_bucket) or 0) + 1
    _write_local_state(state)
    return True


def record_client_event(event_name, headers=None, day_override=None, params=None):
    """Record an explicit in-app engagement event (pwa_install, standalone_open, offline_download, qr_share, story_open)."""
    clean_event = str(event_name or "").strip().lower()
    if clean_event not in ALLOWED_EVENTS:
        raise ValueError(f"Unsupported telemetry event: {clean_event or 'empty'}")

    day_str = day_override or _today_utc()
    field, metrics = _metric(day_str, attribution(params, headers), clean_event)
    kv_res = _kv_pipeline([
        *metrics,
        ["HINCRBY", "aerobrief:totals", clean_event, 1],
        ["HINCRBY", f"aerobrief:events:{day_str}", clean_event, 1],
    ])
    if kv_res is None:
        state = _read_local_state()
        _local_metric(state, day_str, field)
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


def persist_subscriber(uid, record, notify=True, opener=None, params=None):
    """Persist subscriber record to Vercel KV / Upstash Redis (and local fallback) + alert owner via Telegram."""
    kv_ok = _kv_pipeline([["HSET", "aerobrief:subscribers", uid, json.dumps(record, ensure_ascii=False)]])
    if kv_ok is None:
        state = _read_local_state()
        notify = notify and uid not in state["subscribers"]
        state["subscribers"][uid] = record
        _write_local_state(state)

    else:
        notify = kv_ok == [1]  # HSET returns 0 for an existing subscription, even on a cold start.
    if notify:
        day = _today_utc()
        field, commands = _metric(day, attribution(params), "signups")
        if _kv_pipeline(commands) is None:
            state = _read_local_state()
            _local_metric(state, day, field)
            _write_local_state(state)
        notify_owner_telegram("✈️ <b>New Briefing Subscriber!</b> Open Owner Analytics for details.", opener=opener)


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
    if isinstance(flat_list, dict):
        return flat_list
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


def _check_counter_storage(pageviews, daily, sources, readers):
    """Check write access separately so a failed probe never hides readable totals."""
    probe = "aerobrief:probe:" + secrets.token_hex(12)
    result = _kv_pipeline([
        ["SET", probe, "ok", "EX", 30],
        ["GET", probe],
        ["TTL", "aerobrief:totals"],
        ["TTL", "aerobrief:daily_views"],
        ["TTL", "aerobrief:readers:v2"],
    ])
    if not result or result[:2] != ["OK", "ok"]:
        status = "probe_failed"
    elif not any((pageviews, daily, sources, readers)) and result[2:] in ([-2, -2, -2], [-1, -2, -2]):
        status = "awaiting_views"
    elif any(ttl != -1 for ttl in result[2:]):
        status = "check_expiry"
    elif pageviews != daily or pageviews != sources or (pageviews and not readers):
        status = "check_counts"
    else:
        status = "verified"
    return {"status": status, "daily_sum": daily, "source_sum": sources}


def get_admin_dashboard_data(today_date=None):
    """Aggregate 14-day traffic, PWA installs, offline downloads, countries, platforms, and subscriber list."""
    anchor = today_date or datetime.now(timezone.utc).date()
    days = [(anchor - timedelta(days=offset)).isoformat() for offset in range(LOOKBACK_DAYS - 1, -1, -1)]
    today_str = days[-1]
    tg_configured = bool(_env("TELEGRAM_BOT_TOKEN") and (_env("ADMIN_TELEGRAM_CHAT_ID") or _env("TELEGRAM_CHAT_ID")))

    configured = is_kv_configured()
    if configured:
        cmds = [
            ["HGETALL", "aerobrief:totals"],
            ["HGETALL", "aerobrief:daily_views"],
            ["PFCOUNT", "aerobrief:readers:v2"],
            ["HGETALL", "aerobrief:platforms"],
            ["HGETALL", "aerobrief:countries"],
            ["HGETALL", "aerobrief:referrers"],
            ["HGETALL", "aerobrief:subscribers"],
        ]
        for d in days:
            cmds.append(["PFCOUNT", f"aerobrief:uv:{d}"])
        start = len(cmds)
        cmds.extend([["HGETALL", "aerobrief:marketing:" + day] for day in days])
        cmds.extend([["PFCOUNT", "aerobrief:channel:" + key] for key in CHANNELS])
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

            campaigns = {day: _parse_kv_hash(kv_res[start+i]) for i, day in enumerate(days)}
            readers = {key: int(kv_res[start+len(days)+i] or 0) for i, key in enumerate(CHANNELS)}
            subscribers = []
            for raw_json in subs_map.values():
                try:
                    obj = json.loads(raw_json)
                    if isinstance(obj, dict):
                        subscribers.append(obj)
                except (TypeError, json.JSONDecodeError):
                    continue
            subscribers.sort(key=lambda s: str(s.get("subscribed_at") or ""), reverse=True)
            check = _check_counter_storage(totals_raw.get("pageviews", 0), sum(views_map.values()),
                                           sum(referrers.values()), all_uv)
            return _format_dashboard_payload(
                storage_mode="vercel_kv_upstash",
                persistent=check["status"] in ("verified", "awaiting_views"),
                storage_check=check,
                tg_configured=tg_configured,
                days=days,
                today_str=today_str,
                totals=totals_raw,
                views_map=views_map,
                uv_by_day=uv_by_day,
                all_uv=all_uv, campaigns=campaigns, readers=readers,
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
        persistent=not is_cloud and not configured,
        storage_check={"status": "read_failed" if configured else "unconfigured" if is_cloud else "local"},
        tg_configured=tg_configured,
        days=days,
        today_str=today_str,
        totals={k: int(v) for k, v in (state.get("totals") or {}).items()},
        views_map={k: int(v) for k, v in (state.get("daily_views") or {}).items()},
        uv_by_day=uv_by_day,
        all_uv=len(state["readers_v2"]),
        campaigns={d: state["campaigns"].get(d, {}) for d in days},
        readers={key: len(ids) for key, ids in state["channel_uv"].items()},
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
    storage_check,
    tg_configured,
    days,
    today_str,
    totals,
    views_map,
    uv_by_day,
    all_uv, campaigns, readers,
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
            **storage_check,
            "mode": storage_mode,
            "persistent": persistent,
            "telegram_alerts_active": tg_configured,
        },
        "kpis": {
            "unique_today": int(uv_by_day.get(today_str) or 0),
            "pageviews_today": int(views_map.get(today_str) or 0),
            "unique_7d_sum": uv_7d,
            "pageviews_7d": pv_7d,
            "unique_all_time": int(all_uv),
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
        "subscribers": subscribers,
        "campaigns": _campaign_rows(campaigns),
        "channel_readers": readers,
    }


def marketing_plan(payload):
    """Authenticated editor only. One hash field per draft avoids overwriting other days."""
    if not is_kv_configured():
        return {"ok": True, "mode": "device"}
    key = "aerobrief:marketing-planner:v1"
    op = payload.get("operation", "list")
    commands = []
    if op != "list":
        item = payload.get("item")
        if not isinstance(item, dict) or not re.fullmatch(r"[a-z0-9-]{8,50}", str(item.get("id", ""))):
            raise ValueError("Invalid plan ID")
        if op == "delete":
            commands.append(["HDEL", key, item["id"]])
        elif op == "save":
            allowed = {"id", "when", "channel", "campaign", "title", "text", "status", "language",
                       "story", "publisher", "photo", "format", "kind", "medium", "date"}
            if set(item) - allowed or any(not isinstance(v, str) for v in item.values()):
                raise ValueError("Invalid plan fields")
            datetime.fromisoformat(item.get("when", ""))
            if item.get("channel") not in CHANNELS or item.get("status") not in ("draft", "planned", "done"):
                raise ValueError("Invalid channel or status")
            commands.append(["HSET", key, item["id"], json.dumps(item, ensure_ascii=False)])
        else:
            raise ValueError("Invalid operation")
    result = _kv_pipeline(commands + [["HGETALL", key]])
    if not result or any(row is None for row in result):
        raise ValueError("Planner storage unavailable. Please retry.")
    return {"ok": True, "mode": "shared", "items": [json.loads(raw) for raw in _parse_kv_hash(result[-1]).values()]}
