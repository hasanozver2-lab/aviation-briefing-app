"""Audience measurement v3: exact counters without a visitor identifier.

The reader's own device remembers the days of its first and last visit. A message says only how many
days passed since the previous visit day, so unique visitors in any period up to 30 days are a sum:
a device is counted on the first day of the period on which its previous visit lies before the period.
No IP address, user agent or device ID is stored. Counters written before v3 are never read or changed here.
"""
from datetime import date, datetime, timedelta, timezone
import os
import re
import secrets

try:
    from . import _telemetry
except ImportError:
    import _telemetry

KEY_PREFIX = "aerobrief:v3:"
ALL_KEY = KEY_PREFIX + "all"
SEEN_SECONDS = 48 * 3600          # Longer than the 24 hours a device keeps an undelivered message.
MAX_GAP_DAYS = 31                 # Longest report period is 30 days; anything older only means "before it".
MAX_RETENTION_AGE = 34
MAX_SECONDS_PER_MESSAGE = 4 * 3600
CLIENT_EVENTS = {"pwa_install", "offline_download", "qr_share"}
LIVE_VERCEL_HOST = "aviation-briefing-app-drvd.vercel.app"

MESSAGE_ID = re.compile(r"[a-z0-9-]{16,40}")
STORY_ID = re.compile(r"[a-z0-9][a-z0-9_-]{2,63}")
BROWSER = re.compile(r"^(mozilla/5\.0|opera/)", re.I)
# CUBOT is a phone brand. In-app browsers (FBAN, LinkedInApp, Instagram) are people and are not listed.
AUTOMATED = re.compile(
    r"(?<!cu)bot|crawl|spider|slurp|headless|lighthouse|pagespeed|gtmetrix|preview|externalhit|facebookcatalog|"
    r"meta-external|inspectiontool|googleother|apis-google|mediapartners|chatgpt-user|claude-user|perplexity|"
    r"cohere-ai|bytespider|pingdom|uptime|statuscake|site24x7|newrelic|datadog|checkly|monitor|connectivity-check|"
    r"vercel-|github-actions|playwright|puppeteer|selenium|phantomjs|curl|wget|python|httpx|okhttp|axios|postman",
    re.I)

# One command: the whole message is stored or none of it, and a repeated message changes nothing.
# KEYS: message, counters... ARGV: day, seconds to remember the message, then (key number, field, amount)...
WRITE_ONCE_SCRIPT = """
if redis.call('SET', KEYS[1], ARGV[1], 'NX', 'EX', ARGV[2]) then
  for i = 3, #ARGV, 3 do
    redis.call('HINCRBY', KEYS[tonumber(ARGV[i])], ARGV[i + 1], ARGV[i + 2])
  end
  return ARGV[1]
end
return redis.call('GET', KEYS[1])
""".strip()


def excluded_reason(headers):
    """'' for a person on the live site, otherwise why the request is not audience."""
    if not _is_live_site(headers):
        return "not_live"
    user_agent = _telemetry._extract_header(headers, "User-Agent")
    is_person = BROWSER.search(user_agent) and not AUTOMATED.search(user_agent)
    return "" if is_person else "bot"


def _is_live_site(headers):
    """Preview deployments can share the live Redis database, so they must not write to it."""
    if not os.environ.get("VERCEL"):
        return True
    environment = os.environ.get("VERCEL_ENV", "").strip()
    if environment:
        return environment == "production"
    host = _telemetry._extract_header(headers, "Host").split(":")[0].lower()
    return not host.endswith(".vercel.app") or host == LIVE_VERCEL_HOST


def _day(value):
    try:
        return date.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def _gap_bucket(previous, today):
    """'new', the number of days since the previous visit day, or None when today was already counted."""
    if previous is None:
        return "new"
    gap = (today - previous).days
    return min(gap, MAX_GAP_DAYS) if gap > 0 else None


def _seconds(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("Invalid duration.")
    return max(0, min(int(value), MAX_SECONDS_PER_MESSAGE))


def _visit_fields(payload, today, dimensions):
    fields = []
    previous, first = _day(payload.get("prev")), _day(payload.get("first"))
    gap = _gap_bucket(previous, today)
    if gap is not None:
        fields += [f"u|{gap}", *(f"u|{dimension}|{gap}" for dimension in dimensions)]
    if gap not in (None, "new") and first and first <= previous:
        if first == previous:
            fields.append("back")     # Second visit day: happens once per device, so it counts returning devices.
        age, previous_age = (today - first).days, (previous - first).days
        if age <= MAX_RETENTION_AGE:
            fields.append(f"ret|{age}|{int(age // 7 > previous_age // 7)}")
    return fields


def _counts(payload, headers, today):
    """Translate one validated message into {day: {field: amount}}."""
    platform = _telemetry._detect_platform(_telemetry._extract_header(headers, "User-Agent"))
    if platform == "desktop" and payload.get("mac_touch") is True:
        platform = "ios"
    country = _telemetry._extract_header(headers, "X-Vercel-IP-Country").upper()
    country = country if re.fullmatch(r"[A-Z]{2}", country) else "UN"
    source, medium, campaign_name = _telemetry.attribution(payload)
    campaign = f"c|{source}|{medium}|{campaign_name}|"
    dimensions = (f"country|{country}", f"platform|{platform}", f"source|{source}")

    fields = []
    if payload.get("view") is True:
        fields += ["pv", *(f"pv|{dimension}" for dimension in dimensions), campaign + "views"]
    if payload.get("no_storage") is True:
        fields.append("no_storage")
    elif payload.get("visit") is True:
        fields += _visit_fields(payload, today, dimensions)
        app_gap = _gap_bucket(_day(payload.get("app_prev")), today) if payload.get("app") is True else None
        if app_gap is not None:
            fields.append(f"app|{platform}|{app_gap}")
    if payload.get("launch") is True:
        fields += ["launch", f"launch|platform|{platform}", campaign + "standalone_open"]
    event = payload.get("event")
    if event:
        if event not in CLIENT_EVENTS:
            raise ValueError("Unsupported measurement event.")
        fields += [event, f"{event}|platform|{platform}", campaign + event]

    # A session can cross midnight. Its facts stay together, so no day has more engaged sessions than sessions.
    session_fields = {}
    if payload.get("session") is True:
        session_fields.update({"s": 1, **{f"s|{dimension}": 1 for dimension in dimensions}})
    if payload.get("engaged") is True:
        session_fields["eng"] = 1
    if payload.get("seconds"):
        session_fields["sec"] = _seconds(payload["seconds"])
    for kind in ("story", "read"):
        story = str(payload.get(kind) or "").strip().lower()
        if story:
            session_fields[kind] = 1
            session_fields[f"{kind}|{story if STORY_ID.fullmatch(story) else 'other'}"] = 1
    if "story" in session_fields:
        session_fields[campaign + "story_open"] = 1

    started = _day(payload.get("session_day"))
    session_day = started if started in (today, today - timedelta(days=1)) else today
    counts = {today.isoformat(): {field: 1 for field in fields}}
    counts.setdefault(session_day.isoformat(), {}).update(session_fields)
    return {day: values for day, values in counts.items() if values}


def read_local():
    return {"days": {}, "all": {}, "seen": {}, **(_telemetry._read_local_state().get("v3") or {})}


def _write_local(message_id, today, counts):
    state, v3 = _telemetry._read_local_state(), read_local()
    if message_id in v3["seen"]:
        return v3["seen"][message_id]
    v3["seen"][message_id] = today
    for day, fields in counts.items():
        for bucket in (v3["days"].setdefault(day, {}), v3["all"]):
            for field, amount in fields.items():
                bucket[field] = bucket.get(field, 0) + amount
    state["v3"] = v3
    _telemetry._write_local_state(state)
    return today


def write_command(message_key, today, counts, all_key=ALL_KEY, day_prefix=KEY_PREFIX + "day:", seconds=SEEN_SECONDS):
    keys, changes = [message_key, all_key], []
    for day, fields in counts.items():
        keys.append(day_prefix + day)
        for field, amount in fields.items():
            changes += [len(keys), field, amount, 2, field, amount]
    return ["EVAL", WRITE_ONCE_SCRIPT, len(keys), *keys, today, seconds, *changes]


def _store(message_id, today, counts):
    """Return the day the message was counted on, or '' when it must be sent again."""
    if _telemetry.is_kv_configured():
        result = _telemetry._kv_pipeline([write_command(KEY_PREFIX + "seen:" + message_id, today, counts)])
        return str(result[0]) if result and result[0] else ""
    if os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        return ""  # A server's temporary disk would lose the count; the device keeps the message instead.
    return _write_local(message_id, today, counts)


def record(payload, headers=None, now=None):
    message_id = str(payload.get("id") or "")
    if not MESSAGE_ID.fullmatch(message_id):
        raise ValueError("Invalid message ID.")
    today = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date()
    reason = excluded_reason(headers)
    if reason == "not_live":
        return {"ok": True, "stored": False, "counted": False, "day": today.isoformat(), "excluded": reason}
    if reason:
        stored = _store("excluded-" + secrets.token_hex(12), today.isoformat(), {today.isoformat(): {f"x|{reason}": 1}})
        return {"ok": True, "stored": bool(stored), "counted": False, "day": today.isoformat(), "excluded": reason}
    counts = _counts(payload, headers, today)
    if not counts:
        return {"ok": True, "stored": True, "counted": False, "day": today.isoformat()}
    day = _store(message_id, today.isoformat(), counts)
    if day and payload.get("event") == "pwa_install":
        platform = _telemetry._detect_platform(_telemetry._extract_header(headers, "User-Agent"))
        _telemetry.notify_owner_telegram(f"📲 <b>New app install</b>\nPlatform: <code>{platform}</code>")
    return {"ok": True, "stored": bool(day), "counted": bool(day), "day": day or today.isoformat()}
