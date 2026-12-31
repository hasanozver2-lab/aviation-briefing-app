"""Audience measurement: what is counted, for whom, and that nothing is counted twice."""
import io
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from api import _audience, _commercial, _telemetry
from tests.conftest import LOOK_LIKE_A_PERSON

PUBLIC = Path(__file__).resolve().parents[1] / "public"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148"
MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Version/18.5 Safari/605.1.15"
CUBOT = "Mozilla/5.0 (Linux; Android 13; CUBOT P80) AppleWebKit/537.36 Chrome/140.0 Mobile Safari/537.36"


def headers(user_agent=IPHONE, country="TR"):
    return {"User-Agent": user_agent, "X-Vercel-IP-Country": country, "X-Forwarded-For": "192.0.2.7"}


def at(day, hour=12):
    return datetime.fromisoformat(f"{day}T{hour:02d}:00:00").replace(tzinfo=timezone.utc)


def send(day, message_id, ua=IPHONE, country="TR", **fields):
    payload = {"action": "measure", "id": f"message-{message_id:010d}", **fields}
    return _audience.record(payload, headers(ua, country), now=at(day))


def day_counts(day):
    return _audience.read_local()["days"].get(day, {})


@pytest.mark.parametrize("user_agent, reason", [
    (IPHONE, ""), (MAC, ""), (CUBOT, ""),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) Mobile/15E148 [FBAN/FBIOS;FBAV/500]", ""),
    ("Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)", "bot"),
    ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) HeadlessChrome/140.0 Safari/537.36", "bot"),
    ("Mozilla/5.0 (Linux; Android 11) Chrome/140 Mobile Chrome-Lighthouse", "bot"),
    ("Mozilla/5.0 (compatible; bingpreview/1.0)", "bot"),
    ("Mozilla/5.0 (compatible; ChatGPT-User/1.0)", "bot"),
    ("facebookexternalhit/1.1", "bot"), ("WhatsApp/2.23.20.0", "bot"), ("curl/8.9", "bot"),
    ("Python-urllib/3.12", "bot"), ("Aviation-Briefing-Connectivity-Check/1.0", "bot"), ("", "bot"),
])
def test_people_are_told_apart_from_bots_previews_and_monitors(user_agent, reason):
    assert _audience.excluded_reason(headers(user_agent)) == reason


@pytest.mark.parametrize("environment, host, counted", [
    ("production", "aviation-briefing-app-drvd.vercel.app", True),
    ("production", "aviationbriefing.app", True),
    ("preview", "aviation-briefing-app-drvd-git-x.vercel.app", False),
    ("development", "localhost:3000", False),
    ("", "aviation-briefing-app-drvd-git-x.vercel.app", False),
    ("", "aviation-briefing-app-drvd.vercel.app", True),
])
def test_only_the_live_site_is_counted(monkeypatch, environment, host, counted):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("VERCEL_ENV", environment)
    assert (_audience.excluded_reason({**headers(), "Host": host}) == "") is counted


def test_visit_counts_views_sessions_and_the_gap_without_an_identity():
    first = send("2026-12-01", 1, view=True, visit=True, session=True, utm_source="linkedin")
    assert first == {"ok": True, "stored": True, "counted": True, "day": "2026-12-01"}
    send("2026-12-01", 2, view=True, visit=True, prev="2026-12-01", first="2026-12-01")
    send("2026-12-04", 3, view=True, visit=True, session=True, prev="2026-12-01", first="2026-12-01")
    send("2026-12-04", 4, ua=MAC, country="DE", mac_touch=True, view=True, visit=True, session=True)

    day_one, day_four = day_counts("2026-12-01"), day_counts("2026-12-04")
    assert (day_one["pv"], day_one["s"], day_one["u|new"]) == (2, 1, 1)
    assert day_one["pv|source|linkedin"] == 1 and day_one["u|source|linkedin|new"] == 1
    assert (day_four["u|3"], day_four["u|new"], day_four["u|country|TR|3"]) == (1, 1, 1)
    assert day_four["u|platform|ios|new"] == 1  # An iPad reports itself as a Mac.
    stored = _telemetry._local_store_path().read_text(encoding="utf-8")
    assert "192.0.2.7" not in stored and "iPhone" not in stored and "message-" in stored


def test_long_absence_is_capped_and_a_bad_clock_never_invents_a_visitor():
    send("2026-12-31", 1, visit=True, prev="2026-01-01", first="2026-01-01")
    send("2026-12-31", 2, visit=True, prev="2027-05-01", first="2026-12-01")
    assert {k: v for k, v in day_counts("2026-12-31").items() if k.startswith("u|") and k.count("|") == 1} == {"u|31": 1}


def test_retention_fields_mark_the_first_return_in_each_week():
    send("2026-12-02", 1, visit=True, prev="2026-12-01", first="2026-12-01")
    send("2026-12-08", 2, visit=True, prev="2026-12-02", first="2026-12-01")
    send("2026-12-09", 3, visit=True, prev="2026-12-08", first="2026-12-01")
    assert day_counts("2026-12-02")["ret|1|0"] == 1
    assert day_counts("2026-12-08")["ret|7|1"] == 1
    assert day_counts("2026-12-09")["ret|8|0"] == 1
    assert [day_counts(f"2026-12-0{day}").get("back", 0) for day in (2, 8, 9)] == [1, 0, 0]  # One returning device.


def test_a_repeated_message_is_stored_once_and_reports_its_original_day():
    send("2026-12-01", 1, view=True, visit=True, session=True)
    again = send("2026-12-02", 1, view=True, visit=True, session=True)
    assert again["day"] == "2026-12-01"
    assert day_counts("2026-12-01")["pv"] == 1 and "pv" not in day_counts("2026-12-02")


def test_session_facts_belong_to_the_day_the_session_started():
    send("2026-12-02", 1, session_day="2026-12-01", seconds=95, engaged=True, story="s-1")
    send("2026-12-02", 2, session_day="2026-12-01", read="s-1")
    send("2026-12-02", 3, session_day="2026-10-01", seconds=99999)
    assert {k: day_counts("2026-12-01")[k] for k in ("sec", "eng", "story", "story|s-1", "read", "read|s-1")} == {
        "sec": 95, "eng": 1, "story": 1, "story|s-1": 1, "read": 1, "read|s-1": 1}
    assert day_counts("2026-12-02")["sec"] == _audience.MAX_SECONDS_PER_MESSAGE


def test_app_opens_installs_and_estimated_installs_are_separate():
    send("2026-12-01", 1, app=True, launch=True, visit=True)
    send("2026-12-01", 2, app=True, launch=True, visit=True, prev="2026-12-01", first="2026-12-01", app_prev="2026-12-01")
    send("2026-12-01", 3, ua=CUBOT, event="pwa_install")
    counts = day_counts("2026-12-01")
    assert (counts["launch"], counts["app|ios|new"], counts["pwa_install"], counts["pwa_install|platform|android"]) == (2, 1, 1, 1)
    assert "pwa_install|platform|ios" not in counts


def test_bots_and_malformed_messages_leave_human_counters_alone():
    result = send("2026-12-01", 1, ua="curl/8.9", view=True, visit=True, session=True)
    assert result["counted"] is False and day_counts("2026-12-01") == {"x|bot": 1}
    for bad in ({"id": "short"}, {"id": "message-0000000009", "event": "made_up"}, {"id": "message-0000000009", "seconds": "x"}):
        with pytest.raises(ValueError):
            _commercial.handle_commercial_action({"action": "measure", **bad}, headers=headers())
    assert day_counts("2026-12-01") == {"x|bot": 1}


def test_device_that_blocks_storage_adds_a_view_but_no_visitor():
    send("2026-12-01", 1, view=True, session=True, no_storage=True, visit=True)
    counts = day_counts("2026-12-01")
    assert counts["pv"] == 1 and counts["no_storage"] == 1 and not any(k.startswith("u|") for k in counts)


class FakeUpstash:
    """Runs the one script the module sends, so the arguments are checked, not only the call."""
    def __init__(self):
        self.values, self.hashes, self.down, self.calls = {}, {}, False, []

    def __call__(self, request, timeout):
        if self.down:
            raise OSError("offline")
        commands = json.loads(request.data)
        self.calls.append(commands)
        return io.BytesIO(json.dumps([{"result": self.run(c)} for c in commands]).encode())

    def run(self, command):
        name, script, key_count, *rest = command
        assert name == "EVAL" and script == _audience.WRITE_ONCE_SCRIPT
        keys, (day, _ttl, *changes) = rest[:key_count], rest[key_count:]
        if keys[0] in self.values:
            return self.values[keys[0]]
        self.values[keys[0]] = day
        for index, field, amount in zip(changes[0::3], changes[1::3], changes[2::3]):
            self.hashes.setdefault(keys[int(index) - 1], Counter())[field] += int(amount)
        return day


def test_redis_write_is_one_command_adds_only_and_survives_a_retry(monkeypatch):
    redis = FakeUpstash()
    monkeypatch.setattr(_telemetry, "kv_credentials", lambda: ("https://redis.test", "fixture"))
    monkeypatch.setattr(_telemetry.urllib.request, "urlopen", redis)
    send("2026-12-01", 1, view=True, visit=True, session=True)
    send("2026-12-01", 1, view=True, visit=True, session=True)
    redis.down = True
    assert send("2026-12-01", 2, view=True)["stored"] is False
    redis.down = False
    assert send("2026-12-01", 2, view=True)["stored"] is True
    assert all(len(call) == 1 for call in redis.calls)
    assert redis.hashes["aerobrief:v3:day:2026-12-01"]["pv"] == 2
    assert redis.hashes["aerobrief:v3:all"] == redis.hashes["aerobrief:v3:day:2026-12-01"]
    assert all(key.startswith("aerobrief:v3:") for key in [*redis.hashes, *redis.values])
    assert not any(word in _audience.WRITE_ONCE_SCRIPT for word in ("DEL", "FLUSH", "HSET", "EXPIRE"))
    assert day_counts("2026-12-01") == {}  # Nothing is left behind on a server's temporary disk.


@pytest.fixture
def reader(launch_chromium):
    """The real page, with a clock and a server that can fail. Yields helpers around one browser profile."""
    playwright = pytest.importorskip("playwright.sync_api")
    stories = [{"story_id": f"story-{n}", "headline": f"Airline opens route number {n}", "lead": "Text. " * 900,
                "detailed_analysis": [], "original_source": {"title": "t", "source_name": "Example", "url": f"https://example.org/{n}"}}
               for n in range(3)]
    box = {"html": (PUBLIC / "index.html").read_text(encoding="utf-8"), "down": False, "messages": [], "legacy": 0}

    def serve(route):
        request, path = route.request, urlsplit(route.request.url).path
        if path == "/api/briefing" and request.method == "POST":
            body = request.post_data_json
            if box["down"]:
                return route.abort()
            if body["action"] != "measure":
                return route.fulfill(json={"ok": True})
            box["messages"].append(body)
            return route.fulfill(json=_commercial.handle_commercial_action(body, headers=headers()))
        if path == "/api/briefing":
            box["legacy"] += "view=" in request.url
            return route.fulfill(json={"date": "2026-12-01", "stories": stories, "status": "ok", "market": {}})
        if path == "/":
            return route.fulfill(body=box["html"], content_type="text/html")
        asset = PUBLIC / path.lstrip("/")
        return route.fulfill(path=asset) if asset.is_file() else route.abort()

    with playwright.sync_playwright() as driver:
        browser = launch_chromium(driver)

        def profile(standalone=False, automated=False):
            context = browser.new_context(service_workers="block", viewport={"width": 390, "height": 844})
            if not automated:
                context.add_init_script(LOOK_LIKE_A_PERSON)
            if standalone:
                context.add_init_script("Object.defineProperty(navigator, 'standalone', {get: () => true})")
            context.route("**/*", serve)
            return context

        def open_page(context, url="https://reader.test/"):
            page = context.new_page()
            page.goto(url)
            page.wait_for_selector(".news-row", state="attached")
            page.wait_for_timeout(250)
            return page

        def totals():
            total = Counter()
            for counts in _audience.read_local()["days"].values():
                total.update(counts)
            return total

        yield box, profile, open_page, totals
        browser.close()


def hide(page, hidden):
    page.evaluate("""hidden => { Object.defineProperty(document, 'visibilityState', {configurable: true, get: () => hidden ? 'hidden' : 'visible'});
        Object.defineProperty(document, 'hidden', {configurable: true, get: () => hidden}); document.dispatchEvent(new Event('visibilitychange')); }""", hidden)
    page.wait_for_timeout(200)


def test_reloads_tabs_and_new_versions_do_not_invent_visitors_or_app_opens(reader):
    box, profile, open_page, totals = reader
    context = profile(standalone=True)
    page = open_page(context, "https://reader.test/?utm_source=linkedin")
    assert [totals()[k] for k in ("pv", "s", "u|new", "launch", "app|ios|new")] == [1, 1, 1, 1, 1]
    page.reload()
    page.wait_for_timeout(500)
    assert [totals()[k] for k in ("pv", "s", "u|new", "launch")] == [2, 1, 1, 1]  # A reader's own reload is a pageview.
    box["html"] += "<!-- new version -->"
    with page.expect_navigation():
        page.evaluate("void checkForNewVersion()")
    page.wait_for_timeout(600)
    assert [totals()[k] for k in ("pv", "s", "u|new", "launch")] == [2, 1, 1, 1]  # The app's own reload is not.
    second = open_page(context)
    assert [totals()[k] for k in ("pv", "s", "u|new")] == [3, 1, 1]
    assert totals()["pv|source|linkedin"] == 3 and totals()["s|source|linkedin"] == 1
    second.close()


def test_returning_after_half_an_hour_starts_a_session(reader):
    box, profile, open_page, totals = reader
    page = open_page(profile(standalone=True))
    hide(page, True)
    hide(page, False)
    assert totals()["s"] == 1
    hide(page, True)
    page.evaluate("""() => { const now = Date.now; Date.now = () => now() + 31 * 60 * 1000; }""")
    hide(page, False)
    assert [totals()[k] for k in ("pv", "s", "u|new", "launch")] == [2, 2, 1, 2]


def test_story_opens_and_completed_reads_count_once_per_session(reader):
    box, profile, open_page, totals = reader
    page = open_page(profile())
    for _ in range(3):
        page.evaluate("openArticle('story-0')")
        page.wait_for_timeout(100)
        page.evaluate("closeArticle()")
        page.wait_for_timeout(150)
    assert totals()["story"] == totals()["story|story-0"] == 1
    page.evaluate("openArticle('story-1')")
    page.wait_for_timeout(200)
    page.reload()
    page.wait_for_selector("#article.open")
    page.wait_for_timeout(400)
    assert totals()["story"] == 2 and totals()["read"] == 0
    page.evaluate("measure.advance(12)")
    page.wait_for_timeout(200)
    assert totals()["read"] == 0  # Time alone is not reading: the end was not reached.
    page.evaluate("() => { const s = document.getElementById('art-scroll'); s.scrollTop = s.scrollHeight; measure.advance(1); measure.advance(1); }")
    page.wait_for_timeout(300)
    assert totals()["read"] == totals()["read|story-1"] == 1
    hide(page, True)
    assert totals()["eng"] == 1 and 14 <= totals()["sec"] <= 25


def test_failed_first_request_is_delivered_later_exactly_once(reader):
    box, profile, open_page, totals = reader
    context = profile()
    box["down"] = True
    page = open_page(context)
    assert totals()["pv"] == 0
    box["down"] = False
    page.reload()
    page.wait_for_timeout(500)
    assert [totals()[k] for k in ("pv", "s", "u|new")] == [2, 1, 1]


def test_excluded_and_automated_browsers_send_nothing(reader):
    box, profile, open_page, totals = reader
    open_page(profile(automated=True))
    assert box["messages"] == [] and box["legacy"] == 0

    context = profile()
    page = open_page(context)
    before = totals()["pv"]
    page.evaluate("openDrawer()")
    page.click("#drawer-measure-btn")
    assert page.text_content("#drawer-measure-label") == "Off"
    page.reload()
    page.wait_for_timeout(400)
    page.evaluate("openArticle('story-0')")
    page.wait_for_timeout(200)
    assert totals()["pv"] == before and totals()["story"] == 0
    assert page.evaluate("localStorage.getItem('aerobrief_measure_v1')") is None
    page.evaluate("openDrawer()")
    page.click("#drawer-measure-btn")
    assert page.text_content("#drawer-measure-label") == "On"


def test_message_holds_no_identifier(reader):
    box, profile, open_page, totals = reader
    context = profile()
    open_page(context)
    context.pages[0].reload()
    context.pages[0].wait_for_timeout(400)
    first, second = box["messages"][:2]
    allowed = {"action", "id", "view", "visit", "session", "session_day", "prev", "first"}
    assert set(first) <= allowed and set(second) <= allowed
    assert first["id"] != second["id"]
