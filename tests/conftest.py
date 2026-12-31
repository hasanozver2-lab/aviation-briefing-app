import shutil

import pytest

from api import _telemetry, benchmark_search, source_retry


@pytest.fixture(autouse=True)
def isolated_analytics(monkeypatch, tmp_path):
    """Never use the developer's Redis, subscriber alerts or local counters in tests."""
    monkeypatch.setattr(_telemetry, "_FALLBACK_ENV", {})
    for name in ("KV_REST_API_URL", "KV_REST_API_TOKEN", "UPSTASH_REDIS_REST_URL",
                 "UPSTASH_REDIS_REST_TOKEN", "TELEGRAM_BOT_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AEROBRIEF_TELEMETRY_PATH", str(tmp_path / "telemetry-test.json"))


@pytest.fixture(autouse=True)
def no_live_weekly_retry(request, monkeypatch):
    """run_pipeline.run() retries blocked sources over the network once a week; tests must never do that.
    The retry's own tests (test_source_retry.py) use the real function with an injected transport."""
    if request.module.__name__.endswith("test_source_retry"):
        return
    monkeypatch.setattr(source_retry, "retry_blocked", lambda *args, **kwargs: {})


@pytest.fixture(autouse=True)
def no_live_benchmark_search(request, monkeypatch):
    """fetch_rss_items() calls Gemini Search Grounding in production; unit tests must not make live LLM calls."""
    if request.module.__name__.endswith("test_benchmark_search"):
        return
    monkeypatch.setattr(benchmark_search, "collect", lambda *args, **kwargs: ([], None))


# The reader does not measure automated browsers. A test about measurement has to look like a person.
LOOK_LIKE_A_PERSON = "Object.defineProperty(Navigator.prototype, 'webdriver', {get: () => false})"


@pytest.fixture
def launch_chromium():
    """Start the system Chromium or Chrome, otherwise the build that Playwright installs (Windows has neither name on PATH)."""
    def launch(driver):
        executable = shutil.which("chromium") or shutil.which("google-chrome")
        if executable:
            return driver.chromium.launch(executable_path=executable)
        try:
            return driver.chromium.launch()
        except Exception as error:
            if "Executable doesn't exist" not in str(error):
                raise
            pytest.skip("Chromium required: python -m playwright install chromium")
    return launch
