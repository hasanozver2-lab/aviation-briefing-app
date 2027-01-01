"""A story without publisher text is listed as a headline with its link; the model is not asked to fill a page."""

import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from api import _executive_intel, brief_stories

PUBLIC = Path(__file__).resolve().parent.parent / "public"

TITLE = "FAA finalizes deal for potential stake in AI startup Air Space Intelligence"


def story(**fields):
    source = {"title": TITLE, "source_name": "Reuters", "url": "https://example.com/a"}
    return {"story_id": "s1", "headline": TITLE, "lead": "Short feed text.", "narrative_status": "pending",
            "source_description": "", "article_body": "", "original_source": source,
            "sources": [{"name": "Reuters", "title": TITLE, "language": "en"}], **fields}


def split(*stories):
    return [item["story_id"] for item in brief_stories.split_off(list(stories))]


def test_headline_only_and_textless_stories_become_briefs():
    headline_only = story(story_id="a", basis="headline_only", source_description="A feed summary. " * 15)
    textless = story(story_id="b", article_body="Ten words.")
    paid = story(story_id="c", license_status="paid", article_body="Hidden text. " * 50)
    assert split(headline_only, textless, paid) == []
    for item in (headline_only, textless, paid):
        assert item["narrative_status"] == "brief"
        assert item["headline"] == TITLE and item["lead"] == ""


def test_story_with_publisher_text_is_written():
    item = story(article_body="Icelandair exercised four purchase rights. " * 5)
    assert split(item) == ["s1"] and item["narrative_status"] == "pending"


def test_brief_is_written_once_a_source_with_text_arrives():
    item = story(narrative_status="brief", article_body="Icelandair exercised four purchase rights. " * 5)
    assert split(item) == ["s1"] and item["narrative_status"] == "pending"


def test_written_story_is_never_reduced_to_a_brief():
    """A score change sets a written story back to pending; without new text there is nothing to rewrite."""
    done = story(story_id="a", basis="headline_only", narrative_status="done", lead="Written lead.")
    reopened = story(story_id="b", basis="headline_only", narrative_generated_at="2027-01-01T12:00:00+00:00", lead="Written lead.")
    assert split(done, reopened) == ["a"]
    assert reopened["narrative_status"] == "done" and reopened["lead"] == done["lead"] == "Written lead."


def test_turkish_headline_still_needs_the_model():
    """The app is in English, so a Turkish title cannot be shown as it is."""
    title = "Türk Hava Yolları yeni uçak siparişi için görüşmelere başladı"
    source = {"title": title, "source_name": "Bilinmeyen Kaynak", "url": "https://example.com/b"}
    item = story(headline=title, original_source=source, sources=[{"name": "Bilinmeyen Kaynak", "title": title, "language": "tr"}])
    assert split(item) == ["s1"]


def test_thirty_second_digest_prefers_a_written_story():
    brief = story(story_id="brief", narrative_status="brief", lead="", event_type="safety_incident")
    written = story(story_id="written", narrative_status="done", lead="A full lead sentence.", event_type="safety_incident", headline="Written story")
    digest = _executive_intel.build_executive_digest([brief, written])
    assert "Written story" in str(digest["items"][0])
    assert _executive_intel.build_executive_digest([brief])["items"]


def test_briefs_are_listed_after_the_news_and_open_at_the_publisher(launch_chromium):
    playwright = pytest.importorskip("playwright.sync_api")
    written = story(story_id="w", headline="Icelandair orders four jets", narrative_status="done", lead="Icelandair ordered four jets.")
    briefs = [story(story_id=f"b{n}", headline=f"Headline {n}", narrative_status="brief", lead="") for n in range(2)]
    breaking = story(story_id="x", headline="Airport closed", narrative_status="brief", lead="", badges=["breaking"])
    edition = {"date": "2027-01-01", "stories": [*briefs, breaking, written]}

    def serve(route):
        path = urlsplit(route.request.url).path
        if path == "/api/briefing":
            return route.fulfill(body=json.dumps(edition), content_type="application/json")
        file = PUBLIC / ("index.html" if path == "/" else path.lstrip("/"))
        return route.fulfill(path=file) if file.is_file() else route.abort()

    with playwright.sync_playwright() as driver:
        browser = launch_chromium(driver)
        page = browser.new_page(viewport={"width": 1280, "height": 800}, service_workers="block")
        page.set_default_timeout(6000)
        page.route("**/*", serve)
        page.goto("https://reader.test/")
        assert sorted(page.locator(".news-row .headline").all_text_contents()) == ["Airport closed", "Icelandair orders four jets"]
        links = page.locator(".in-brief a")
        assert links.locator(".headline").all_text_contents() == ["Headline 0", "Headline 1"]
        assert links.first.get_attribute("href") == "https://example.com/a"
        assert page.locator(".cover-headline").all_text_contents() == ["Icelandair orders four jets"]
        left = "list => list.getBoundingClientRect().left"
        assert page.locator(".in-brief").evaluate(left) == page.locator(".news-list").evaluate(left)
        browser.close()
