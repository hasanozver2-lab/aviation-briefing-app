"""Publication dates that a source prints without a year."""

from datetime import datetime, timedelta, timezone

import pytest

from api import _engine

NEW_YEAR = datetime(2027, 1, 1, 6, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("now, text, expected", [
    (NEW_YEAR, "31 Dec", (2026, 12, 31)),
    (NEW_YEAR, "6 November", (2026, 11, 6)),
    (NEW_YEAR, "1 January", (2027, 1, 1)),
    # Asian newsrooms reach the new year while UTC is still on 31 December.
    (datetime(2026, 12, 31, 20, 0, tzinfo=timezone.utc), "1 Jan", (2027, 1, 1)),
    (datetime(2026, 12, 31, 20, 0, tzinfo=timezone.utc), "30 Dec", (2026, 12, 30)),
    (datetime(2028, 3, 1, 6, 0, tzinfo=timezone.utc), "29 Feb", (2028, 2, 29)),
])
def test_a_date_without_a_year_is_the_latest_one_already_reached(monkeypatch, now, text, expected):
    monkeypatch.setattr(_engine, "utc_now", lambda: now)
    assert _engine.parse_published_datetime(text) == datetime(*expected, tzinfo=timezone.utc)


def test_a_date_with_a_year_is_kept_as_written(monkeypatch):
    monkeypatch.setattr(_engine, "utc_now", lambda: NEW_YEAR)
    assert _engine.parse_published_datetime("31 December 2025") == datetime(2025, 12, 31, tzinfo=timezone.utc)


def test_old_yearless_items_stay_out_of_the_new_year_briefing(monkeypatch):
    class Page:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b""

    entries = [{"title": "Singapore Airlines adds flights to Tokyo", "link": "https://example.com/old", "pub_date": "6 Nov"},
               {"title": "Singapore Airlines adds flights to Osaka", "link": "https://example.com/new", "pub_date": "31 Dec"}]
    monkeypatch.setattr(_engine, "utc_now", lambda: NEW_YEAR)
    monkeypatch.setattr(_engine.urllib.request, "urlopen", lambda *args, **kwargs: Page())
    monkeypatch.setattr(_engine, "extract_html_entries", lambda content, source: entries)
    source = {"name": "Singapore Airlines Newsroom", "url": "https://example.com", "fetch_mode": "html", "category_hint": "airline",
              "source_type": "airline_newsroom", "official": True, "airline": "Singapore Airlines"}
    articles, error = _engine._fetch_source_articles(source, NEW_YEAR - timedelta(hours=48), {})
    assert error == ""
    assert [article["link"] for article in articles] == ["https://example.com/new"]
