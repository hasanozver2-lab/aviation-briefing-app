"""Short campaign links open the story directly and give messengers a title and a picture to show."""
import io
import json
from pathlib import Path

import pytest

from api import _short_link as short_link, briefing as vercel_function
from tests.test_commercial_gtm import _invoke_index_handler as invoke

STORY = {"story_id": "story-a3685ebdd6eb", "headline": 'Airline "adds" <b>routes</b>', "lead": "Two new routes & one return.",
         "narrative_status": "done"}
CODE = "lsw00ka3685e"  # LinkedIn, social post, wing photo, 21 January 2026, first six characters of the story


@pytest.fixture(autouse=True)
def edition(monkeypatch):
    asked = []

    def read(date=None, include_low=False, **_):
        asked.append(date)
        return {"date": date, "stories": [STORY]}

    monkeypatch.setattr(short_link.engine, "get_ready_briefing", read)
    return asked


def test_code_carries_channel_day_and_story(edition):
    page = short_link.page(CODE)
    assert edition == ["2026-01-21"]
    target = "/?utm_source=linkedin&utm_medium=social&utm_campaign=aviation-2026-01-21&archive=2026-01-21#story-a3685ebdd6eb"
    assert f"location.replace({json.dumps(target)})" in page
    assert 'property="og:title" content="Airline &quot;adds&quot; &lt;b&gt;routes&lt;/b&gt;"' in page
    assert 'property="og:description" content="Two new routes &amp; one return."' in page
    assert 'property="og:image" content="https://aviation-briefing-app-drvd.vercel.app/aviation/wing.jpg"' in page
    assert 'name="twitter:card" content="summary_large_image"' in page


def test_own_campaign_name_and_qr_are_kept():
    page = short_link.page("iqg00ka3685e", "kis-ucuslari")
    assert "utm_source=instagram&utm_medium=qr&utm_campaign=kis-ucuslari" in page and "/aviation/gate.jpg" in page


def test_link_without_a_story_opens_the_app(edition):
    page = short_link.page("wsw00k")
    assert 'location.replace("/?utm_source=whatsapp&utm_medium=social&utm_campaign=aviation-2026-01-21")' in page
    assert 'content="Aviation Briefing"' in page and edition == []


@pytest.mark.parametrize("code, campaign", [("", ""), ("zzz", ""), ("lsw00k<script>", ""), ("lswzzza3685e", ""), (CODE, "</script><b>"), (CODE, "//evil.example")])
def test_damaged_link_still_opens_the_app_safely(code, campaign):
    page = short_link.page(code, campaign)
    assert page.count("<script>") == 1 and "evil" not in page and "<b>" not in page
    assert 'location.replace("/' in page and 'location.replace("//' not in page


def test_missing_story_or_unreadable_archive_opens_that_day(monkeypatch):
    missing = short_link.page("lsw00kffffff")
    assert "archive=2026-01-21" in missing and "#story" not in missing

    def fail(**_):
        raise OSError("store unavailable")
    monkeypatch.setattr(short_link.engine, "get_ready_briefing", fail)
    assert "archive=2026-01-21" in short_link.page(CODE)


def test_every_server_answers_the_short_address():
    rewrites = json.loads((Path(__file__).parent.parent / "vercel.json").read_text(encoding="utf-8"))["rewrites"]
    assert {"source": "/s/:link", "destination": "/api/briefing?link=:link"} in rewrites
    assert {"source": "/s/:link/:campaign", "destination": "/api/briefing?link=:link&campaign=:campaign"} in rewrites
    result = invoke("GET", f"/s/{CODE}/filo")
    assert result["status"] == 200 and result["headers"]["Content-Type"].startswith("text/html")
    assert b"utm_campaign=filo" in result["body"]

    for path in (f"/api/briefing?link={CODE}&campaign=filo", f"/s/{CODE}/filo?link={CODE}&campaign=filo"):
        request = vercel_function.handler.__new__(vercel_function.handler)
        request.path, request.wfile = path, io.BytesIO()
        request.send_response = request.send_header = lambda *args: None
        request.end_headers = lambda: None
        request.do_GET()
        assert b"utm_campaign=filo" in request.wfile.getvalue()


def test_reader_page_has_a_link_preview():
    html = (Path(__file__).parent.parent / "public" / "index.html").read_text(encoding="utf-8")
    for tag in ('property="og:title"', 'property="og:description"', 'property="og:image"', 'name="twitter:card"'):
        assert tag in html
