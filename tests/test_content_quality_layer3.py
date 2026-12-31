import json
from datetime import datetime, timezone

import pytest

from api import _engine, feed_discovery as fd, narrative

NOW = datetime(2026, 10, 23, 9, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("junk", [
    "2026",
    "2025",
    "2026 - 2045",
    "2026-2032",
    "Autumn 2026",
    "summer 2026",
    "Northern winter 2026/27",
    "late-Oct 2026",
    "February 2027",
    "Oct. 22, 2026",
    "October 20, 2026",
    "15 December 2027",
    "21 October",
    "18 Eylül-15 Ekim",
    "1HNS27",
    "NW26",
    "25OCT26",
    "03DEC26",
    "787",
    "737-800",
    "A350-900",
    "Airbus 320",
    "Airbus A320ceo/320neo",
    "EK068",
    "SQ876",
    "FS7625",
    "18-page",
    "19th year",
    "26th",
    "200th",
    "third consecutive year",
    "2",
    "174-seater",
])
def test_junk_dates_years_timetable_codes_and_bare_models_are_rejected_from_data_points(junk):
    assert narrative.is_junk_data_point(junk), junk
    assert narrative.clean_data_points([junk]) == []


@pytest.mark.parametrize("kpi", [
    "42,060 new aircraft",
    "317 Boeing aircraft",
    "63 airlines",
    "2.7%",
    "nearly 80%",
    "over 25%",
    "€50M",
    "€4.1 million",
    "12,5 milyon yolcu",
    "yüzde 86",
    "284 ton yakıt tasarrufu",
    "59,000 possible connections",
    "226 destinations",
    "3 weekly flights",
    "20 routes",
    "174-seater A321neo layout",
])
def test_genuine_quantified_kpis_are_kept_in_data_points(kpi):
    assert not narrative.is_junk_data_point(kpi), kpi
    assert narrative.clean_data_points([kpi]) == [kpi]


def test_rss_content_encoded_wins_over_short_description_teaser():
    xml_bytes = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
      <channel>
        <item>
          <title>Airline expands hub capacity</title>
          <link>https://example.com/hub</link>
          <pubDate>Fri, 23 Oct 2026 08:00:00 +0000</pubDate>
          <description>Short teaser only.</description>
          <content:encoded><![CDATA[<p>Airline adds 14 weekly frequencies and 4,200 weekly seats with an 86% target load factor.</p>]]></content:encoded>
        </item>
      </channel>
    </rss>"""
    _, fd_items = fd.parse_feed(xml_bytes)
    assert "4,200 weekly seats" in fd_items[0].summary

    entries = _engine.parse_feed_entries(xml_bytes)
    _, _, desc, _ = _engine.entry_values(entries[0])
    assert "4,200 weekly seats" in desc


def test_narrative_request_prefers_full_article_body_and_passes_corroborating_headlines():
    story = {
        "story_id": "s-multi",
        "headline": "American Airlines Q3 Results",
        "original_source": {"title": "American Airlines Achieves Record Revenue", "source_name": "AA Newsroom"},
        "source_description": "Short excerpt.",
        "article_body": "American Airlines posted Q3 revenue of $13.7 billion (+3.2% YoY) while unit fuel cost rose 11%.",
        "source_count": 2,
        "sources": [
            {"name": "AA Newsroom", "title": "American Airlines Achieves Record Revenue"},
            {"name": "WSJ", "title": "American Airlines Sees Quarterly Loss of $140M as Fuel Costs Rise"},
        ],
    }
    req = narrative.build_request_items([story], 2400)[0]
    assert "$13.7 billion" in req["description"]
    assert req["corroborating_headlines"] == [
        "AA Newsroom: American Airlines Achieves Record Revenue",
        "WSJ: American Airlines Sees Quarterly Loss of $140M as Fuel Costs Rise",
    ]

    # Numbers present in a corroborated headline ($140M) must pass grounding!
    def fake_post(items):
        produced = [{
            "story_id": "s-multi",
            "headline": "American Airlines Posts $13.7B Revenue and $140M Quarterly Loss",
            "lead": "RT @reporter: American Airlines recorded $13.7 billion in Q3 revenue alongside a $140M loss.",
            "detailed_analysis": ["Revenue reached $13.7 billion (+3.2%).", "Fuel cost pressure drove a $140M net loss."],
            "data_points": ["$13.7 billion", "3.2%", "11%", "$140M", "2026", "787"],
            "strategic_impact": "Margin compression despite strong demand.",
            "market_exposure": [],
            "why_it_matters": "Fuel headwinds offset top-line record.",
        }]
        return {"candidates": [{"content": {"parts": [{"text": json.dumps({"stories": produced})}]}}]}

    narrative.fill_pending([story], "key", 2400, post=fake_post, sleep=lambda _: None, now=NOW)
    assert not story["lead"].startswith("RT @")
    assert story["data_points"] == ["$13.7 billion", "3.2%", "11%", "$140M"]
