"""The app is English only: no language switcher, whatever the browser language or an older saved choice says."""

from pathlib import Path
import json
import pytest

PROJECT_DIR = Path(__file__).resolve().parents[1]
INDEX_PATH = PROJECT_DIR / "public" / "index.html"


def test_page_is_english_without_a_language_switcher():
    html = INDEX_PATH.read_text(encoding="utf-8")
    assert '<html lang="en">' in html
    for switcher in ("lang-btn", "data-lang=", "data-drawer-lang="):
        assert switcher not in html


def test_i18n_dictionary_contains_required_keys():
    html = INDEX_PATH.read_text(encoding="utf-8")
    assert "const I18N =" in html
    for key in (
        "nav_briefing",
        "nav_reports",
        "nav_airspace",
        "nav_fleet",
        "nav_calendar",
        "nav_archive",
        "traffic_title",
        "traffic_commercial_today",
        "airspace_intro_title",
        "fleet_intro_title",
        "cal_title",
        "reports_title",
        "mkt_crack_title",
        "btn_share",
    ):
        assert key in html, f"Missing i18n key: {key}"


def test_turkish_browser_and_saved_turkish_choice_still_get_english():
    playwright = pytest.importorskip("playwright.sync_api")
    with playwright.sync_playwright() as engine:
        try:
            browser = engine.chromium.launch(channel="msedge", headless=True)
        except playwright.Error:
            pytest.skip("MS Edge not found")
            return

        page = browser.new_page(viewport={"width": 1280, "height": 800}, locale="tr-TR")
        page.add_init_script("localStorage.setItem('aerobrief_lang', 'tr')")
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))

        from api import airspace_radar, earnings_calendar, fleet_watch

        radar_data = airspace_radar.load_radar(xml_text="")
        cal_data = earnings_calendar.load_calendar()
        fleet_data = fleet_watch.load_fleet_watch()

        mock_payload = {
            "date": "2026-10-21",
            "date_str": "2026-10-21",
            "stories": [],
            "status": "ok",
            "airspace_radar": radar_data,
            "earnings_calendar": cal_data,
            "fleet_watch": fleet_data,
            "market": {},
        }

        page.route("**/api/briefing*", lambda route: route.fulfill(
            status=200,
            content_type="application/json",
            body=json.dumps(mock_payload)
        ))

        index_url = INDEX_PATH.as_uri()
        page.goto(index_url, wait_until="domcontentloaded")
        page.wait_for_selector(".page-nav")

        assert page.evaluate("localStorage.getItem('aerobrief_lang')") == "en"
        assert page.text_content('.page-btn[data-page="briefing"] span') == "Briefing"

        page.click('.page-btn[data-page="airspace"]')
        assert "Aviation Security" in page.text_content(".airspace-intro")

        for name, intro, title in (("fleet", "#stream .fleet-intro", "Fleet, Engine & OEM Delivery Radar"),
                                   ("calendar", "#stream .calendar-intro", "Aviation Earnings & Traffic Calendar")):
            page.click("#menu-btn")
            page.click(f'.drawer-item[data-drawer-page="{name}"]')
            assert title in page.text_content(intro)
        assert "All Events" in page.text_content(".filters")

        browser.close()
        assert not errors, f"Browser errors: {errors}"
