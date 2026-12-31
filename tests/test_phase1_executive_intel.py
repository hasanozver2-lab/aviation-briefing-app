"""Tests for Phase 1: historical memorial filter, rival hub move badges, and 30-second executive digest."""

from datetime import datetime, timezone

import pytest

from api import _executive_intel, safety_context, story_lifecycle

NOW = datetime(2026, 11, 30, 10, 0, tzinfo=timezone.utc)


def test_historical_crash_memorial_is_demoted_from_safety_and_excluded():
    cfg = safety_context.load_config()
    memorial = {
        "title": "Atlasjet Isparta kazasının üzerinden 19 yıl geçti: 57 kişi hayatını kaybetmişti",
        "description": "Isparta'da meydana gelen uçak kazasının yıldönümünde hayatını kaybeden yolcular anıldı.",
        "event_type": "safety_incident",
        "event_weight": 0.95,
        "entities": {"carriers": ["AtlasGlobal"]},
    }
    safety_context.enforce([memorial], cfg)
    assert memorial["event_type"] is None
    assert memorial["context_demoted_from"] == "safety_incident"

    relevance = story_lifecycle.load_relevance_config()
    story = {
        "story_id": "s-memorial",
        "headline": memorial["title"],
        "source_description": memorial["description"],
        "original_source": {"url": "https://havahaber.com/atlasjet-isparta-19-yil", "source_name": "HavaHaber"},
        "sources": [{"name": "HavaHaber", "url": "https://havahaber.com/atlasjet-isparta-19-yil", "title": memorial["title"]}],
    }
    assert story_lifecycle.is_excluded(story, relevance) is True


def test_official_investigation_report_on_past_crash_is_kept():
    cfg = safety_context.load_config()
    investigation = {
        "title": "NTSB releases final report 2 years after the crash of scheduled passenger airliner",
        "description": "Final report details cockpit procedures and airline safety recommendations.",
        "event_type": "safety_incident",
        "event_weight": 0.95,
        "entities": {"carriers": []},
    }
    safety_context.enforce([investigation], cfg)
    assert investigation["event_type"] == "safety_incident"


def test_rival_hub_move_detects_competitor_network_and_fleet_expansions():
    story_gulf = {
        "story_id": "s-qatar",
        "headline": "Qatar Airways adds 4 weekly flights on Doha – Toronto corridor",
        "event_type": "route_network",
        "entities": {"carriers": ["Qatar Airways"]},
        "original_source": {"source_name": "AeroRoutes", "url": "https://www.aeroroutes.com/eng/261130-qr"},
    }
    rm = _executive_intel.detect_rival_hub_move(story_gulf)
    assert rm is not None
    assert rm["carrier"] == "Qatar Airways"
    assert "Transatlantic" in rm["corridor_en"]

    # Home carrier story alone is NOT marked as a rival move
    story_home = {
        "story_id": "s-thy",
        "headline": "Turkish Airlines launches daily flights from Istanbul to Sydney",
        "event_type": "route_network",
        "entities": {"carriers": ["Turkish Airlines"]},
        "original_source": {"source_name": "AeroRoutes", "url": "https://www.aeroroutes.com/eng/261130-tk"},
    }
    assert _executive_intel.detect_rival_hub_move(story_home) is None


def test_executive_digest_builds_three_distinct_pillars_from_verified_stories():
    stories = [
        {
            "story_id": "s-1",
            "headline": "FAA issues emergency airworthiness directive on widebody engine inspections",
            "why_it_matters": "Immediate inspection requirement affects 45 widebody aircraft across major carriers.",
            "event_type": "regulation_policy",
            "level": "critical",
            "data_points": ["45 widebody aircraft"],
            "original_source": {"source_name": "FAA"},
        },
        {
            "story_id": "s-2",
            "headline": "Middle East Airlines takes delivery of first Airbus A321XLR",
            "why_it_matters": "Extends narrowbody range across Europe and Gulf connecting markets.",
            "event_type": "fleet_orders",
            "level": "important",
            "rival_move": {"carrier": "MEA", "group": "gulf", "corridor_tr": "Filo & Kapasite Büyüme Hamlesi", "corridor_en": "Fleet & Capacity Expansion Move"},
            "data_points": ["1st A321XLR"],
            "original_source": {"source_name": "Airbus"},
        },
        {
            "story_id": "s-3",
            "headline": "European passenger traffic rises 6.4% year-on-year in October",
            "why_it_matters": "International transfer hubs led autumn capacity growth.",
            "event_type": "macro_demand",
            "level": "important",
            "data_points": ["+6.4% passenger traffic"],
            "original_source": {"source_name": "ACI EUROPE"},
        },
    ]
    digest = _executive_intel.build_executive_digest(
        stories,
        market={"items": [{"series_id": "brent_spot", "value": 73.4}, {"series_id": "jet_fuel_brent_crack_spread", "value": 18.2}]},
        radar={"do_not_operate_count": 11},
        calendar={"next_highlight": {"entity": "Ryanair Holdings", "days_delta": 3}},
    )
    assert digest["status"] == "ok"
    assert len(digest["items"]) == 3
    assert [item["story_id"] for item in digest["items"]] == ["s-1", "s-2", "s-3"]
    assert digest["rival_move_count"] == 1
    assert "73.40 USD" in digest["pulse_tr"]
    assert "Ryanair Holdings" in digest["pulse_en"]


def _digest_story(story_id, headline, source_name, source_type, event_type="fleet_orders"):
    return {
        "story_id": story_id, "headline": headline, "event_type": event_type,
        "original_source": {"source_name": source_name, "source_type": source_type},
    }


@pytest.mark.parametrize("headline, source_name, source_type", [
    ("The Air Current Launches Interactive Visualization for Historical Airliner Deliveries", "The Air Current", "trade_media"),
    ("Air Current releases a guide for airliner delivery data", "The Air Current", "trade_media"),
    ("Australian Aviation Podcast Analyzes Fuel Crisis", "Australian Aviation", "trade"),
])
def test_digest_skips_a_publisher_promoting_its_own_product(headline, source_name, source_type):
    stories = [
        _digest_story("promo", headline, source_name, source_type),
        _digest_story("news", "AerCap and Air Europa Form Joint Venture for 17 Airbus A350 Aircraft", "PR Newswire", "airline_ir", "partnerships_mna"),
    ]
    digest = _executive_intel.build_executive_digest(stories)
    assert [item["story_id"] for item in digest["items"]] == ["news"]
    assert digest["story_count"] == 2


@pytest.mark.parametrize("headline, source_name, source_type", [
    ("EASA Publishes Easy Access Rules for Air Traffic Controllers", "EASA", "regulator"),
    ("Airbus and Air France-KLM finalise joint venture", "Airbus", "airline_newsroom"),
    ("Istanbul Airport to remain Europe's busiest | Daily Sabah", "Daily Sabah", "mainstream"),
    ("Simple Flyings of the past", "Simple Flying", "trade_media"),
])
def test_digest_keeps_news_that_only_names_its_source(headline, source_name, source_type):
    digest = _executive_intel.build_executive_digest([_digest_story("news", headline, source_name, source_type)])
    assert [item["story_id"] for item in digest["items"]] == ["news"]


def test_digest_is_empty_when_only_promotions_are_left():
    promo = _digest_story("promo", "Simple Flying Podcast Examines Aircraft Orders", "Simple Flying", "trade_media")
    assert _executive_intel.build_executive_digest([promo])["status"] == "empty"


def _digest_pillars(stories):
    return {item["pillar"]: item["story_id"] for item in _executive_intel.build_executive_digest(stories)["items"]}


def test_digest_puts_each_story_under_its_own_heading():
    rival = _digest_story("rival", "LATAM Airlines Enters New Era with First Embraer E195-E2", "KLM Newsroom", "airline_newsroom", None)
    stories = [
        {**rival, "level": "critical", "rival_move": {"carrier": "LATAM"}},
        _digest_story("fine", "FAA Proposes $65,000 Fine Against 21 Air", "Simple Flying", "trade_media", "safety_incident"),
        _digest_story("fuel", "Jet fuel prices ease", "IATA", "regulator", "fuel_energy"),
    ]
    assert _digest_pillars(stories) == {"ops_risk": "fine", "fleet_network": "rival", "commercial_cost": "fuel"}


def test_digest_leaves_a_heading_out_when_no_story_fits_it():
    stories = [
        _digest_story("strike", "easyJet Cancels 280 Flights", "Aviation24", "trade_media", "operations_disruption"),
        _digest_story("fine", "FAA Proposes $65,000 Fine Against 21 Air", "Simple Flying", "trade_media", "safety_incident"),
        _digest_story("untyped", "Women play active role at Istanbul Airport", "Daily Sabah", "mainstream", None),
    ]
    assert _digest_pillars(stories) == {"ops_risk": "strike"}


def test_digest_is_empty_when_no_story_fits_any_heading():
    untyped = _digest_story("untyped", "Women play active role at Istanbul Airport", "Daily Sabah", "mainstream", None)
    assert _executive_intel.build_executive_digest([untyped])["status"] == "empty"
