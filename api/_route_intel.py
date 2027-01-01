"""Structured Route & Capacity Changes Radar (_route_intel.py).

Extracts deterministic, zero-hallucination commercial airline network moves
(new routes, route resumptions, frequency increases, aircraft/gauge swaps,
suspensions, and codeshares) from verified briefing stories.
"""

import re

try:
    from . import _route_text
except ImportError:
    import _route_text

ACTION_META = {
    "NEW_ROUTE": {"label": "New Route", "badge": "NEW ROUTE", "tone": "pos"},
    "RESUMPTION": {"label": "Route Resumption", "badge": "RESUMED", "tone": "pos"},
    "FREQ_BOOST": {"label": "Frequency / Capacity Up", "badge": "CAPACITY UP", "tone": "pos"},
    "GAUGE_CHANGE": {"label": "Aircraft / Gauge Swap", "badge": "EQUIPMENT", "tone": "neutral"},
    "SUSPENSION": {"label": "Route Cut / Suspension", "badge": "SUSPENDED", "tone": "neg"},
    "CODESHARE": {"label": "Codeshare Expansion", "badge": "CODESHARE", "tone": "neutral"},
}

ROUTE_SOURCES = {"aeroroutes", "routes online news", "routes online"}

HUB_RIVAL_SLUGS = {
    "emirates", "qatar-airways", "etihad-airways", "riyadh-air", "saudia",
    "flydubai", "air-arabia", "gulf-air", "oman-air", "kuwait-airways",
    "lufthansa", "air-france", "klm", "british-airways", "aegean-airlines", "lot-polish-airlines",
}

HUB_RIVAL_NAMES = (
    "emirates", "qatar airways", "etihad", "riyadh air", "saudia",
    "flydubai", "air arabia", "lufthansa", "air france", "klm", "british airways", "aegean",
)

EXCLUDED_TOPIC_RE = re.compile(
    r"\b(?:"
    r"helicopter|autonomous|flight-test|flight test|military|air force|missile|starlink|"
    r"taxiway collision|missing nose tire|incident|crash|fatal|sanctions|ground services|"
    r"cabin crew average|if aviation tax|contingent on tax|farewell flight|retirement flight|"
    r"ancillary revenue|yearbook|ground stop|Incompatible routers|fleet retirement"
    r")\b",
    re.IGNORECASE,
)

FREQ_RE = re.compile(
    r"\b(\d+(?:\s*[-–]\s*\d+)?\s*x?\s*weekly|\d+\s*times\s*weekly|\d+\s*daily|twice\s*daily|daily\s+service|daily\s+flights?)\b",
    re.IGNORECASE,
)
SEASON_RE = re.compile(
    r"\b(NW2[6-9]|NS2[6-9]|[1-4]Q2[6-9]|(?:late-|early-|mid-)?(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+202[6-9]|(?:Summer|Winter)\s+202[6-9])\b",
    re.IGNORECASE,
)
AIRCRAFT_TEXT_RE = re.compile(
    r"\b(Airbus\s+A\d{3}(?:-\d{3,4}|neo|XLR)?|Boeing\s+7\d7(?:-\d{1,3}[A-Z]*|\s+MAX(?:\s+\d+)?)?|Embraer\s+E\d{3}(?:-E2)?|ATR\s*72(?:-\d{3})?|A321XLR|A321neo|A320neo|A350-1000|A350-900|A330-900(?:neo)?|A330-300|A330-200|A380|787-10|787-9|787-8|777-300ER|777-200ER|737\s+MAX\s*[89]|E195-E2|A220-300)\b",
    re.IGNORECASE,
)
ROUTE_SIGNAL_RE = re.compile(
    r"\b(?:nonstop|new\s+routes?|route\s+expansions?|adds\s+[A-Z]|launches?\s+(?:nonstop|scheduled|its\s+third|two\s+new)|resumes?\s+nonstop|cancels?\s+\d+\s+nonstop|cutting\s+\d+\s+nonstop|codeshare|aircraft\s+changes|routing\s+changes|capacity\s+increases|nw2[6-9]|ns2[6-9]|[1-4]q2[6-9])\b",
    re.IGNORECASE,
)

def _extract_frequency(story):
    dps = [str(d) for d in (story.get("data_points") or []) if d]
    for text in dps + [str(story.get("lead") or ""), str(story.get("headline") or "")]:
        match = FREQ_RE.search(text)
        if not match:
            continue
        raw = " ".join(match.group(1).lower().split())
        raw = raw.replace("times weekly", "x weekly").replace(" weekly", "x weekly").replace("xx weekly", "x weekly")
        if raw in {"daily service", "daily flight", "daily flights"}:
            return "Daily"
        if raw == "1 daily":
            return "1x daily"
        return raw
    return ""


def _extract_aircraft(story):
    dps = " ".join(str(d) for d in (story.get("data_points") or []) if d)
    orig_title = str((story.get("original_source") or {}).get("title") or "")
    headline = str(story.get("headline") or "")
    lead = str(story.get("lead") or "")
    for text in (orig_title, headline, dps, lead):
        matches = []
        for m in AIRCRAFT_TEXT_RE.finditer(text):
            token = " ".join(m.group(1).split())
            norm = token.replace("Airbus ", "").replace("Boeing ", "").replace("Embraer ", "")
            if norm not in matches:
                matches.append(norm)
        if matches:
            return " / ".join(matches[:2])

    ent_ac = [a for a in ((story.get("entities") or {}).get("aircraft") or []) if isinstance(a, dict)]
    specific = [a.get("slug", "").upper() for a in ent_ac if "-" in str(a.get("slug", "")) or "neo" in str(a.get("slug", "")) or "xlr" in str(a.get("slug", ""))]
    if specific:
        return " / ".join(specific[:2])
    return ""


def _extract_season(story):
    orig_title = str((story.get("original_source") or {}).get("title") or "")
    headline = str(story.get("headline") or "")
    lead = str(story.get("lead") or "")
    for text in (orig_title, headline, lead):
        match = SEASON_RE.search(text)
        if match:
            val = " ".join(match.group(1).split())
            return val.upper() if re.fullmatch(r"(?:NW|NS|[1-4]Q)\d{2}", val, re.IGNORECASE) else val
    return ""


def _classify_action(story):
    orig_title = str((story.get("original_source") or {}).get("title") or "")
    headline = str(story.get("headline") or "")
    lead = str(story.get("lead") or "")
    head = f"{orig_title} {headline}".lower()
    full = f"{head} {lead.lower()}"

    if "codeshare" in head or "interline" in head:
        return "CODESHARE"
    if re.search(r"\b(?:cancels?|cancellation|cuts?|cutting|suspends?|suspension|axes|drops|ends)\b", head):
        return "SUSPENSION"
    if re.search(r"\b(?:resumes?|resumption|restores?|restarts?|returns?\s+to)\b", head):
        return "RESUMPTION"
    if re.search(r"\b(?:aircraft\s+changes|equipment\s+changes|to\s+deploy|deploys?|a321xlr\s+network|upgauges?|swaps?)\b", head):
        return "GAUGE_CHANGE"
    if re.search(r"\b(?:adds?|launches?|to\s+launch|new\s+routes?|new\s+nonstop|route\s+expansions?|third\s+route)\b", head):
        return "NEW_ROUTE"
    if re.search(r"\b(?:expands?|increases?|boosts?|doubles?|extends?|routing\s+changes|restructures?|capacity\s+increases|outlines\s+regional\s+expansion)\b", head):
        if "nonstop" in full and ("launch" in full or "introduc" in full or "addition of" in full):
            return "NEW_ROUTE"
        return "FREQ_BOOST"
    return None


def is_commercial_route_story(story):
    """Return True only when a story describes a concrete commercial airline schedule/route action."""
    if not isinstance(story, dict) or story.get("is_strategic_report"):
        return False
    if story.get("source_verification_status") == "unverified":
        return False
    orig = story.get("original_source") or {}
    source_name = str(orig.get("source_name") or "").strip().lower()
    headline = str(story.get("headline") or "")
    orig_title = str(orig.get("title") or "")
    lead = str(story.get("lead") or "")
    combined = f"{headline} {orig_title} {lead}"

    if EXCLUDED_TOPIC_RE.search(f"{headline} {orig_title}"):
        return False
    if story.get("event_type") in {"safety_incident", "airline_financials", "mro_maintenance", "regulatory_compliance"}:
        return False
    if source_name in ROUTE_SOURCES:
        return bool(_classify_action(story))
    if story.get("event_type") == "route_network_change" and ROUTE_SIGNAL_RE.search(combined):
        return bool(_classify_action(story))
    return bool(ROUTE_SIGNAL_RE.search(f"{headline} {orig_title}") and _classify_action(story))


def extract_route_move(story):
    """Extract a structured route/capacity record from a verified story, or None."""
    if not is_commercial_route_story(story):
        return None
    action = _classify_action(story)
    if not action:
        return None
    headline = str(story.get("headline") or "")
    source_title = str((story.get("original_source") or {}).get("title") or "")
    found_carrier = _route_text.find_carrier(headline, source_title)
    if not found_carrier:
        return None
    carrier, iata, slug = found_carrier

    data_points = [str(point) for point in (story.get("data_points") or []) if point]
    route_pair = _route_text.find_route_pair(headline, source_title, data_points, str(story.get("lead") or ""), carrier)
    aircraft = _extract_aircraft(story)
    frequency = _extract_frequency(story)
    season = _extract_season(story)
    orig = story.get("original_source") or {}
    rm = story.get("rival_move") or {}
    is_rival = bool(
        (rm and rm.get("carrier"))
        or slug in HUB_RIVAL_SLUGS
        or any(r in carrier.lower() for r in HUB_RIVAL_NAMES)
    )
    is_xlr = "xlr" in f"{aircraft} {story.get('headline', '')}".lower()
    meta = ACTION_META[action]

    compact_card = {
        "story_id": story.get("story_id") or story.get("id") or "",
        "headline": story.get("headline") or orig.get("title") or "",
        "lead": story.get("lead") or "",
        "why_it_matters": story.get("why_it_matters") or "",
        "detailed_analysis": list(story.get("detailed_analysis") or []),
        "data_points": list(story.get("data_points") or []),
        "strategic_impact": story.get("strategic_impact") or "",
        "market_exposure": list(story.get("market_exposure") or []),
        "original_source": dict(orig) if isinstance(orig, dict) else {},
        "sources": list(story.get("sources") or []),
        "source_count": story.get("source_count") or 1,
        "published_at": story.get("published_at") or "",
        "region_section": story.get("region_section") or "Other",
        "level": story.get("level") or "watch",
        "badges": list(story.get("badges") or []),
        "language": story.get("language") or "en",
        "narrative_status": story.get("narrative_status") or "done",
        "rival_move": story.get("rival_move"),
    }

    return {
        "story_id": compact_card["story_id"],
        "carrier": carrier,
        "carrier_iata": iata,
        "action": action,
        "action_label": meta["label"],
        "action_badge": meta["badge"],
        "tone": meta["tone"],
        "route_pair": route_pair,
        "frequency": frequency,
        "aircraft": aircraft,
        "season": season,
        "region": story.get("region_section") or "Global",
        "is_hub_rival": is_rival,
        "is_xlr": is_xlr,
        "headline": compact_card["headline"],
        "summary": story.get("why_it_matters") or story.get("lead") or "",
        "source": orig.get("source_name") or "Verified source",
        "url": orig.get("url") or "",
        "published_at": story.get("published_at") or story.get("archive_date") or "",
        "story_card": compact_card,
    }


def build_route_radar(stories):
    """Build the structured Route & Capacity Changes payload from a list of stories."""
    moves = []
    seen_ids = set()
    for story in stories or []:
        move = extract_route_move(story)
        if not move:
            continue
        key = move["story_id"] or move["headline"].lower()
        if key in seen_ids:
            continue
        seen_ids.add(key)
        moves.append(move)

    counts = {
        "new_routes": sum(1 for m in moves if m["action"] in {"NEW_ROUTE", "RESUMPTION"}),
        "capacity_boosts": sum(1 for m in moves if m["action"] in {"FREQ_BOOST", "GAUGE_CHANGE"}),
        "suspensions": sum(1 for m in moves if m["action"] == "SUSPENSION"),
        "codeshares": sum(1 for m in moves if m["action"] == "CODESHARE"),
        "hub_rival_moves": sum(1 for m in moves if m["is_hub_rival"]),
        "xlr_moves": sum(1 for m in moves if m["is_xlr"]),
    }
    return {
        "status": "ok" if moves else "empty",
        "total_moves": len(moves),
        "counts": counts,
        "moves": moves,
    }
