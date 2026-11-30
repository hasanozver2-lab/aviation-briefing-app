import copy
from datetime import datetime, timedelta, timezone

from api import _engine, clustering, entities, market_data, story_lifecycle

INDEX = entities.EntityIndex.from_csv()
CONFIG = clustering.load_clustering_config()
BADGES = story_lifecycle.load_badges_config()
NOW = datetime(2026, 10, 23, 9, 0, tzinfo=timezone.utc)
HOUR = 3600
BASE_TS = int(NOW.timestamp())


def make_article(title, source="Wire", hours=0, reliability=0.8, official=False, basis=None, description="", body=""):
    typed = market_data.classify_event_type(title, description) or {}
    item = {
        "title": title,
        "description": description,
        "article_body": body or description,
        "source": source,
        "source_type": "regulator" if official else "trade_media",
        "link": f"https://{source.lower().replace(' ', '')}.example/{abs(hash(title))}",
        "timestamp": BASE_TS + hours * HOUR,
        "pub_date": "23 Oct 09:00",
        "reliability_weight": reliability,
        "official": official,
        "tier": 1 if official else 2,
        "event_type": typed.get("event_type"),
        "event_weight": typed.get("event_weight"),
        "entities": INDEX.find(title, description),
    }
    if basis:
        item["basis"] = basis
    return item


def test_boeing_737_max_10_hyphen_and_dash_variants_cluster_into_one_story():
    articles = [
        make_article(
            "3,409 days from launch order at the Paris Air Show in June 2017 to certification of the 737 Max 10 in October 2026",
            source="The Air Current on X",
            reliability=0.8,
            basis="headline_only",
        ),
        make_article(
            "Boeing 737-10 Earns FAA Type Certification",
            source="Aviation Week on X",
            hours=1,
            reliability=0.8,
            basis="headline_only",
            description="The FAA has granted type certification to the Boeing 737-10, clearing the final member of the MAX family.",
        ),
        make_article(
            "Federal Aviation Administration Issues Certification for Boeing 737 MAX-10",
            source="FAA",
            hours=2,
            reliability=1.0,
            official=True,
            description="The Federal Aviation Administration officially issued type certification for the Boeing 737 MAX-10 aircraft following flight testing.",
        ),
    ]
    clusters = clustering.cluster_articles(articles, CONFIG)
    assert clusters == [[0, 1, 2]]

    reps = story_lifecycle.cluster_representatives(articles)
    assert len(reps) == 1 and reps[0]["source"] == "FAA" and "basis" not in reps[0]


def test_full_press_release_wins_representative_over_earlier_official_tweet():
    tweet = make_article(
        "Delta adds 12 new transatlantic routes for summer",
        source="Delta Air Lines on X",
        hours=0,
        reliability=1.0,
        official=True,
        basis="headline_only",
    )
    release = make_article(
        "Delta Air Lines adds 12 new transatlantic routes for summer schedule",
        source="Delta News Hub",
        hours=1,
        reliability=1.0,
        official=True,
        description="Full newsroom release with seat counts, frequencies and ASK growth.",
    )
    reps = story_lifecycle.cluster_representatives([tweet, release])
    assert len(reps) == 1 and reps[0]["source"] == "Delta News Hub" and "basis" not in reps[0]


def test_same_carrier_quarterly_earnings_from_newsroom_and_wire_merge_while_unrelated_stays_separate():
    aa_pr = make_article(
        "American Airlines Achieves Record Revenue Despite High Fuel Costs",
        source="American Airlines Newsroom",
        reliability=1.0,
        official=True,
        description="American Airlines reported Q3 quarterly financial results with record revenue of $13.7B.",
    )
    aa_wsj = make_article(
        "American Airlines Sees Another Quarterly Loss as Fuel Costs Rise",
        source="The Wall Street Journal",
        hours=2,
        reliability=0.8,
        basis="headline_only",
    )
    aa_route = make_article(
        "American Airlines Launches New Nonstop Service to Naples",
        source="AeroRoutes",
        hours=3,
        reliability=0.8,
    )
    clusters = clustering.cluster_articles([aa_pr, aa_wsj, aa_route], CONFIG)
    assert clusters == [[0, 1], [2]]


def test_cross_run_archive_merges_semantic_duplicates_and_upgrades_headline_only_to_full():
    first_art = make_article(
        "Boeing 737-10 Earns FAA Type Certification",
        source="Aviation Week on X",
        hours=0,
        reliability=0.8,
        basis="headline_only",
        description="FAA certifies the 737-10.",
    )
    first_story = _engine.build_candidate_story(first_art, 1)
    story_lifecycle.enrich_stories([first_story], [first_art])
    first_story["narrative_status"] = "done"
    first_story["lead"] = "Short tweet summary."

    day_t0 = story_lifecycle.build_day(
        None,
        None,
        {"daily": {"mode": "daily", "status": "ok", "stories": [first_story], "market": {}}},
        NOW,
        BADGES,
    )
    assert len(day_t0["stories"]) == 1 and day_t0["stories"][0].get("basis") == "headline_only"

    later_art = make_article(
        "Federal Aviation Administration Issues Certification for Boeing 737 MAX-10",
        source="FAA",
        hours=2,
        reliability=1.0,
        official=True,
        description="Official FAA certification statement with full operational conditions and seating limit.",
        body="Full FAA press release body with 230-seat maximum and fleet details.",
    )
    later_story = _engine.build_candidate_story(later_art, 1)
    story_lifecycle.enrich_stories([later_story], [later_art])

    day_t1 = story_lifecycle.build_day(
        day_t0,
        None,
        {"daily": {"mode": "daily", "status": "ok", "stories": [later_story], "market": {}}},
        NOW + timedelta(hours=3),
        BADGES,
    )
    assert len(day_t1["stories"]) == 1
    merged = day_t1["stories"][0]
    assert "basis" not in merged
    assert merged["source_count"] == 2
    assert merged["original_source"]["source_name"] == "FAA"
    assert "230-seat" in merged["article_body"]
    assert merged["narrative_status"] == "pending"

    # A subsequent headline_only tweet must NOT downgrade the full-mode story back to headline_only
    third_art = make_article(
        "3,409 days from launch order to certification of the 737 Max 10",
        source="The Air Current on X",
        hours=3,
        reliability=0.8,
        basis="headline_only",
    )
    third_story = _engine.build_candidate_story(third_art, 1)
    story_lifecycle.enrich_stories([third_story], [third_art])
    day_t2 = story_lifecycle.build_day(
        day_t1,
        None,
        {"daily": {"mode": "daily", "status": "ok", "stories": [third_story], "market": {}}},
        NOW + timedelta(hours=6),
        BADGES,
    )
    assert len(day_t2["stories"]) == 1
    final = day_t2["stories"][0]
    assert "basis" not in final
    assert final["source_count"] == 3
    assert final["original_source"]["source_name"] == "FAA"
