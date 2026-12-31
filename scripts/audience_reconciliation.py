"""Check the audience report against simulated readers whose real behaviour is known.

Every message goes through the same code as a live request. The store is in memory: no Redis, no files.
Run: python scripts/audience_reconciliation.py [--write reports/audience_reconciliation.md]
"""
import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
import random
import sys

PROJECT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_DIR))

from api import _audience, _audience_report as reports, _telemetry

FIRST_DAY = reports.FIRST_POSSIBLE_DAY
DEVICES = {
    "ios": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148",
    "android": "Mozilla/5.0 (Linux; Android 15; CUBOT P80) AppleWebKit/537.36 Chrome/140.0 Mobile Safari/537.36",
    "desktop": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/140.0 Safari/537.36",
}
BOT = "Mozilla/5.0 (Windows NT 10.0) HeadlessChrome/140.0 Safari/537.36"


@contextmanager
def memory_store():
    """Swap the storage functions so that a run can never reach Redis or the developer's files."""
    names = ("is_kv_configured", "_read_local_state", "_write_local_state", "notify_owner_telegram")
    original = {name: getattr(_telemetry, name) for name in names}
    state = _telemetry._empty_local_state()
    _telemetry.is_kv_configured = lambda: False
    _telemetry._read_local_state = lambda: state
    _telemetry._write_local_state = lambda new: None
    _telemetry.notify_owner_telegram = lambda *args, **kwargs: None
    try:
        yield state
    finally:
        for name, function in original.items():
            setattr(_telemetry, name, function)


def simulate(devices=160, days=50, seed=11):
    """Send the messages of simulated devices and return a plain log of what each one really did."""
    chance, log, number = random.Random(seed), [], 0
    readers = [{"platform": chance.choice(list(DEVICES)), "country": chance.choice(("TR", "DE", "US", "GB")),
                "source": chance.choice(("direct", "linkedin", "google")), "habit": chance.choice((.04, .25, .85)),
                "joins": chance.randrange(days), "is_app": chance.random() < .4, "memory": {}} for _ in range(devices)]
    for offset in range(days):
        day = FIRST_DAY + timedelta(days=offset)
        for index, reader in enumerate(readers):
            if offset < reader["joins"] or offset > reader["joins"] and chance.random() > reader["habit"]:
                continue
            headers = {"User-Agent": DEVICES[reader["platform"]], "X-Vercel-IP-Country": reader["country"]}
            for _ in range(chance.choice((1, 1, 2))):
                visit = {"reader": index, "day": day, **{k: reader[k] for k in ("platform", "country", "source")},
                         "views": chance.choice((1, 1, 3)), "seconds": chance.choice((0, 4, 45, 600)),
                         "stories": chance.sample(range(12), chance.randrange(4)), "app": reader["is_app"],
                         "installs": reader["is_app"] and reader["platform"] != "ios" and not reader["memory"]}
                visit["reads"] = [story for story in visit["stories"] if chance.random() < .5]
                messages = _messages(visit)
                for message in messages:
                    number += 1
                    memory = reader["memory"]
                    if message.get("visit") and memory:
                        message.update(prev=memory["last"], first=memory["first"], **({"app_prev": memory["last"]} if visit["app"] else {}))
                    payload = {"id": f"simulated-{number:010d}", "session_day": day.isoformat(), "utm_source": reader["source"], **message}
                    moment = datetime.combine(day, time(12), timezone.utc)
                    repeats = 2 if chance.random() < .1 else 1       # A lost reply makes the device send again.
                    for _ in range(repeats):
                        reply = _audience.record(payload, headers, now=moment)
                    if message.get("visit"):
                        memory.update(last=reply["day"], first=memory.get("first", reply["day"]))
                log.append(visit)
        _audience.record({"id": f"automated-{offset:010d}", "view": True, "visit": True, "session": True},
                         {"User-Agent": BOT}, now=datetime.combine(day, time(12), timezone.utc))
    return log


def _messages(visit):
    app = {"app": True} if visit["app"] else {}
    messages = [{"view": True, "visit": True, "session": True, **app, **({"launch": True} if app else {})}]
    messages += [{"view": True, "visit": True, **app} for _ in range(visit["views"] - 1)]
    messages += [{"event": "pwa_install"}] if visit["installs"] else []
    messages += [{"story": f"story-{story}"} for story in visit["stories"]]
    messages += [{"read": f"story-{story}"} for story in visit["reads"]]
    engaged = visit["seconds"] >= 10 or bool(visit["stories"])
    if visit["seconds"] or engaged:
        messages.append({"seconds": visit["seconds"], **({"engaged": True} if engaged else {})})
    return messages


def expected(log, start, end, today):
    """Count the period directly from the log, without gaps, buckets or any other trick of the live code."""
    first_day, days_of = {}, {}
    for visit in log:
        first_day.setdefault(visit["reader"], visit["day"])
        days_of.setdefault(visit["reader"], set()).add(visit["day"])
    period = [visit for visit in log if start <= visit["day"] <= end]
    first_visit = {}
    for visit in period:
        first_visit.setdefault(visit["reader"], visit)
    new = {reader for reader in first_visit if first_day[reader] >= start}
    story_opens = Counter(f"story-{story}" for visit in period for story in visit["stories"])
    reads = sum(len(visit["reads"]) for visit in period)
    app_readers = {visit["reader"]: visit["platform"] for visit in period if visit["app"]}
    yesterday = today - timedelta(days=1)

    def returned(first_age, last_age):
        group = [reader for reader in new if first_day[reader] + timedelta(days=last_age) <= yesterday]
        back = [reader for reader in group if any(first_day[reader] + timedelta(days=age) in days_of[reader]
                                                  for age in range(first_age, last_age + 1))]
        return len(back), len(group)

    sessions = len(period)
    result = {
        "Unique visitors": len(first_visit), "Pageviews": sum(visit["views"] for visit in period), "Sessions": sessions,
        "New visitors": len(new), "Returning visitors": len(first_visit) - len(new),
        "Story opens": sum(story_opens.values()), "Confirmed installs": sum(visit["installs"] for visit in period),
        "App opens": sum(visit["app"] for visit in period), "Unique app users": len(app_readers),
        "Estimated installs": sum(reader in new for reader in app_readers),
        "Engaged sessions": sum(visit["seconds"] >= 10 or bool(visit["stories"]) for visit in period),
        "Average session (s)": round(sum(visit["seconds"] for visit in period) / sessions) if sessions else None,
        "Completed reads": reads, "Next-day return": returned(1, 1), "Week-one return": returned(7, 13),
        "Opens by story": dict(story_opens),
    }
    for name in reports.DIMENSIONS:
        result[f"Unique by {name}"] = dict(Counter(visit[name] for visit in first_visit.values()))
        views = Counter()
        for visit in period:
            views[visit[name]] += visit["views"]
        result[f"Pageviews by {name}"] = dict(views)
    return result


def reported(report):
    metrics, engagement, retention = report["metrics"], report["engagement"], report["retention"]
    result = {
        "Unique visitors": metrics["unique_visitors"], "Pageviews": metrics["pageviews"], "Sessions": metrics["sessions"],
        "New visitors": metrics["new_visitors"], "Returning visitors": metrics["returning_visitors"],
        "Story opens": metrics["story_opens"], "Confirmed installs": metrics["confirmed_installs"], "App opens": metrics["app_opens"],
        "Unique app users": metrics["unique_app_users"], "Estimated installs": metrics["estimated_installs"],
        "Engaged sessions": engagement["engaged_sessions"], "Average session (s)": engagement["average_session_seconds"],
        "Completed reads": engagement["completed_reads"],
        "Next-day return": (retention["day_1"]["returned"], retention["day_1"]["new_visitors"]),
        "Week-one return": (retention["week_1"]["returned"], retention["week_1"]["new_visitors"]),
        "Opens by story": {row["id"]: row["opens"] for row in report["stories"]},
    }
    for name in reports.DIMENSIONS:
        rows = report["breakdowns"][name]
        result[f"Unique by {name}"] = {row["key"]: row["unique"] for row in rows if row["unique"]}
        result[f"Pageviews by {name}"] = {row["key"]: row["pageviews"] for row in rows if row["pageviews"]}
    return result


def compare(log, today):
    """Return [(range, metric, expected, reported)] for every range the owner can choose."""
    now = datetime.combine(today, time(20), timezone.utc)
    rows, failed_checks = [], []
    for key in reports.RANGES:
        report = reports.build_report(key, now=now)
        end = today - timedelta(days=1) if key == "yesterday" else today
        start = FIRST_DAY if key == "all" else end - timedelta(days=reports.RANGES[key] - 1)
        truth, shown = expected(log, start, end, today), reported(report)
        if key == "all":     # Over all time "returning" means seen on at least two days.
            truth["Returning visitors"] = sum(len({v["day"] for v in log if v["reader"] == r}) > 1 for r in {v["reader"] for v in log})
        rows += [(key, metric, truth[metric], shown[metric]) for metric in truth]
        failed_checks += [(key, check["name"]) for check in report["checks"] if not check["ok"]]
    return rows, failed_checks


def to_markdown(rows, failed_checks, log, today):
    ranges = list(reports.RANGES)
    table = {}
    for key, metric, truth, shown in rows:
        table.setdefault(metric, {})[key] = (truth, shown)
    text = lambda value: "/".join(map(str, value)) if isinstance(value, tuple) else "—" if value is None else str(value)
    lines = [
        "# Audience report reconciliation", "",
        "Generated by `scripts/audience_reconciliation.py`. **Simulated readers, not live traffic.**", "",
        f"- {len({v['reader'] for v in log})} simulated devices, {len(log)} sessions, report date {today}",
        "- About one message in ten is sent twice, and one automated browser visits every day",
        f"- {len(rows)} comparisons, {sum(truth != shown for _, _, truth, shown in rows)} differences",
        f"- Internal checks that failed: {len(failed_checks)}", "",
        "Each cell is `expected = reported`. Returns are `came back/new visitors`.", "",
        "| Metric | " + " | ".join(ranges) + " |", "|---|" + "---|" * len(ranges),
    ]
    for metric, cells in table.items():
        if isinstance(cells["all"][0], dict):
            values = ["match" if cells[key][0] == cells[key][1] else "DIFFERENT" for key in ranges]
        else:
            values = [f"{text(cells[key][0])} {'=' if cells[key][0] == cells[key][1] else '≠'} {text(cells[key][1])}" for key in ranges]
        lines.append(f"| {metric} | " + " | ".join(values) + " |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", type=Path)
    options = parser.parse_args()
    with memory_store():
        log = simulate()
        today = max(visit["day"] for visit in log)
        rows, failed_checks = compare(log, today)
    output = to_markdown(rows, failed_checks, log, today)
    if options.write:
        options.write.write_text(output, encoding="utf-8", newline="\n")
    print(output)
    return int(bool(failed_checks) or any(truth != shown for _, _, truth, shown in rows))


if __name__ == "__main__":
    raise SystemExit(main())
