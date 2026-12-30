"""Regression checks for the offline reader, Pages mirror and unified app endpoint."""
import json
from pathlib import Path
from urllib.parse import urlsplit
import shutil

import pytest

from scripts import build_pages
from tests.test_commercial_gtm import _invoke_index_handler
from tests.test_pages_export import Snapshots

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
        assert response["headers"]["Content-Type"].startswith("text/css" if path.endswith(".css") else "image/jpeg")


def test_mobile_reader_actions():
    playwright = pytest.importorskip("playwright.sync_api")
    executable = shutil.which("chromium") or shutil.which("google-chrome")
    if not executable:
        pytest.skip("Local Chromium required for touch tests")
    edition = {"date_str": "12 May", "stories": [
        {"story_id": key, "headline": title, "level": "important", "region_section": region,
         "original_source": {"source_name": "News"}, "badges": [], "sources": []}
        for key, title, region in [("abc", "New Airbus order", "Europe"), ("def", "Airport report", "Africa")]
    ]}

    def serve(route):
        path = urlsplit(route.request.url).path
        if path == "/api/briefing":
            route.fulfill(body=json.dumps(edition), content_type="application/json")
        elif path == "/":
            route.fulfill(path=PUBLIC / "index.html")
        elif path.startswith("/aviation/"):
            route.fulfill(path=PUBLIC / "aviation" / Path(path).name)
        else:
            route.abort()

    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=executable)
        page = browser.new_page(is_mobile=True, has_touch=True, service_workers="block",
                                viewport={"width": 390, "height": 844})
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
        page.locator("#quick-find").tap()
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
