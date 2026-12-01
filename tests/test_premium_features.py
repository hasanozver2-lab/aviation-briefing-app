"""Contract & regression tests for the 4-Layer Premium Executive Cockpit upgrade."""

import json
import re
from html.parser import HTMLParser
from pathlib import Path

from tests.test_ui_contract import contrast

PROJECT_DIR = Path(__file__).resolve().parents[1]
PUBLIC_DIR = PROJECT_DIR / "public"


def read_index():
    return (PUBLIC_DIR / "index.html").read_text(encoding="utf-8")


class NestedButtonChecker(HTMLParser):
    def __init__(self):
        super().__init__()
        self.button_depth = 0
        self.nested_found = False

    def handle_starttag(self, tag, attrs):
        if tag == "button":
            if self.button_depth > 0:
                self.nested_found = True
            self.button_depth += 1

    def handle_endtag(self, tag):
        if tag == "button" and self.button_depth > 0:
            self.button_depth -= 1


def test_pwa_manifest_and_head_asset_links_exist_at_root():
    html = read_index()
    assert "/static/" not in html, "Vercel serves public/ at /, so /static/ asset URLs 404"
    for root_asset in ("/apple-touch-icon.png", "/icon.svg", "/favicon-32.png", "/manifest.json"):
        assert f'href="{root_asset}"' in html, root_asset
        assert (PUBLIC_DIR / root_asset.lstrip("/")).is_file(), f"Missing file in public/: {root_asset}"

    manifest = json.loads((PUBLIC_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert "THY" not in manifest["name"] and "THY" not in manifest["description"]
    assert manifest["name"].startswith("The Aviation Briefing")
    for icon in manifest["icons"]:
        src = icon["src"]
        assert not src.startswith("/static/"), src
        assert (PUBLIC_DIR / src.lstrip("/")).is_file(), f"Missing manifest icon: {src}"

    api_index = (PROJECT_DIR / "api" / "index.py").read_text(encoding="utf-8")
    for asset_name in ("manifest.json", "icon.svg", "apple-touch-icon.png", "favicon-32.png", "icon-192.png", "icon-512.png"):
        assert asset_name in api_index


def test_cockpit_dark_mode_meets_aa_contrast_and_preserves_light_default():
    html = read_index()
    assert 'html[data-theme="dark"]' in html
    assert 'THEME_STORAGE_KEY = "aerobrief_theme_v1"' in html
    assert 'return THEME_MODES.includes(stored) ? stored : "light";' in html

    dark_block = re.search(r'html\[data-theme="dark"\]\s*\{([^}]+)\}', html).group(1)
    dark_vars = dict(re.findall(r"--([a-z0-9-]+):\s*(#[0-9A-Fa-f]{6})", dark_block))
    for bg_key in ("bg", "paper-2"):
        bg_hex = dark_vars[bg_key]
        for fg_key in ("faint", "muted", "body", "ink"):
            ratio = contrast(dark_vars[fg_key], bg_hex)
            assert ratio >= 4.5, f"Dark mode --{fg_key} on --{bg_key} is {ratio:.2f}:1 (< 4.5:1)"


def test_personal_workspace_watchlist_saved_read_and_offline_cache():
    html = read_index()
    for feature_token in (
        'WATCHLIST_STORAGE_KEY = "aerobrief_watchlist_v1"',
        'SAVED_STORAGE_KEY = "aerobrief_saved_v1"',
        'READ_STORAGE_KEY = "aerobrief_read_v1"',
        'CACHED_BRIEFING_KEY = "aerobrief_cached_briefing_v1"',
        'id="watchlist-dialog"',
        'id="art-progress-bar"',
        'id="art-save"',
        "function storyMatchesWatchlist",
        "function toggleSaveStory",
        "function markStoryRead",
        "function cacheBriefingSnapshot",
        "Offline mode — showing your last synced briefing",
    ):
        assert feature_token in html, feature_token


def test_entity_dossier_and_52_week_market_range_bars():
    html = read_index()
    for token in (
        'id="dossier-dialog"',
        "function openEntityDossier",
        "data-entity-dossier",
        "low_52_weeks",
        "high_52_weeks",
        "position_52_weeks_pct",
        "weekly_pct",
        "monthly_pct",
        "mkt-range-track",
    ):
        assert token in html, token


def test_audio_briefing_print_tearsheet_split_pane_and_no_nested_buttons():
    html = read_index()
    for token in (
        'id="audio-bar"',
        "speechSynthesis",
        "function startBriefingAudio",
        "@media print",
        "art-print-head",
        "function triggerExecutivePrint",
        "@media (min-width: 1120px)",
        "renderSkeletonBriefing",
    ):
        assert token in html, token

    checker = NestedButtonChecker()
    checker.feed(html)
    assert not checker.nested_found, "Nested <button> elements found in static HTML markup"
