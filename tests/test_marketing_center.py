"""Offline checks for campaign attribution, the authenticated planner and client exports."""
import json
from datetime import date
from urllib.parse import urlsplit

import pytest

from api import _commercial as accounts, _telemetry as t, index as site
from tests.conftest import LOOK_LIKE_A_PERSON
from tests.test_commercial_gtm import _invoke_index_handler as invoke


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("ADMIN_STATS_KEY", "fixture-key")
    monkeypatch.setenv("AEROBRIEF_TELEMETRY_PATH", str(tmp_path / "test.json"))
    monkeypatch.setattr(t, "_env", lambda k: "fixture-key" if k == "ADMIN_STATS_KEY" else "")
    monkeypatch.setattr(accounts, "LOCAL_STORE_PATH", tmp_path / "accounts.json")
    monkeypatch.setattr(t, "notify_owner_telegram", lambda *a, **kw: None)


def test_campaign_results_sources_and_signups():
    tags = dict(utm_source="linkedin", utm_medium="qr", utm_campaign="network-watch")
    phone = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) Mobile/15E148"}
    messages = [dict(view=True, visit=True), dict(view=True), dict(story="story-1")]
    for number, message in enumerate(messages):
        accounts.handle_commercial_action(dict(action="measure", id=f"campaign-test-{number:04d}", **message, **tags), headers=phone)
    sub = dict(action="subscribe", email="reader@example.org", morning_digest=True, **tags)
    accounts.handle_commercial_action(sub)
    accounts.handle_commercial_action({**sub, "morning_digest": False})
    out = accounts.handle_commercial_action(dict(action="admin_stats", admin_key="fixture-key"))
    assert out["channel_readers"] == {"linkedin": 1}
    row, = out["campaigns"]
    assert (row["medium"], row["views"], row["story_open"], row["signups"]) == ("qr", 2, 1, 1)
    assert t.attribution({"utm_campaign": "name@example.org", "ref_source": "reddit"}) == ("reddit", "referral", "untracked")
    assert out["subscribers"][0]["morning_digest"] is False


def test_owner_only_calendar_and_redis_roundtrip(monkeypatch):
    request = dict(action="admin_plan", admin_key="fixture-key")
    with pytest.raises(PermissionError):
        accounts.handle_commercial_action(dict(action="admin_plan"))
    assert accounts.handle_commercial_action(request)["mode"] == "device"
    monkeypatch.setattr(t, "is_kv_configured", lambda: True)
    store = {}
    def pipeline(commands):
        out = []
        for cmd,key,*args in commands:
            if cmd == "HSET":
                store[args[0]]=args[1]
                out.append(1)
            elif cmd == "HGETALL":
                out.append([v for pair in store.items() for v in pair])
            elif cmd == "HDEL":
                del store[args[0]]
                out.append(1)
        return out
    monkeypatch.setattr(t,"_kv_pipeline",pipeline)
    item = dict(id="de123458", title="Filo", channel="linkedin", when="2026-01-04T07:00:00Z", status="draft")
    accounts.handle_commercial_action(dict(request,operation="save",item=item))
    assert accounts.handle_commercial_action(request)["items"] == [item]
    assert accounts.handle_commercial_action(dict(request,operation="delete",item=item))["items"] == []
    with pytest.raises(ValueError):
        t.marketing_plan(dict(operation="save",item=dict(item,subscribers="not allowed")))


def test_kv_campaign_readout_and_export_over_200(monkeypatch):
    def pipeline(commands):
        out=[]
        for cmd,key,*args in commands:
            if key == "aerobrief:subscribers":
                out.append([v for i in range(215) for v in (str(i), json.dumps({"email":f"{i}@example.org"}))])
            elif key == "aerobrief:marketing:2026-01-01":
                out.append(["linkedin|social|intro|views", "3"])
            elif cmd == "PFCOUNT":
                out.append(int(key.endswith(":linkedin")))
            else:
                out.append([])
        return out
    monkeypatch.setattr(t,"_kv_pipeline",pipeline)
    monkeypatch.setattr(t,"is_kv_configured",lambda:True)
    out=t.get_admin_dashboard_data(date(2026,1,1))
    assert len(out["subscribers"]) == 215
    assert out["campaigns"][0]["views"] == 3
    assert out["channel_readers"]["linkedin"] == 1


def test_marketing_editor_and_actual_install_event(launch_chromium, monkeypatch):
    pw = pytest.importorskip("playwright.sync_api")
    events=[]
    edition=dict(date="2026-01-01",stories=[dict(story_id="story-0a1b2c3d4e5f", headline="Airport adds new routes",
        original_source=dict(title="Airport adds new routes",source_name="Example",url="https://example.org/"))])
    monkeypatch.setattr(site.short_link.engine, "get_ready_briefing", lambda **_: edition)
    def serve(route):
        req=route.request
        path=urlsplit(req.url).path
        if path=="/api/briefing":
            if req.method=="GET":
                return route.fulfill(json=edition)
            body=req.post_data_json
            if body.get("action")=="measure":
                if body.get("event"):
                    events.append(body)
                return route.fulfill(json={"ok":True,"stored":True,"counted":True,"day":"2026-12-31"})
            return route.fulfill(json=accounts.handle_commercial_action(body))
        result=invoke("GET",path)
        return route.fulfill(body=result["body"],headers=result["headers"],status=result["status"])
    with pw.sync_playwright() as driver:
        browser=launch_chromium(driver)
        page=browser.new_page(viewport={"width":390,"height":844},service_workers="block")
        page.add_init_script(LOOK_LIKE_A_PERSON)
        page.set_default_timeout(18000)
        page.route("**/*",serve)
        page.goto("https://reader.test/admin#marketing")
        page.fill("#admin-key-input","fixture-key")
        page.press("#admin-key-input","Enter")
        pw.expect(page.locator("#mc-url")).to_have_text("aviation-briefing-app-drvd.vercel.app/s/lsw0000a1b2c")
        page.fill("#mc-campaign","Kış uçuşları")
        pw.expect(page.locator("#mc-url")).to_have_text("aviation-briefing-app-drvd.vercel.app/s/lsw0000a1b2c/kis-ucuslari")
        short_url=page.get_attribute("#mc-open","href")
        card="document.querySelector('#mc-canvas').toDataURL()"
        without_qr=page.evaluate(card)
        page.check("#mc-card-qr")
        assert page.evaluate(card)!=without_qr
        page.click("#mc-plan")
        page.click("#plan-save")
        pw.expect(page.locator("#mc-plans")).to_contain_text("Airport adds new routes")
        page.click('[data-tab="mail"]')
        assert "utm_medium=email" in page.locator("#mail-preview a").first.get_attribute("href")
        assert page.evaluate("localStorage.getItem('aerobrief_exclude_v1')") == "1"  # The owner's device leaves the audience.
        page.evaluate("localStorage.setItem('aerobrief_exclude_v1', '0')")
        page.goto("https://reader.test/",referer="https://www.linkedin.com/feed/")
        page.evaluate("""() => {const e=new Event('beforeinstallprompt',{cancelable:true});
            e.prompt=async()=>({outcome:"dismissed"});window.dispatchEvent(e)}""")
        page.click("#install-now")
        with page.expect_request(lambda req: req.method=="POST"):
            page.evaluate("dispatchEvent(new Event('appinstalled'))")
        page.wait_for_timeout(200)
        assert [ev["event"] for ev in events]==["pwa_install"]
        assert events[0]["ref_source"]=="linkedin"
        # The address written by the studio is understood by the server and opens the story itself.
        page.goto("https://reader.test"+urlsplit(short_url).path)
        page.wait_for_url("**/?utm_source=linkedin&utm_medium=social&utm_campaign=kis-ucuslari&archive=2026-01-01*")
        pw.expect(page.locator("#article.open")).to_contain_text("Airport adds new routes")
        browser.close()


@pytest.mark.parametrize("width", [390, 1280])
def test_every_marketing_tab_is_readable(launch_chromium, width):
    pw = pytest.importorskip("playwright.sync_api")
    phone = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) Mobile/15E148"}
    tags = dict(utm_source="linkedin", utm_medium="social", utm_campaign="network-watch")
    messages = [dict(view=True, visit=True, session=True, **tags), dict(view=True, **tags), dict(story="story-1", **tags), dict(view=True)]
    for number, message in enumerate(messages):
        accounts.handle_commercial_action(dict(action="measure", id=f"marketing-tabs-{number:04d}", **message), headers=phone)
    edition = dict(date="2026-01-01", stories=[dict(story_id=f"test-{n}", headline=f"Airport number {n} adds three new long-haul routes",
        original_source=dict(title="Airport adds new routes", source_name="Example", url="https://example.org/")) for n in range(8)])

    def serve(route):
        path = urlsplit(route.request.url).path
        if path == "/api/briefing":
            is_read = route.request.method == "GET"
            return route.fulfill(json=edition if is_read else accounts.handle_commercial_action(route.request.post_data_json))
        result = invoke("GET", path)
        return route.fulfill(body=result["body"], headers=result["headers"], status=result["status"])

    with pw.sync_playwright() as driver:
        browser = launch_chromium(driver)
        page = browser.new_page(viewport={"width": width, "height": 900}, service_workers="block")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.route("**/*", serve)
        page.goto("https://reader.test/admin#marketing")
        page.fill("#admin-key-input", "fixture-key")
        page.press("#admin-key-input", "Enter")
        pw.expect(page.locator("#mc-url")).to_contain_text("utm_source=linkedin")
        assert page.text_content("#edition-status") == "1 Ocak 2026 bülteni, 8 içerik"
        page.click("#mc-plan")
        page.fill("#plan-time", page.evaluate("new Date(Date.now()-new Date().getTimezoneOffset()*6e4).toISOString().slice(0,11)+'12:00'"))
        page.click("#plan-save")
        assert page.locator("#mc-week [aria-current=date] .mc-day-items").text_content().startswith("Airport number")
        assert page.is_visible("#plan-all")
        page.click("#plan-all")
        assert not page.is_visible("#plan-all")

        page.click('[data-tab="insights"]')
        page.click('[data-period="7"]')
        table = page.text_content("#mc-table")
        assert "network-watch" in table and "LinkedIn, sosyal medya" in table and "Etiketsiz" in table
        assert "Doğrudan, doğrudan" not in table
        assert "untracked" not in table and "Kurulum" not in table  # A column without any result only takes up space.
        assert page.evaluate("(t => t.scrollWidth <= t.clientWidth)(document.querySelector('#mc-table'))")
        rows = page.evaluate("[...new Set([...document.querySelectorAll('#mc-summary .kpi')].map(k => k.offsetTop))].length")
        assert page.locator("#mc-summary .kpi").count() == rows * (2 if width == 390 else 4)

        page.click('[data-tab="mail"]')
        widths = page.eval_on_selector_all("#mail-options label span", "spans => spans.map(s => s.getBoundingClientRect().width)")
        assert len(widths) == 8 and min(widths) > 200
        assert page.text_content("#mail-selected") == "4 / 8 seçili"
        page.click("#mail-clear")
        assert page.text_content("#mail-selected") == "0 / 8 seçili"
        assert page.eval_on_selector("#mail-preview p", "p => getComputedStyle(p).color") == "rgb(21, 34, 56)"
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth") and errors == []
        browser.close()
