"""Regression checks for the offline reader, Pages mirror and unified app endpoint."""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from scripts import build_pages
from tests.conftest import LOOK_LIKE_A_PERSON
from tests.test_commercial_gtm import _invoke_index_handler
from tests.test_pages_export import Snapshots
from tests.test_ui_contract import contrast

PUBLIC = Path(__file__).resolve().parents[1] / "public"


def test_reader_assets_reach_all_distributions(tmp_path):
    build_pages.build(tmp_path, Snapshots())
    sw = (PUBLIC / "sw.js").read_text(encoding="utf8")
    for asset in (PUBLIC / "aviation").iterdir():
        path = asset.relative_to(PUBLIC).as_posix()
        assert "./" + path in sw
        assert (tmp_path / path).read_bytes() == asset.read_bytes()
        response = _invoke_index_handler("GET", "/" + path)
        assert response["status"] == 200 and response["body"] == asset.read_bytes()
        assert response["headers"]["Content-Type"].startswith({".css": "text/css", ".jpg": "image/jpeg", ".png": "image/png"}[asset.suffix])


def test_mobile_reader_actions(launch_chromium):
    playwright = pytest.importorskip("playwright.sync_api")
    edition = {"date_str": "12 May", "stories": [
        {"story_id": key, "headline": title, "level": "important", "region_section": region,
         "original_source": {"source_name": "News"}, "badges": [], "sources": []}
        for key, title, region in [("abc", "New Airbus order", "Europe"), ("def", "Airport report", "Africa")]
    ]}

    events = []

    def serve(route):
        path = urlsplit(route.request.url).path
        if path == "/api/briefing":
            if route.request.method == "POST":
                body = route.request.post_data_json
                if body.get("story"):
                    events.append(body["story"])
                return route.fulfill(json={"ok": True, "stored": True, "counted": True, "day": "2026-12-31"})
            route.fulfill(body=json.dumps(edition), content_type="application/json")
        elif path == "/":
            route.fulfill(path=PUBLIC / "index.html")
        elif path.startswith("/aviation/"):
            route.fulfill(path=PUBLIC / "aviation" / Path(path).name)
        else:
            route.abort()

    with playwright.sync_playwright() as driver:
        browser = launch_chromium(driver)
        page = browser.new_page(is_mobile=True, has_touch=True, service_workers="block",
                                viewport={"width": 390, "height": 844})
        page.add_init_script(LOOK_LIKE_A_PERSON)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.set_default_timeout(6000)
        page.route("**/*", serve)
        page.goto("https://reader.test/")
        page.locator(".cover .bookmark").first.tap()
        page.locator("#quick-saved").tap()
        assert page.locator(".news-item").count() == 1
        page.locator(".news-row").tap()
        playwright.expect(page.locator("#art-body h1")).to_have_text("New Airbus order")
        page.locator("#art-save").tap()
        page.locator("#art-back").tap()
        playwright.expect(page.locator(".news-item")).to_have_count(0)
        page.locator('.page-nav [data-page="briefing"]').tap()
        page.locator(".news-row").first.tap()
        playwright.expect(page.locator("#art-body h1")).to_have_text("New Airbus order")
        page.locator("#art-next").tap()
        playwright.expect(page.locator("#art-body h1")).to_have_text("Airport report")
        page.keyboard.press("ArrowDown")  # No next story, so no additional event.
        page.locator("#art-prev").tap()
        playwright.expect(page.locator("#art-body h1")).to_have_text("New Airbus order")
        page.locator("#art-back").tap()
        page.locator("#quick-find").tap()
        assert sorted(events) == ["abc", "def"]  # Moving back and forth opens each story once per session.
        page.locator("#find-input").fill("airport")
        playwright.expect(page.locator(".headline")).to_have_text("Airport report")
        page.locator("#find-cancel").tap()
        page.locator('[data-filter="Africa"]').tap()
        playwright.expect(page.locator(".headline")).to_have_text("Airport report")
        for width in (320, 390, 768, 1120, 1366):
            page.set_viewport_size({"width": width, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert not errors
        browser.close()


def test_share_install_offline_and_latest_publications(launch_chromium):
    playwright = pytest.importorskip("playwright.sync_api")
    stories = [
        {"headline": title, "story_id": key, "published_at_iso": date, "is_strategic_report": report,
         "original_source": {"source_name": "Publisher", "url": "https://example.org/" + key}}
        for key, title, date, report in [
            ("top", "Top news", "2025-01-01", False),
            ("new", "Latest news", "2025-01-02", False),
            ("library", "Unknown date", "", True),
            ("report", "New report", "2025-01-02", True)]
    ]
    data = {"stories": stories, "verification_pending_stories": [{"story_id": "pending", "headline": "Unchecked"}]}

    def serve(route):
        path = urlsplit(route.request.url).path
        if path == "/api/briefing":
            route.fulfill(json=data)
        elif path == "/":
            route.fulfill(path=PUBLIC / "index.html")
        elif path.startswith("/aviation/"):
            route.fulfill(path=PUBLIC / "aviation" / Path(path).name)
        else:
            route.abort()

    with playwright.sync_playwright() as driver:
        browser = launch_chromium(driver)
        page = browser.new_page(service_workers="block", viewport={"width": 375, "height": 812},
                                locale="tr-TR")  # sharing stays in English on a Turkish phone
        page.set_default_timeout(6000)
        page.route("**/*", serve)
        page.add_init_script("""navigator.canShare = data => !!data.files;
            navigator.share = async data => { window.sharedName = data.files[0].name; };""")
        page.goto("https://reader.test/?sensitive=private")
        assert page.locator(".headline").first.inner_text() == "Latest news"
        page.locator("#sort-news").select_option("top")
        page.locator("#btn-share").click()
        assert page.locator("#manual-link").input_value() == "https://aviation-briefing-app-drvd.vercel.app/"
        assert page.locator("#install-app").is_hidden()
        page.evaluate("""() => {
            const event = new Event("beforeinstallprompt", {cancelable:true});
            event.prompt = async () => { window.didPrompt = true; };
            dispatchEvent(event);
        }""")
        page.locator("#install-app").click()
        assert page.evaluate("window.didPrompt") and page.locator("#install-app").is_hidden()
        playwright.expect(page.locator("#share-app")).to_have_text("Share QR")
        playwright.expect(page.locator("#drawer-share")).to_have_text("Share QR & downloads")
        playwright.expect(page.locator("#share-heading")).to_have_text("Share Aviation Briefing")
        page.locator("#share-app").click()
        assert page.evaluate("window.sharedName") == "AviationBriefing-QR.png"
        with page.expect_download() as download:
            page.locator("#download-issue").click()
        text = download.value.path().read_text(encoding="utf-8")
        assert "New report" in text and "Latest news" in text
        assert "Unchecked" not in text and "private" not in text and "<script" not in text
        page.keyboard.press("Escape")
        page.locator('.page-nav [data-page="reports"]').click()
        assert page.locator(".release-open").first.inner_text() == "New report"
        assert "Date not confirmed" in page.locator(".release-info").last.inner_text()
        assert page.locator(".release-links a").first.get_attribute("href") == "https://example.org/report"
        browser.close()


AA_BODY_TEXT = 4.5


def _palette(selector):
    """Colour tokens declared by the first block for this selector in the reader stylesheet."""
    css = (PUBLIC / "aviation" / "reader.css").read_text(encoding="utf-8")
    block = css.split(selector + " {", 1)[1].split("}", 1)[0]
    colours = dict(re.findall(r"--([\w-]+):(#[0-9a-fA-F]{3,6});", block))
    return {name: value if len(value) == 7 else "#" + "".join(c * 2 for c in value[1:]) for name, value in colours.items()}


@pytest.mark.parametrize("selector", [":root", 'html[data-theme="dark"]'])
def test_reader_palette_keeps_text_readable(selector):
    colours = _palette(selector)
    for text in ("ink", "body", "muted", "faint", "accent"):
        for surface in ("bg", "paper-2"):
            assert contrast(colours[text], colours[surface]) >= AA_BODY_TEXT, (text, surface)


def test_routes_read_as_a_leg_and_badges_as_sentences(launch_chromium):
    playwright = pytest.importorskip("playwright.sync_api")

    def serve(route):
        asset = PUBLIC / (urlsplit(route.request.url).path.lstrip("/") or "index.html")
        route.fulfill(path=asset) if asset.is_file() else route.abort()

    with playwright.sync_playwright() as driver:
        page = launch_chromium(driver).new_page(service_workers="block")
        page.route("**/*", serve)
        page.goto("https://reader.test/")
        badges = page.evaluate("""() => ["🔴 CRITICAL AOG", "NEW ROUTE", "NO FLY BELOW FL260", "This week (4d)", null].map(plainBadge)""")
        assert badges == ["Critical AOG", "New route", "No fly below FL260", "This week (4d)", ""]
        legs = page.evaluate("""() => ["Durban – Cape Town", "Seo De Urgel – Palma de Mallorca", "DAR – VKO – ZNZ", "<b>Hub</b> network"]
            .map(pair => { const box = document.createElement("div"); box.innerHTML = routePairHtml(pair);
                           return [box.textContent, box.firstChild.className, box.querySelectorAll("b").length]; })""")
        assert legs == [["Durban – Cape Town", "route-pair-title is-leg", 0],
                        ["Seo De Urgel – Palma de Mallorca", "route-pair-title is-leg is-long", 0],
                        ["DAR – VKO – ZNZ", "route-pair-title", 0],
                        ["<b>Hub</b> network", "route-pair-title", 0]]
