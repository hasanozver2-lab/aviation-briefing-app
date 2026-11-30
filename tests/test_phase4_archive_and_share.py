"""Tests for Phase 4: multi-day archive search and executive share UI contracts."""

from datetime import datetime, timezone
from pathlib import Path

import pytest

from api import _archive_search, _engine

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
PROJECT_DIR = Path(__file__).resolve().parents[1]


def test_multi_day_archive_search_matches_turkish_and_english_and_dedupes():
    fake_store = {
        "briefings/latest.json": {
            "date": "2026-11-30",
            "stories": [
                {
                    "story_id": "s-xlr",
                    "headline": "Middle East Airlines takes delivery of first Airbus A321XLR",
                    "lead": "MEA expands narrowbody range across Gulf and Europe.",
                    "relevance_score": 72,
                    "first_seen_at": "2026-11-30T08:00:00+00:00",
                    "published_at_iso": "2026-11-30T07:30:00+00:00",
                    "original_source": {"source_name": "Airbus", "url": "https://www.airbus.com/en/newsroom/mea-xlr"},
                    "sources": [{"name": "Airbus", "url": "https://www.airbus.com/en/newsroom/mea-xlr", "title": "MEA A321XLR"}],
                    "entities": {"aircraft": ["A321XLR"], "carriers": ["Middle East Airlines"]},
                }
            ],
        },
        "briefings/2026-11-28.json": {
            "date": "2026-11-28",
            "stories": [
                {
                    "story_id": "s-xlr",
                    "headline": "Middle East Airlines takes delivery of first Airbus A321XLR",
                    "relevance_score": 65,
                    "first_seen_at": "2026-11-28T09:00:00+00:00",
                    "original_source": {"source_name": "Airbus", "url": "https://www.airbus.com/en/newsroom/mea-xlr"},
                    "sources": [{"name": "Airbus", "url": "https://www.airbus.com/en/newsroom/mea-xlr", "title": "MEA A321XLR"}],
                },
                {
                    "story_id": "s-ist",
                    "headline": "İGA İstanbul Havalimanı yolcu trafiğinde Avrupa liderliğini korudu",
                    "relevance_score": 68,
                    "first_seen_at": "2026-11-28T10:00:00+00:00",
                    "original_source": {"source_name": "Tolga Özbek Havacılık", "url": "https://tolgaozbek.com/iga-lider"},
                    "sources": [{"name": "Tolga Özbek Havacılık", "url": "https://tolgaozbek.com/iga-lider", "title": "İGA lider"}],
                },
            ],
        },
    }

    res_xlr = _engine.search_briefing_archive("a321xlr", days=7, now=NOW, reader=lambda p: fake_store.get(p))
    assert res_xlr["status"] == "ok"
    assert res_xlr["days_scanned"] == 2
    assert res_xlr["total_matches"] == 1  # deduplicated across days, keeping highest score
    assert res_xlr["stories"][0]["story_id"] == "s-xlr"
    assert res_xlr["stories"][0]["archive_date"] == "2026-11-30"

    # Turkish dotted capital İ folds cleanly to match lowercase "istanbul"
    res_ist = _engine.search_briefing_archive("istanbul havalimanı", days=7, now=NOW, reader=lambda p: fake_store.get(p))
    assert res_ist["total_matches"] == 1
    assert res_ist["stories"][0]["story_id"] == "s-ist"
    assert res_ist["stories"][0]["archive_date"] == "2026-11-28"


def test_short_archive_query_raises_value_error():
    with pytest.raises(ValueError):
        _archive_search.search_archives("a", days=30, now=NOW, reader=lambda p: None)


def test_ui_has_archive_search_and_executive_share_controls():
    html = (PROJECT_DIR / "public" / "index.html").read_text(encoding="utf-8")
    for needle in (
        'id="archive-search-form"',
        'id="archive-search-input"',
        'id="archive-search-days"',
        "function runArchiveSearch",
        "function formatStoryExecText",
        "function formatBriefingExecText",
        "whatsapp://send?text=",
        "mailto:?subject=",
    ):
        assert needle in html, needle
