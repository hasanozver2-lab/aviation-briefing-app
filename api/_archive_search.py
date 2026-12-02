"""Multi-day archive search across stored daily briefings (`briefings/YYYY-MM-DD.json`).

Supports 7 to 90 days of lookback in Istanbul calendar dates, parallelized for remote stores
and cached in memory for historical days (`day < today`).
"""

import copy
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

try:
    from . import _commercial, briefing_store, feed_sources, language, narrative, story_lifecycle
except ImportError:
    import _commercial
    import briefing_store
    import feed_sources
    import language
    import narrative
    import story_lifecycle

MIN_DAYS = 7
MAX_DAYS = 90
DEFAULT_DAYS = 30
MAX_RESULTS = 60
MAX_QUERY_CHARS = 120
FETCH_WORKERS = 12

# Historical archive files are immutable per day; cache up to 100 past day snapshots in memory.
_HISTORICAL_DAY_CACHE = {}
_MAX_CACHE_DAYS = 100


def _fold(text):
    return language.turkish_lower(str(text or "")).strip()


def _story_search_blobs(story):
    """Return (primary_blob, secondary_blob) so headline/entity hits rank ahead of body mentions."""
    orig = story.get("original_source") or {}
    entities = story.get("entities") or {}
    entity_terms = [
        str(val)
        for values in entities.values()
        if isinstance(values, list)
        for val in values
    ]
    rival = story.get("rival_move") or {}
    primary = _fold(" ".join(str(p) for p in (
        story.get("headline", ""),
        orig.get("title", ""),
        orig.get("source_name", ""),
        orig.get("airline", ""),
        rival.get("carrier", ""),
        " ".join(entity_terms),
    ) if p))
    secondary = _fold(" ".join(str(p) for p in (
        story.get("lead", ""),
        story.get("why_it_matters", ""),
        story.get("strategic_impact", ""),
        " ".join(str(d) for d in (story.get("data_points") or [])),
    ) if p))
    return primary, f"{primary} {secondary}"


def _match_rank(story, tokens):
    """Return 2 for headline/entity match, 1 for lead/summary match, 0 for no match."""
    primary, full = _story_search_blobs(story)
    if all(tok in primary for tok in tokens):
        return 2
    if all(tok in full for tok in tokens):
        return 1
    return 0


def _load_day_snapshot(date_str, today_str, reader=None):
    is_past = date_str < today_str
    if reader is None and is_past and date_str in _HISTORICAL_DAY_CACHE:
        return copy.deepcopy(_HISTORICAL_DAY_CACHE[date_str])

    read_fn = reader or briefing_store.read_json
    path = briefing_store.latest_path() if date_str == today_str else briefing_store.day_path(date_str)
    snap = read_fn(path)
    if not isinstance(snap, dict) and date_str == today_str:
        snap = read_fn(briefing_store.day_path(date_str))
    if not isinstance(snap, dict):
        return None

    if reader is None and is_past:
        if len(_HISTORICAL_DAY_CACHE) >= _MAX_CACHE_DAYS:
            oldest_key = sorted(_HISTORICAL_DAY_CACHE.keys())[0]
            _HISTORICAL_DAY_CACHE.pop(oldest_key, None)
        _HISTORICAL_DAY_CACHE[date_str] = copy.deepcopy(snap)
    return copy.deepcopy(snap)


def search_archives(query_text, days=DEFAULT_DAYS, now=None, reader=None):
    """Search across up to `days` archived daily briefings and return matched, sanitized stories."""
    cleaned_query = " ".join(str(query_text or "").split())[:MAX_QUERY_CHARS]
    tokens = [tok for tok in _fold(cleaned_query).split() if len(tok) >= 2]
    if not tokens:
        raise ValueError("Search query must be at least 2 characters.")

    try:
        window_days = int(days or DEFAULT_DAYS)
    except (TypeError, ValueError):
        window_days = DEFAULT_DAYS
    window_days = max(MIN_DAYS, min(MAX_DAYS, window_days))

    ref_now = now or story_lifecycle.utc_now()
    config = story_lifecycle.load_badges_config()
    today_str = story_lifecycle.day_key(ref_now, config)
    today_date = date.fromisoformat(today_str)
    date_list = [(today_date - timedelta(days=offset)).isoformat() for offset in range(window_days)]

    if reader is not None:
        loaded = [(d, _load_day_snapshot(d, today_str, reader=reader)) for d in date_list]
    else:
        with ThreadPoolExecutor(max_workers=min(FETCH_WORKERS, len(date_list))) as pool:
            snapshots = list(pool.map(lambda d: _load_day_snapshot(d, today_str, reader=None), date_list))
        loaded = list(zip(date_list, snapshots))

    matched_by_key = {}
    days_with_data = 0

    for date_str, snap in loaded:
        if not isinstance(snap, dict) or not isinstance(snap.get("stories"), list):
            continue
        days_with_data += 1
        story_lifecycle.drop_excluded(snap)
        story_lifecycle.present_stories(snap, ref_now, config)
        for story in snap.get("stories", []):
            hit_tier = _match_rank(story, tokens)
            if not hit_tier:
                continue
            item = copy.deepcopy(story)
            if item.get("basis") == feed_sources.BASIS_HEADLINE_ONLY:
                item["source_description"] = ""
            if item.get("data_points"):
                item["data_points"] = narrative.clean_data_points(item["data_points"])
            if item.get("lead"):
                item["lead"] = narrative._text(item["lead"])
            item["archive_date"] = snap.get("date") or date_str
            item["_search_tier"] = hit_tier

            dedup_key = str(item.get("story_id") or item.get("id") or item.get("headline") or "").lower()
            existing = matched_by_key.get(dedup_key)
            if existing is None or (hit_tier, float(item.get("relevance_score") or 0)) > (existing.get("_search_tier", 1), float(existing.get("relevance_score") or 0)):
                matched_by_key[dedup_key] = item

    results = sorted(
        matched_by_key.values(),
        key=lambda s: (s.get("_search_tier", 1), str(s.get("archive_date") or ""), float(s.get("relevance_score") or 0)),
        reverse=True,
    )[:MAX_RESULTS]
    for r in results:
        r.pop("_search_tier", None)
    _commercial.enforce_commercial_copyright(results)

    return {
        "status": "ok",
        "mode": "archive_search",
        "query": cleaned_query,
        "days": window_days,
        "days_scanned": days_with_data,
        "total_matches": len(results),
        "stories": results,
    }
