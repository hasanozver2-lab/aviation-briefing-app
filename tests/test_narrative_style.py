"""Story texts say something concrete, stay as long as their source allows and do not repeat themselves."""

import json

import pytest

from api import narrative, narrative_style


def story(text="Emirates restores its seventh daily Heathrow flight.", source_type="trade_media", publisher="AeroRoutes", **extra):
    return {
        "story_id": "story-1", "headline": "Emirates Heathrow changes", "source_description": text, "article_body": text, "narrative_status": "pending",
        "original_source": {"title": "Emirates Heathrow changes", "source_name": publisher, "source_type": source_type}, **extra,
    }


def fields(**extra):
    return {"headline": "H", "lead": "Emirates restores its seventh daily Heathrow flight on 1 February.", "detailed_analysis": [], "data_points": [],
            "strategic_impact": "", "market_exposure": [], "why_it_matters": "", **extra}


@pytest.mark.parametrize("length,expected", [(120, "short"), (599, "short"), (600, "medium"), (1999, "medium"), (2000, "long"), (9000, "long")])
def test_the_request_tells_the_model_how_much_it_has_to_work_with(length, expected):
    item = narrative.build_request_items([story("x" * length)], 6000)[0]
    assert item["source_length"] == expected


@pytest.mark.parametrize("text,limit", [("x" * 300, 2), ("x" * 1000, 4), ("x" * 5000, 5)])
def test_a_short_source_cannot_become_a_long_list(text, limit):
    bullets = [f"Fact number {word} about the airline" for word in ("alpha", "bravo", "charlie", "delta", "echo", "foxtrot")]
    clean = narrative_style.tidy(fields(detailed_analysis=bullets), story(text), narrative.source_length(text))
    assert clean["detailed_analysis"] == bullets[:limit]


@pytest.mark.parametrize("sentence", [
    "The adjustment of growth expectations highlights the sensitivity of the network to external volatility.",
    "This strike underscores the vulnerability of airport operations to labour disputes.",
    "Standardized capacity data provides essential visibility into domestic yield environments.",
])
def test_a_takeaway_without_a_fact_is_left_out(sentence):
    clean = narrative_style.tidy(fields(why_it_matters=sentence, strategic_impact=sentence), story(), "short")
    assert clean["why_it_matters"] == clean["strategic_impact"] == ""


@pytest.mark.parametrize("sentence", [
    "Airlines that planned on 2.7% growth now face 1.7%.",
    "Passengers on the Heathrow route regain an evening departure.",
])
def test_a_takeaway_with_a_figure_or_a_name_stays(sentence):
    assert narrative_style.tidy(fields(why_it_matters=sentence), story(), "short")["why_it_matters"] == sentence


def test_a_bullet_that_repeats_the_lead_is_removed():
    clean = narrative_style.tidy(fields(detailed_analysis=[
        "Emirates restores its seventh daily Heathrow flight on 1 February.", "The flight uses a Boeing 777-300ER from Terminal 3."]), story(), "medium")
    assert clean["detailed_analysis"] == ["The flight uses a Boeing 777-300ER from Terminal 3."]


@pytest.mark.parametrize("publisher,source_type,kept", [("OAG", "trade_media", False), ("IATA Press Room", "regulator", False), ("Ryanair Newsroom", "airline_newsroom", True), ("Airbus Press Releases", "oem", True)])
def test_a_publisher_is_affected_only_by_news_about_itself(publisher, source_type, kept):
    name = publisher.split()[0]
    exposure = [{"carrier": name, "impact": "Neutral", "details": "Published a report."}, {"carrier": "Emirates", "impact": "Positive", "details": "Adds a flight."}]
    clean = narrative_style.tidy(fields(market_exposure=exposure), story(publisher=publisher, source_type=source_type), "short")
    assert [item["carrier"] for item in clean["market_exposure"]] == ([name] if kept else []) + ["Emirates"]


def test_generated_text_is_tidied_before_it_is_stored():
    answer = {"story_id": "story-1", **fields(why_it_matters="The move underscores strong demand.")}
    target = story()
    post = lambda items: {"candidates": [{"content": {"parts": [{"text": json.dumps({"stories": [answer]})}]}}]}
    narrative.fill_pending([target], "key", 6000, post=post, sleep=lambda _: None)
    assert target["narrative_status"] == "done" and target["why_it_matters"] == ""


def test_the_model_is_asked_for_concrete_text_on_one_event():
    prompt = narrative.SYSTEM_PROMPT
    assert "source_length" in prompt and "one event" in prompt and "Always write **3 to 5" not in prompt


@pytest.mark.parametrize("written,source", [
    ("The change runs from 28 March 2027.", "From 28MAR27 the airline flies 5 weekly."),
    ("The change is for summer 2027.", "Etihad NS27 Taipei Service Changes"),
    ("The change is for winter 2026/27.", "Turkish Airlines NW26 Karachi Service Reductions"),
    ("The change ends in June 2027.", "Air Tanzania 2Q27 Moscow Routing Changes"),
])
def test_a_year_written_out_from_a_timetable_code_is_not_invented(written, source):
    assert not narrative.has_ungrounded_number(written, narrative.grounded_numbers(source))


def test_a_year_the_source_does_not_mean_is_still_invented():
    known = narrative.grounded_numbers("From 28MAR27 the airline flies 27 A350s.")
    assert narrative.has_ungrounded_number("It continues until 2029.", known)
    assert narrative.has_ungrounded_number("It starts in 2027.", narrative.grounded_numbers("The airline flies 27 A350s."))


def test_the_two_takeaways_do_not_say_the_same():
    why = "American Airlines faces more than $120 million in added fleet expenses through 2030, putting regional connectivity at 32 US airports at risk."
    impact = "Proposed tariffs risk adding over $120 million in fleet costs for American Airlines while threatening regional connectivity at 32 US airports."
    clean = narrative_style.tidy(fields(why_it_matters=why, strategic_impact=impact), story(), "short")
    assert (clean["why_it_matters"], clean["strategic_impact"]) == (why, "")


def test_a_takeaway_that_only_repeats_the_lead_is_left_out():
    clean = narrative_style.tidy(fields(why_it_matters="Emirates restores a seventh daily Heathrow flight."), story(), "short")
    assert clean["why_it_matters"] == ""
