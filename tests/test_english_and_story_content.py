"""Tests for Executive Brief story content quality and 100% English application rules."""

import json
from datetime import datetime, timezone
from pathlib import Path

from api import _engine, language, narrative, story_lifecycle

NOW = datetime(2026, 12, 1, 8, 30, tzinfo=timezone.utc)
PROJECT_DIR = Path(__file__).resolve().parents[1]


def test_spelled_out_cardinal_numbers_are_kept_while_hallucinated_numbers_are_dropped():
    story_item = {
        "story_id": "s-latam",
        "relevance_score": 78.0,
        "narrative_status": "pending",
        "headline": "LATAM prepares E195-E2 entry",
        "original_source": {"title": "LATAM prepares E195-E2 entry", "source_name": "Flightradar24"},
        "source_description": "LATAM has received six factory-new Embraer E195-E2 jets from a firm order of twenty aircraft.",
        "source_count": 1,
        "first_seen_at": "2026-12-01T07:00:00+00:00",
    }

    def fake_post(items):
        produced = [{
            "story_id": "s-latam",
            "headline": "LATAM Inducts First 6 Embraer E195-E2 Jets Under 20-Aircraft Order",
            "lead": "LATAM has taken delivery of its first 6 factory-new Embraer E195-E2 aircraft as part of a 20-jet firm order. It did not order 999 jets.",
            "detailed_analysis": [
                "Initial 6 E195-E2 jets were delivered factory-new ahead of commercial service entry.",
                "Unverified claim of 999 routes is dropped.",
            ],
            "data_points": ["6 E195-E2 delivered", "20 E195-E2 firm order", "3 weekly", "160-seater", "999 fake"],
            "strategic_impact": "Introduces modern regional narrowbody gauge across secondary South American markets.",
            "market_exposure": [{"carrier": "LATAM", "impact": "Positive", "details": "Adds 6 new E195-E2 aircraft."}],
            "why_it_matters": "Marks LATAM's first Embraer narrowbody fleet induction.",
        }]
        return {"candidates": [{"content": {"parts": [{"text": json.dumps({"stories": produced})}]}}]}

    report = narrative.fill_pending([story_item], "test-key", 1600, post=fake_post, sleep=lambda _: None, now=NOW)
    assert report["narrated"] == 1
    assert story_item["narrative_version"] == narrative.NARRATIVE_SCHEMA_VERSION
    assert story_item["narrative_language"] == "en"
    assert "6 Embraer E195-E2" in story_item["headline"]
    assert "first 6 factory-new" in story_item["lead"]
    assert "999" not in story_item["lead"]
    assert len(story_item["detailed_analysis"]) == 1
    # Contextless fragments ("3 weekly", "160-seater") and hallucinated "999 fake" are removed
    assert story_item["data_points"] == ["6 E195-E2 delivered", "20 E195-E2 firm order"]


def test_turkish_source_story_targets_english_and_strips_rss_boilerplate():
    cleaned = _engine.clean_html("Published at 0530PCT / 1230GMT 29NOV26 China Southern plans 2 weekly flights. The post Route News appeared first on Simple Flying.")
    assert cleaned == "China Southern plans 2 weekly flights."

    tr_story = {
        "story_id": "s-tr",
        "headline": "Fugo Yer Hizmetleri faaliyetlerini durduruyor",
        "sources": [{"name": "HavaHaber", "url": "https://havahaber.com/fugo", "title": "Fugo", "language": "tr"}],
        "original_source": {"source_name": "HavaHaber", "url": "https://havahaber.com/fugo", "title": "Fugo"},
    }
    assert language.story_language(tr_story) == "en"


def test_ui_is_strictly_english_and_renders_analysis_without_data_points():
    html = (PROJECT_DIR / "public" / "index.html").read_text(encoding="utf-8")
    for removed in (
        'class="lang-switch"',
        "drawer-lang-strip",
        "Haberdeki Veriler",
        "Veri Analizi &amp; Çıkarımlar",
        "Sektörel Etki:",
        "Sektör Radarı (Kısa Sinyal):",
        "TR · Türkçe",
    ):
        assert removed not in html, f"Residual Turkish UI element found: {removed}"
    assert "const hasDataPoints = Array.isArray(s.data_points) && s.data_points.length > 0;" in html
    assert "(hasDataPoints || hasAnalysis)" in html
    assert "Publisher Release Excerpt" in html
    assert 'const state = { uiLang: "en"' in html
