from datetime import datetime, timedelta, timezone

import pytest

from api import entities, market_data, safety_context, social_feed, story_lifecycle
from scripts import collect_social

NOW = datetime(2026, 10, 23, 9, 0, tzinfo=timezone.utc)
CUTOFF = NOW - timedelta(hours=48)
RELEVANCE = story_lifecycle.load_relevance_config()
SELECTION = RELEVANCE["selection"]
COMMENTARY = RELEVANCE["commentary"]
INDEX = entities.EntityIndex.from_csv()


def make_story(headline, event_type=None, score=65.0, source_name="Trade Outlet", source_type="trade_media", url="https://example.com/news/1"):
    story_id = story_lifecycle.stable_story_id(url, headline)
    return {
        "id": story_id,
        "story_id": story_id,
        "headline": headline,
        "event_type": event_type,
        "relevance_score": score,
        "entities": INDEX.find(headline, ""),
        "original_source": {
            "url": url,
            "title": headline,
            "source_name": source_name,
            "source_type": source_type,
            "tier": 1,
            "official": True,
        },
        "sources": [{"name": source_name, "url": url, "title": headline}],
    }


def test_kazakhstan_and_kazandi_do_not_trigger_safety_incident():
    route = market_data.classify_event_type(
        "FlyArystan İstanbul-Aktau Direkt Seferlerine Başladı",
        "Kazakistan merkezli düşük maliyetli taşıyıcı FlyArystan, İstanbul Havalimanı seferlerine başladı ve ödül kazandı.",
    )
    assert route is not None and route["event_type"] == "route_network_change"

    award = market_data.classify_event_type(
        "İGA İstanbul Havalimanı prestijli ödül kazandı",
        "Kazakistan ve Orta Asya bağlantılarında ivme kazandı.",
    )
    assert award is None or award["event_type"] != "safety_incident"


def test_real_turkish_accident_headlines_still_classify_as_safety_incident():
    crash = market_data.classify_event_type("Bölgesel havalimanında uçak kazası: 2 yaralı", "")
    assert crash is not None and crash["event_type"] == "safety_incident"


def test_preparedness_drills_lose_safety_incident_type():
    article = {
        "title": "JFK Airport Conducts Full-Scale Disaster Preparedness Drill",
        "description": "New York John F. Kennedy International Airport carried out a simulated disaster response drill.",
    }
    typed = market_data.classify_event_type(article["title"], article["description"])
    article["event_type"] = typed["event_type"] if typed else None
    article["event_weight"] = typed["event_weight"] if typed else None
    entities.annotate_articles([article], INDEX)
    safety_context.enforce([article])
    assert article["event_type"] is None


def test_executive_appointment_title_beats_body_route_boilerplate():
    result = market_data.classify_event_type(
        "Air Astana Appoints Ibrahim Canliel as CEO Succeeding Peter Foster",
        "The carrier will launch new routes in its summer schedule and add flights across regional hubs.",
    )
    assert result is not None and result["event_type"] == "workforce_hr"


def test_social_media_outlets_are_not_treated_as_official_tier_one_airlines():
    when = (NOW - timedelta(hours=1)).isoformat(timespec="seconds")
    posts = {
        "generated_at": NOW.isoformat(timespec="seconds"),
        "posts": [
            {
                "id": "901",
                "airline": "AirlineGeeks",
                "airline_code": "AG",
                "author": "AirlineGeeks",
                "role": "Commercial Aviation",
                "platform": "X",
                "handle": "AirlineGeeks",
                "text": "United Airlines orders 20 Boeing 787 aircraft",
                "link": "https://x.com/AirlineGeeks/status/901",
                "published_at": when,
            },
            {
                "id": "902",
                "airline": "Aviation Week",
                "airline_code": "AWST",
                "author": "Aviation Week",
                "role": "Aerospace Intelligence",
                "platform": "X",
                "handle": "AviationWeek",
                "text": "Lufthansa secures preferred-bidder status for TAP Air Portugal",
                "link": "https://x.com/AviationWeek/status/902",
                "published_at": when,
            },
            {
                "id": "903",
                "airline": "The Air Current",
                "airline_code": "TAC",
                "author": "The Air Current",
                "role": "Aviation Intelligence",
                "platform": "X",
                "handle": "theaircurrent",
                "text": "RT @jonostrower: 3,409 days from launch order to certification of the 737 Max 10",
                "link": "https://x.com/theaircurrent/status/903",
                "published_at": when,
            },
        ],
    }
    articles, _ = social_feed.collect(NOW, CUTOFF, read_json=lambda _: posts)
    by_source = {item["source"]: item for item in articles}

    ag = by_source["AirlineGeeks on X"]
    assert ag["official"] is False and ag["tier"] == 4 and ag["reliability_weight"] == 0.4 and ag["airline"] == ""

    aw = by_source["Aviation Week on X"]
    assert aw["official"] is False and aw["tier"] == 2 and aw["reliability_weight"] == 0.8 and aw["airline"] == ""

    tac = by_source["The Air Current on X"]
    assert not tac["title"].startswith("RT @") and not tac["description"].startswith("RT @")


def test_collector_skips_text_retweets_without_flag():
    raw_rt = {"id": "555", "text": "RT @jonostrower: Certification achieved", "createdAt": "Fri Oct 23 06:00:00 +0000 2026"}
    assert collect_social.post_fields(raw_rt) is None


@pytest.mark.parametrize("headline, event_type", [
    ("Emirates Marks 35 Years of Operations in Hong Kong", "fleet_orders"),
    ("Emirates Skywards Brings Back ‘Mile-A-Minute’ Campaign", None),
    ("Lufthansa Group Launches First B2C Campaign for Umbrella Brand", None),
    ("Ryanair Celebrates Major Passenger Milestones at Oslo Torp, Madeira, and Bournemouth", None),
    ("Delta Air Lines Hosts 26th Annual DREAM Flight to Support Aviation Talent Pipeline", "community_csr"),
    ("Your next trip is €11 away! ✈️", None),
    ("Qantas Outlines 5 Longest Nonstop Routes Operated by Airbus A380 in 2027", "route_network_change"),
    ("Southwest Airlines Among Stocks Seeing Significant Midday Movement", "capital_markets"),
    ("Katar’dan Eurofighter Typhoon tedarikinde son durum: Türkiye sözleşme taslağını bekliyor", "fleet_orders"),
])
def test_promotional_csr_listicle_and_eurofighter_items_are_excluded_from_list_and_archive(headline, event_type):
    item = make_story(headline, event_type=event_type, score=85.0)
    assert story_lifecycle.is_excluded(item, RELEVANCE)
    assert story_lifecycle.select_stories([item], SELECTION, COMMENTARY) == []


def test_anniversary_headline_with_real_new_route_or_frequency_expansion_is_kept():
    item = make_story(
        "Emirates Marks 35 Years in Hong Kong and Adds Flights with Fourth Daily Service",
        event_type="route_network_change",
        score=75.0,
    )
    assert not story_lifecycle.is_excluded(item, RELEVANCE)
    assert len(story_lifecycle.select_stories([item], SELECTION, COMMENTARY)) == 1


@pytest.mark.parametrize("headline, source_name, url", [
    ("New Route Launches Scheduled for February 2027", "AirlineGeeks on X", "https://x.com/AirlineGeeks/status/1"),
    ("Aircraft Deliveries Scheduled for 2027", "AirlineGeeks on X", "https://x.com/AirlineGeeks/status/2"),
    ("TAKE A LOOK: @united is preparing to open its new concourse", "AirlineGeeks on X", "https://x.com/AirlineGeeks/status/3"),
    ("Moien, Luxembourg 🇱🇺", "Etihad Airways on X", "https://x.com/etihad/status/4"),
    ("A journey to a second chance 🐻", "Etihad Airways on X", "https://x.com/etihad/status/5"),
    ("Data Spotlight Highlights Airline Revenue and Aircraft Orders", "Aviation Week", "https://aviationweek.com/a1"),
    ("Historical Airliner Deliveries Overview", "The Air Current", "https://theaircurrent.com/a2"),
])
def test_vague_teasers_and_social_greetings_are_excluded(headline, source_name, url):
    source_type = "official_social" if " on X" in source_name else "trade_media"
    item = make_story(headline, event_type=None, score=60.0, source_name=source_name, source_type=source_type, url=url)
    assert story_lifecycle.is_excluded(item, RELEVANCE)
    assert story_lifecycle.select_stories([item], SELECTION, COMMENTARY) == []


def test_substantive_social_flash_signals_are_kept():
    kept_items = [
        make_story("Singapore Airlines Cancels Flights Due to Typhoon Champi", event_type=None, score=65.0, source_name="Singapore Airlines on X", source_type="official_social", url="https://x.com/SingaporeAir/status/10"),
        make_story("Korean Air Completes Smart Cargo Terminal at Incheon Airport", event_type=None, score=60.0, source_name="Jon Ostrower on X", source_type="social", url="https://x.com/jonostrower/status/12"),
        make_story("GE Reports Progress in Boeing 787 Engine Shipments", event_type=None, score=60.0, source_name="The Air Current on X", source_type="social", url="https://x.com/theaircurrent/status/11"),
        make_story("Typhoon Champi Disrupts Flights and Drills Near Taiwan", event_type="operations_disruption", score=50.0, source_name="Reuters", source_type="mainstream", url="https://www.reuters.com/business/environment/taiwan-typhoon"),
    ]
    for item in kept_items:
        assert not story_lifecycle.is_excluded(item, RELEVANCE), item["headline"]
    assert len(story_lifecycle.select_stories(kept_items, SELECTION, COMMENTARY)) == 4
