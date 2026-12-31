"""The owner's report: right numbers for every range, honest gaps, and a dashboard that shows them."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from api import _audience, _audience_report as reports, _commercial, _telemetry
from scripts import audience_reconciliation as reconciliation

PROJECT_DIR = Path(__file__).resolve().parents[1]
PUBLIC = PROJECT_DIR / "public"
ADMIN_KEY = "fixture-key"


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_every_number_matches_simulated_readers_in_every_range(seed):
    with reconciliation.memory_store():
        log = reconciliation.simulate(devices=70, days=40, seed=seed)
        last_day = max(visit["day"] for visit in log)
        for offset in (0, 5, 22):
            today = reconciliation.FIRST_DAY + timedelta(days=offset)
            rows, _ = reconciliation.compare([visit for visit in log if visit["day"] <= today], today)
            # The all-time counter already holds later days, so only bounded ranges can be replayed.
            assert [row for row in rows if row[0] != "all" and row[2] != row[3]] == []
        rows, failed = reconciliation.compare(log, last_day)
        assert [row for row in rows if row[2] != row[3]] == [] and failed == []


def test_reconciliation_notices_lost_data():
    with reconciliation.memory_store() as state:
        log = reconciliation.simulate(devices=20, days=10)
        today = max(visit["day"] for visit in log)
        fields = state["v3"]["days"][today.isoformat()]
        fields[next(field for field in fields if field.startswith("pv|country|"))] -= 1
        rows, failed = reconciliation.compare(log, today)
        assert ("today", "Pageviews = sum by country") in failed
        assert any(row[0] == "today" and row[2] != row[3] for row in rows)


def test_saved_reconciliation_report_is_current():
    with reconciliation.memory_store():
        log = reconciliation.simulate()
        today = max(visit["day"] for visit in log)
        text = reconciliation.to_markdown(*reconciliation.compare(log, today), log, today)
    saved = PROJECT_DIR / "reports" / "audience_reconciliation.md"
    assert saved.read_text(encoding="utf-8") == text, "run scripts/audience_reconciliation.py --write reports/audience_reconciliation.md"


def test_seven_days_of_one_reader_are_one_visitor():
    with reconciliation.memory_store():
        previous = None
        for offset in range(7):
            day = reconciliation.FIRST_DAY + timedelta(days=offset)
            payload = {"id": f"one-reader-{offset:08d}", "view": True, "visit": True, "session": True}
            if previous:
                payload.update(prev=previous, first=reconciliation.FIRST_DAY.isoformat())
            now = datetime(day.year, day.month, day.day, 9, tzinfo=timezone.utc)
            _audience.record(payload, {"User-Agent": reconciliation.DEVICES["ios"]}, now=now)
            previous = day.isoformat()
        report = reports.build_report("7d", now=now)
        assert report["metrics"]["unique_visitors"] == 1 and sum(row["unique"] for row in report["daily"]) == 7
        assert report["retention"]["day_1"]["rate"] == 1.0
        assert report["retention"]["week_1"]["rate"] is None  # Not enough days yet: unknown, not zero.
        assert next(row for row in report["apps"] if row["platform"] == "ios")["confirmed"] is None


def test_unreadable_store_reports_no_numbers(monkeypatch):
    monkeypatch.setattr(_telemetry, "is_kv_configured", lambda: True)
    monkeypatch.setattr(_telemetry, "_kv_pipeline", lambda commands: None)
    report = reports.build_report("7d")
    assert report["status"] == "read_failed" and "metrics" not in report and report["write_check"] == "failed"
    with pytest.raises(ValueError):
        reports.build_report("90d")


@pytest.mark.parametrize("answer, status", [("2", "verified"), ("4", "failed"), (None, "failed")])
def test_write_check_uses_only_throwaway_keys(monkeypatch, answer, status):
    sent = []
    monkeypatch.setattr(_telemetry, "is_kv_configured", lambda: True)
    monkeypatch.setattr(_telemetry, "_kv_pipeline", lambda commands: sent.extend(commands) or [0, 1, "ok", "ok", answer])
    assert reports.check_writes() == status
    keys = [key for command in sent for key in (command[3:3 + command[2]] if command[0] == "EVAL" else [command[1]])]
    assert all(key.startswith("aerobrief:probe:") for key in keys)
    assert sent[1][0] == "EXPIRE" and sent[1][2] == 30


def test_report_only_reads_the_new_counters(monkeypatch):
    sent = []
    monkeypatch.setattr(_telemetry, "is_kv_configured", lambda: True)
    monkeypatch.setattr(reports, "check_writes", lambda: "verified")
    monkeypatch.setattr(_telemetry, "_kv_pipeline", lambda commands: sent.extend(commands) or [[] for _ in commands])
    reports.build_report("30d")
    assert {name for name, _ in sent} == {"HGETALL", "EXISTS"} and all(key.startswith("aerobrief:v3:") for _, key in sent)
    assert sum(name == "HGETALL" for name, _ in sent) == 31


def test_report_names_the_day_the_measurement_really_started():
    with reconciliation.memory_store():
        assert reports.build_report("all")["measurement_started"] is None
        now = datetime(2027, 1, 3, 9, tzinfo=timezone.utc)
        _audience.record({"id": "start-day-test-01", "view": True}, {"User-Agent": reconciliation.DEVICES["ios"]}, now=now)
        assert reports.build_report("7d", now=now)["measurement_started"] == "2027-01-03"


@pytest.fixture
def owner_page(launch_chromium, monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    monkeypatch.setenv("ADMIN_STATS_KEY", ADMIN_KEY)
    with reconciliation.memory_store(), playwright.sync_playwright() as driver:
        log = reconciliation.simulate(devices=60, days=20)
        today = max(visit["day"] for visit in log)
        now = datetime(today.year, today.month, today.day, 12, tzinfo=timezone.utc)
        build, box = reports.build_report, {"failed": False}
        monkeypatch.setattr(reports, "build_report", lambda key: {**build(key, now=now), **({"status": "read_failed"} if box["failed"] else {})})

        def serve(route):
            request, path = route.request, urlsplit(route.request.url).path
            if path == "/api/briefing" and request.method == "POST":
                return route.fulfill(json=_commercial.handle_commercial_action(request.post_data_json))
            if path == "/api/briefing":
                return route.fulfill(json={"date": today.isoformat(), "stories": [
                    {"story_id": f"story-{n}", "headline": f"Headline {n} <b>", "original_source": {}} for n in range(12)]})
            asset = PUBLIC / ("admin.html" if path == "/admin" else path.lstrip("/"))
            return route.fulfill(path=asset) if asset.is_file() else route.abort()

        browser = launch_chromium(driver)

        def open_page(width):
            page = browser.new_page(viewport={"width": width, "height": 900}, service_workers="block")
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route("**/*", serve)
            page.goto("https://reader.test/admin")
            page.fill("#admin-key-input", ADMIN_KEY)
            page.press("#admin-key-input", "Enter")
            page.wait_for_selector("#kpi-grid .kpi")
            return page, errors

        yield open_page, lambda key: build(key, now=now), box
        browser.close()


@pytest.mark.parametrize("width", [390, 1280])
def test_dashboard_shows_the_report_for_each_range(owner_page, width):
    open_page, report_for, box = owner_page
    page, errors = open_page(width)
    assert page.evaluate("localStorage.getItem('aerobrief_exclude_v1')") == "1"
    names = ("unique_visitors", "pageviews", "sessions", "new_visitors", "returning_visitors", "story_opens", "confirmed_installs", "app_opens")
    read_rows = "rows => rows.map(r => [...r.cells].slice(1).map(c => Number(c.textContent.replaceAll(',', ''))))"
    for key in ("today", "yesterday", "14d", "30d", "all", "7d"):
        page.click(f'[data-range="{key}"]')
        page.wait_for_function("k => latestData && latestData.audience.range === k && !document.querySelector('.is-loading')", arg=key)
        report = report_for(key)
        shown = page.eval_on_selector_all("#kpi-grid .kpi-val", "cells => cells.map(c => c.textContent.trim())")
        assert shown == [f"{report['metrics'][name]:,}" for name in names]
        for kind in reports.DIMENSIONS:
            cells = page.eval_on_selector_all(f"#table-{kind} tbody tr", read_rows)
            assert cells == [[row["unique"], row["pageviews"]] for row in report["breakdowns"][kind]]
    page.wait_for_function("document.querySelector('#table-stories').textContent.includes('Headline 1 <b>')")
    assert "Not measurable" in page.text_content("#table-apps")
    assert page.text_content("#checks-summary").startswith("All ")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    cut_off = "boxes => boxes.filter(b => b.clientWidth && b.scrollWidth > b.clientWidth).map(b => b.id)"
    assert page.eval_on_selector_all("#report .table-wrap", cut_off) == []

    page.click("#btn-exclude")
    page.reload()
    page.wait_for_selector("#kpi-grid .kpi")
    assert page.evaluate("localStorage.getItem('aerobrief_exclude_v1')") == "0"  # The owner's own choice survives a new visit.
    box["failed"] = True
    page.click("#btn-refresh-stats")
    page.wait_for_selector("#report-err:not([hidden])")
    assert not page.is_visible("#report") and errors == []
