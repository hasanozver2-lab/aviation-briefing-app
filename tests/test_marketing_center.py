"""Offline checks for campaign attribution, the authenticated planner and client exports."""
import json
from datetime import date
from urllib.parse import urlsplit

import pytest

from api import _commercial as accounts, _telemetry as t
from tests.conftest import LOOK_LIKE_A_PERSON
from tests.test_commercial_gtm import _invoke_index_handler as invoke


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv("ADMIN_STATS_KEY", "fixture-key")
    monkeypatch.setenv("AEROBRIEF_TELEMETRY_PATH", str(tmp_path / "test.json"))
    monkeypatch.setattr(t, "_env", lambda k: "fixture-key" if k == "ADMIN_STATS_KEY" else "")
    monkeypatch.setattr(accounts, "LOCAL_STORE_PATH", tmp_path / "accounts.json")
    monkeypatch.setattr(t, "notify_owner_telegram", lambda *a, **kw: None)


def test_campaign_daily_readers_opt_out_and_cross_day_uniques():
    tags = dict(utm_source="linkedin", utm_medium="qr", utm_campaign="network-watch")
    h = {"User-Agent": "iPhone", "X-Forwarded-For": "192.0.2.3", "Referer": "https://reader.vercel.app/"}
    for day in ["2026-01-01", "2026-01-02", "2026-01-02"]:
        t.record_visit(h, day, params={k: [v] for k, v in tags.items()})
    t.record_client_event("story_open", day_override=day, params=tags)
    out = t.get_admin_dashboard_data(date(2026,1,2))
    assert out["channel_readers"] == {"linkedin": 1}
    assert out["kpis"]["unique_all_time"] == 1
    assert out["kpis"]["pageviews_all_time"] == 3
    row = out["campaigns"][-1]
    assert (row["medium"],row["views"],row["story_open"]) == ("qr",2,1)
    assert t.attribution({"utm_campaign":"name@example.org","ref_source":"reddit"}) == ("reddit","referral","untracked")
    sub = dict(action="subscribe", email="reader@example.org", morning_digest=True, **tags)
    accounts.handle_commercial_action(sub)
    accounts.handle_commercial_action({**sub, "morning_digest": False})
    out = t.get_admin_dashboard_data()
    assert sum(r.get("signups",0) for r in out["campaigns"]) == 1
    assert out["subscribers"][0]["morning_digest"] is False
    assert "192.0.2.3" not in t._local_store_path().read_text()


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


def test_marketing_editor_and_actual_install_event(launch_chromium):
    pw = pytest.importorskip("playwright.sync_api")
    events=[]
    edition=dict(date="2026-01-01",stories=[dict(story_id="test-1", headline="Airport adds new routes",
        original_source=dict(title="Airport adds new routes",source_name="Example",url="https://example.org/"))])
    def serve(route):
        req=route.request
        path=urlsplit(req.url).path
        if path=="/api/briefing":
            if req.method=="GET":
                return route.fulfill(json=edition)
            body=req.post_data_json
            if body.get("action")=="track_event":
                events.append(body)
                return route.fulfill(json={"ok":True})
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
        pw.expect(page.locator("#mc-url")).to_contain_text("utm_source=linkedin")
        page.fill("#mc-campaign","Kış uçuşları")
        pw.expect(page.locator("#mc-url")).to_contain_text("utm_campaign=kis-ucuslari")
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
        browser.close()
