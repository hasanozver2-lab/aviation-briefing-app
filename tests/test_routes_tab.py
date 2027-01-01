"""Routes is a main section: it sits in the top menu right after Reports."""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest

PUBLIC = Path(__file__).resolve().parent.parent / "public"
EDITION = {
    "date": "2027-01-01", "stories": [],
    "route_radar": {"total_moves": 13, "counts": {"hub_rival_moves": 2}, "moves": []},
    "flight_traffic": {"status": "ok", "data_type": "measured_official", "metrics": []},
}


@pytest.mark.parametrize("width", [320, 390, 1280])
def test_routes_opens_from_the_menu_next_to_reports(launch_chromium, width):
    playwright = pytest.importorskip("playwright.sync_api")

    def serve(route):
        path = urlsplit(route.request.url).path
        if path == "/api/briefing":
            return route.fulfill(body=json.dumps(EDITION), content_type="application/json")
        file = PUBLIC / ("index.html" if path == "/" else path.lstrip("/"))
        return route.fulfill(path=file) if file.is_file() else route.abort()

    with playwright.sync_playwright() as driver:
        browser = launch_chromium(driver)
        page = browser.new_page(viewport={"width": width, "height": 800}, service_workers="block")
        page.set_default_timeout(6000)
        page.route("**/*", serve)
        page.goto("https://reader.test/")
        buttons = page.locator(".page-nav button")
        labels = buttons.evaluate_all("list => list.map(b => b.querySelector('span').textContent)")
        assert labels == ["Briefing", "Reports", "Routes", "Radar", "Archive", "Saved"]
        boxes = buttons.evaluate_all("list => list.map(b => { const r = b.getBoundingClientRect(); return [r.top, r.left, r.right, b.scrollWidth > b.clientWidth]; })")
        assert len({box[0] for box in boxes}) == 1, "the menu must stay on one line"
        assert boxes[0][1] >= 0 and boxes[-1][2] <= width and not any(box[3] for box in boxes)
        page.click('.page-nav [data-page="routes"]')
        playwright.expect(page.locator('.page-nav [data-page="routes"]')).to_have_attribute("aria-pressed", "true")
        playwright.expect(page.locator("#counts")).to_contain_text("13 route & capacity moves")
        panel = page.evaluate("state.page = 'briefing', renderTrafficPanel(state.data.flight_traffic)")
        assert 'data-page="airspace"' in panel and 'data-page="routes"' not in panel
        browser.close()


def test_page_and_offline_copy_use_the_same_stylesheet_version():
    """An installed app shows its stored stylesheet first, so a changed menu needs a new address."""
    links = [re.search(r"\./aviation/reader\.css[^\"]*", (PUBLIC / name).read_text(encoding="utf-8"))[0] for name in ("index.html", "sw.js")]
    assert links[0] == links[1] and "?v=" in links[0]
