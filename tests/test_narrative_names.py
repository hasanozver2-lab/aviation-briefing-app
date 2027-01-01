"""A person's name that no source gives must never reach a story, even when the model is sure who holds the office."""
import json

import pytest

from api import narrative

SUMMARY = ("US President Donald Trump has signed new aviation safety legislation into law. Rostec head Sergei Çemezov and "
           "Ryanair’s Michael O’Leary commented.")
BODY = "With the passage of the ROTOR Act and its signing into law, airliners will have to use ADS-B In. " * 8


def story(**changes):
    return {"story_id": "story-1", "headline": "ROTOR Act becomes law", "original_source": {"title": "ROTOR Act becomes law"}, "sources": [],
            "source_description": SUMMARY, "article_body": BODY, "relevance_score": 90, "narrative_status": "pending", **changes}


def fields(**changes):
    return {"headline": "US President signs ROTOR Act", "lead": "President Biden has signed the ROTOR Act into law. Airliners must use ADS-B In.",
            "detailed_analysis": [], "data_points": [], "strategic_impact": "", "market_exposure": [], "why_it_matters": "", **changes}


def run(item, answer):
    calls = []

    def post(items):
        calls.append(items)
        return {"candidates": [{"content": {"parts": [{"text": json.dumps({"stories": [{"story_id": "story-1", **answer}]})}]}}]}
    report = narrative.fill_pending([item], "test-key", 4000, post=post, sleep=lambda _: None)
    return item, report, calls


def test_invented_office_holder_is_removed_but_the_fact_stays():
    item, report, _ = run(story(), fields(detailed_analysis=["Biden praised the families.", "The FAA sets the rules."],
                                          market_exposure=[{"carrier": "FAA", "impact": "Neutral", "details": "Acts on orders of President Joe Biden's office."}]))
    assert item["lead"] == "The President has signed the ROTOR Act into law. Airliners must use ADS-B In."
    assert item["detailed_analysis"] == ["The FAA sets the rules."]
    assert item["market_exposure"][0]["details"] == "Acts on orders of the President's office."
    assert report["names_removed"] == 3


@pytest.mark.parametrize("lead", [
    "US President Donald Trump has signed the act.",
    "President Trump has signed the act.",
    "Rostec CEO Sergey Chemezov welcomed it.",          # Another spelling of a name the source gives
    "Ryanair CEO Michael O'Leary welcomed it.",
    "The Secretary General and the Director General of Civil Aviation agreed.",
    "ICAO's Chief Executive Officer agreed.",
])
def test_names_from_the_source_and_bare_titles_are_untouched(lead):
    item, report, _ = run(story(), fields(lead=lead))
    assert item["lead"] == lead and "names_removed" not in report


@pytest.mark.parametrize("text, expected", [
    ("Finnair CEO Jane Invented resigned.", "Finnair CEO resigned."),
    ("Shares fell after CEO Jane Invented resigned.", "Shares fell after the CEO resigned."),
    ("It named its CEO Jane Invented in May.", "It named its CEO in May."),
    ("The chairman and CEO Jane Invented resigned.", "The chairman and CEO resigned."),
])
def test_sentence_stays_readable_without_the_name(text, expected):
    assert run(story(), fields(lead=text))[0]["lead"] == expected


def test_headline_with_an_invented_name_returns_to_the_source_title():
    item, _, _ = run(story(), fields(headline="Biden Signs ROTOR Act"))
    assert item["headline"] == "ROTOR Act becomes law"


def test_published_story_is_corrected_without_asking_the_model_again():
    stored = story(**fields(), narrative_status="done", narrative_language="en", narrative_generated_at="2027-01-01T08:21:23+00:00")
    report = narrative.fill_pending([stored], "", 4000)
    assert stored["lead"].startswith("The President has signed") and report["calls"] == 0 and report["names_removed"] == 1


def test_short_press_summaries_are_checked_only_while_they_are_known():
    summary = "Miller Industries CEO William Miller will meet investors."
    item, report, _ = run(story(basis="headline_only", source_description=summary, article_body=""), fields(lead="CEO William Miller will meet investors."))
    assert item["lead"] == "CEO William Miller will meet investors." and item["source_description"] == ""
    assert "names_removed" not in narrative.fill_pending([item], "", 4000)
    assert item["lead"] == "CEO William Miller will meet investors."


def test_model_is_told_not_to_add_office_holders():
    assert "office holder" in narrative.SYSTEM_PROMPT
