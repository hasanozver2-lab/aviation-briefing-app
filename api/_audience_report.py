"""Turn the v3 audience counters into the owner's report. Unknown values are None, never zero."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import os
import secrets

try:
    from . import _audience, _telemetry
except ImportError:
    import _audience
    import _telemetry

RANGES = {"today": 1, "yesterday": 1, "7d": 7, "14d": 14, "30d": 30, "all": None}
DEFAULT_RANGE = "7d"
ALL_TIME_DAYS = 120               # Daily rows shown for "all"; its totals come from the all-time counter.
FIRST_POSSIBLE_DAY = datetime(2026, 12, 31, tzinfo=timezone.utc).date()
START_SEARCH_DAYS = 30            # The counters went live some time in this many days after that date.
DIMENSIONS = ("country", "platform", "source")
PLATFORMS = ("ios", "android", "desktop")
WEEK_ONE_AGES = range(7, 14)
TOP_STORIES = 15
PROBE_SECONDS = 30
ALL_TIME_CHECKS = (("pv", "pageviews"), ("s", "sessions"), ("u|new", "new visitors"), ("story", "story opens"))


def _numbers(raw):
    return {str(key): int(value) for key, value in _telemetry._parse_kv_hash(raw).items()}


def _load(days):
    """Return (all-time fields, {day: fields}), or None when the store cannot be read."""
    if _telemetry.is_kv_configured():
        keys = [_audience.ALL_KEY, *(f"{_audience.KEY_PREFIX}day:{day}" for day in days)]
        rows = _telemetry._kv_pipeline([["HGETALL", key] for key in keys])
        if rows is None:
            return None
        return _numbers(rows[0]), {day: _numbers(row) for day, row in zip(days, rows[1:])}
    if os.environ.get("VERCEL"):
        return None
    local = _audience.read_local()
    return local["all"], {day: local["days"].get(day, {}) for day in days}


def _measurement_start():
    """The first day that has any counter, or None while nothing is stored."""
    days = [(FIRST_POSSIBLE_DAY + timedelta(days=offset)).isoformat() for offset in range(START_SEARCH_DAYS)]
    if _telemetry.is_kv_configured():
        found = _telemetry._kv_pipeline([["EXISTS", f"{_audience.KEY_PREFIX}day:{day}"] for day in days]) or []
    else:
        stored = _audience.read_local()["days"]
        found = [day in stored for day in days]
    return next((day for day, exists in zip(days, found) if exists), None)


def check_writes():
    """Prove on throwaway keys that the live database runs the write script and ignores a repeat."""
    if not _telemetry.is_kv_configured():
        return "unconfigured" if os.environ.get("VERCEL") else "local"
    probe = "aerobrief:probe:" + secrets.token_hex(12)
    write = _audience.write_command(probe, "ok", {"": {"n": 1}}, all_key=probe + ":n", day_prefix=probe + ":n",
                                    seconds=PROBE_SECONDS)
    result = _telemetry._kv_pipeline([
        ["HSET", probe + ":n", "n", 0], ["EXPIRE", probe + ":n", PROBE_SECONDS],
        write, write, ["HGET", probe + ":n", "n"],
    ])
    if not result:
        return "failed"
    # One message adds 1 to the day and 1 to the total, which share a key here. A repeat adds nothing.
    return "verified" if result[2:] == ["ok", "ok", "2"] or result[2:] == ["ok", "ok", 2] else "failed"


def _matching(fields, prefix):
    return {key[len(prefix):]: value for key, value in fields.items() if key.startswith(prefix)}


def _total(rows, field):
    return sum(row.get(field, 0) for row in rows)


def _split(rows, prefix):
    totals = defaultdict(int)
    for row in rows:
        for key, value in _matching(row, prefix).items():
            totals[key] += value
    return totals


def _unique_by(daily, start, prefix):
    """Count each device on the first day of the period: its previous visit lies before the period, or it is new."""
    unique = defaultdict(int)
    for index, row in enumerate(daily):
        for key, value in _matching(row, prefix).items():
            *name, gap = key.split("|")
            if gap == "new" or start is not None and int(gap) > index:
                unique["|".join(name)] += value
    return unique


def _rate(part, whole):
    return round(part / whole, 4) if whole else None


def _retention(daily_by_date, last_complete_day):
    """Compare each group of new visitors with those of the same group who came back."""
    day_one, week_one = [0, 0], [0, 0]
    for day, row in daily_by_date.items():
        new = row.get("u|new", 0)
        if not new:
            continue
        if day + timedelta(days=1) <= last_complete_day:
            day_one[0] += new
            day_one[1] += daily_by_date.get(day + timedelta(days=1), {}).get("ret|1|0", 0)
        if day + timedelta(days=WEEK_ONE_AGES[-1]) <= last_complete_day:
            week_one[0] += new
            week_one[1] += sum(daily_by_date.get(day + timedelta(days=age), {}).get(f"ret|{age}|1", 0)
                               for age in WEEK_ONE_AGES)
    return {name: {"new_visitors": new, "returned": back, "rate": _rate(back, new)}
            for name, (new, back) in (("day_1", day_one), ("week_1", week_one))}


def _checks(report, rows, all_time_pairs):
    """Every total is stored beside its parts. A difference means lost or partial data."""
    metrics, engagement = report["metrics"], report["engagement"]
    pairs = []
    for name in DIMENSIONS:
        parts = report["breakdowns"][name]
        pairs += [(f"{label} = sum by {name}", metrics[metric], sum(row[column] for row in parts))
                  for label, metric, column in (("Pageviews", "pageviews", "pageviews"), ("Sessions", "sessions", "sessions"),
                                                ("Unique visitors", "unique_visitors", "unique"))]
    pairs += [
        ("Story opens = sum by story", metrics["story_opens"], sum(_split(rows, "story|").values())),
        ("Completed reads = sum by story", engagement["completed_reads"], sum(_split(rows, "read|").values())),
        ("App opens = sum by platform", metrics["app_opens"], sum(row["opens"] for row in report["apps"])),
        ("Confirmed installs = sum by platform", metrics["confirmed_installs"],
         sum(_split(rows, "pwa_install|platform|").values())),
        *all_time_pairs,
    ]
    checks = [{"name": name, "left": left, "right": right, "rule": "equal", "ok": left == right} for name, left, right in pairs]
    limits = [
        ("Engaged sessions do not exceed sessions", engagement["engaged_sessions"], metrics["sessions"]),
        ("Completed reads do not exceed story opens", engagement["completed_reads"], metrics["story_opens"]),
        ("New visitors do not exceed unique visitors", metrics["new_visitors"], metrics["unique_visitors"]),
    ]
    return checks + [{"name": name, "left": left, "right": right, "rule": "at_most", "ok": left <= right} for name, left, right in limits]


def build_report(range_key=DEFAULT_RANGE, now=None):
    if range_key not in RANGES:
        raise ValueError("Unknown date range.")
    today = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).date()
    is_all_time = range_key == "all"
    end = today - timedelta(days=1) if range_key == "yesterday" else today
    span = RANGES[range_key] or max(1, min(ALL_TIME_DAYS, (today - FIRST_POSSIBLE_DAY).days + 1))
    start = end - timedelta(days=span - 1)
    dates = [start + timedelta(days=offset) for offset in range(span)]
    loaded = _load([day.isoformat() for day in dates])
    base = {"range": range_key, "from": start.isoformat(), "to": end.isoformat(),
            "measurement_started": _measurement_start(), "write_check": check_writes()}
    if loaded is None:
        return {**base, "status": "read_failed"}
    all_fields, by_day = loaded
    daily = [by_day[day.isoformat()] for day in dates]
    rows = [all_fields] if is_all_time else daily

    unique_rows, unique_start = (rows, None) if is_all_time else (daily, start)
    unique = _unique_by(unique_rows, unique_start, "u")
    overall_unique = unique.get("", 0)
    new_visitors = _total(rows, "u|new")
    breakdowns = {}
    for name in DIMENSIONS:
        views, sessions = _split(rows, f"pv|{name}|"), _split(rows, f"s|{name}|")
        people = _unique_by(unique_rows, unique_start, f"u|{name}|")
        keys = sorted({*views, *sessions, *people}, key=lambda key: (-people[key], -views[key], key))
        breakdowns[name] = [{"key": key, "unique": people[key], "pageviews": views[key], "sessions": sessions[key]} for key in keys]

    app_people = _unique_by(unique_rows, unique_start, "app|")
    app_new, opens, installs = _split(rows, "app|"), _split(rows, "launch|platform|"), _split(rows, "pwa_install|platform|")
    apps = [{"platform": name, "confirmed": None if name == "ios" else installs[name], "estimated": app_new[f"{name}|new"],
             "unique": app_people[name], "opens": opens[name]} for name in PLATFORMS]

    sessions, opened, read = _total(rows, "s"), _total(rows, "story"), _total(rows, "read")
    story_opens, story_reads = _split(rows, "story|"), _split(rows, "read|")
    top = sorted(story_opens, key=lambda key: (-story_opens[key], -story_reads[key], key))
    report = {
        **base, "status": "ok" if all_fields else "no_data",
        "metrics": {
            "unique_visitors": overall_unique, "pageviews": _total(rows, "pv"), "sessions": sessions,
            "new_visitors": new_visitors, "returning_visitors": _total(rows, "back") if is_all_time else overall_unique - new_visitors,
            "story_opens": opened, "confirmed_installs": _total(rows, "pwa_install"), "app_opens": _total(rows, "launch"),
            "unique_app_users": sum(app_people.values()), "estimated_installs": sum(row["estimated"] for row in apps),
            "offline_downloads": _total(rows, "offline_download"), "qr_shares": _total(rows, "qr_share"),
            "bots_left_out": _total(rows, "x|bot"), "views_without_storage": _total(rows, "no_storage"),
        },
        "engagement": {
            "average_session_seconds": round(_total(rows, "sec") / sessions) if sessions else None,
            "engaged_sessions": _total(rows, "eng"), "engaged_rate": _rate(_total(rows, "eng"), sessions),
            "completed_reads": read, "completion_rate": _rate(read, opened),
        },
        "retention": _retention(dict(zip(dates, daily)), today - timedelta(days=1)),
        "daily": [{"date": day.isoformat(), "unique": sum(value for key, value in row.items() if key.startswith("u|") and key.count("|") == 1),
                   "pageviews": row.get("pv", 0), "sessions": row.get("s", 0)} for day, row in zip(dates, daily)],
        "breakdowns": breakdowns, "apps": apps,
        "stories": [{"id": key, "opens": story_opens[key], "reads": story_reads[key]} for key in top[:TOP_STORIES]],
    }
    is_every_day_loaded = is_all_time and dates[0] <= FIRST_POSSIBLE_DAY
    all_time_pairs = [(f"All-time {label} = sum of days", all_fields.get(field, 0), _total(daily, field))
                      for field, label in ALL_TIME_CHECKS] if is_every_day_loaded else []
    report["checks"] = _checks(report, rows, all_time_pairs)
    return report


def campaign_rows(days):
    """Campaign results in the shape the Marketing Center already reads."""
    loaded = _load(days)
    rows = {}
    for day, fields in (loaded[1] if loaded else {}).items():
        for key, value in _matching(fields, "c|").items():
            source, medium, campaign, metric = key.split("|")
            row = rows.setdefault((day, source, medium, campaign), dict(day=day, source=source, medium=medium, campaign=campaign))
            row[metric] = value
    return list(rows.values())


def readers_by_source():
    """Unique visitors since the measurement started, by the source of their first visit."""
    loaded = _load([])
    return {key.split("|")[0]: value for key, value in _matching(loaded[0], "u|source|").items()
            if key.endswith("|new")} if loaded else {}
