"""A Gemini model that does not answer in time must not keep the other models from writing the stories."""

import io
import json
import urllib.error

import pytest

from api import narrative

CONFIG = {
    "model": "first", "fallback_models": ["second", "third"], "temperature": 0.2, "request_timeout_seconds": 1,
    "max_stories_per_call": 8, "max_calls_per_run": 3,
    "retry": {"max_attempts": 4, "base_delay_seconds": 2, "max_delay_seconds": 30, "retry_statuses": [429, 503]},
}


def http_error(code):
    return urllib.error.HTTPError("https://gemini.test", code, "error", {}, io.BytesIO(b""))


@pytest.fixture
def gemini(monkeypatch):
    """Answer each model with the given exception or JSON and record which models were asked."""
    asked = []

    def use(answers):
        def urlopen(request, context=None, timeout=None):
            model = request.full_url.split("/models/")[1].split(":")[0]
            asked.append(model)
            if isinstance(answers[model], Exception):
                raise answers[model]
            return io.BytesIO(json.dumps(answers[model]).encode())
        monkeypatch.setattr(narrative.urllib.request, "urlopen", urlopen)
        return asked
    return use


@pytest.mark.parametrize("silence", [TimeoutError("read timed out"), urllib.error.URLError("connection reset")])
def test_next_model_answers_when_one_is_silent(gemini, silence):
    asked = gemini({"first": http_error(429), "second": silence, "third": {"ok": True}})
    assert narrative.post_to_gemini([], "key", CONFIG, set()) == {"ok": True}
    assert asked == ["first", "second", "third"]


def test_silent_model_is_asked_once_per_run(gemini):
    """Every wait costs a minute, so the retries and the next batch skip it."""
    asked = gemini({"first": http_error(429), "second": TimeoutError(), "third": http_error(503)})
    stories = [{"story_id": "a", "headline": "Airline opens a route", "narrative_status": "pending", "relevance_score": 50}]
    report = narrative.fill_pending(stories, "key", 2400, CONFIG, sleep=lambda seconds: None)
    assert asked.count("second") == 1
    assert asked.count("third") == CONFIG["retry"]["max_attempts"]
    assert report["pending"] == 1 and report["error"]


def test_all_models_silent_leaves_the_stories_for_the_next_run(gemini):
    asked = gemini(dict.fromkeys(("first", "second", "third"), TimeoutError()))
    stories = [{"story_id": "a", "headline": "Airline opens a route", "narrative_status": "pending", "relevance_score": 50}]
    report = narrative.fill_pending(stories, "key", 2400, CONFIG, sleep=lambda seconds: None)
    assert asked == ["first", "second", "third"]
    assert report["pending"] == 1 and "TimeoutError" in report["error"]
