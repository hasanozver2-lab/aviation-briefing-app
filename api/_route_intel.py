"""Structured Route & Capacity Changes Radar (_route_intel.py).

Extracts deterministic, zero-hallucination commercial airline network moves
(new routes, route resumptions, frequency increases, aircraft/gauge swaps,
suspensions, and codeshares) from verified briefing stories.
"""

import re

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

CITY_PAIR_DASH_RE = re.compile(
    r"\b([A-Z][A-Za-z.'()/ ]{1,28}?)\s*[–—-]\s*([A-Z][A-Za-z.'()/ ]{1,28})(?:\s*[–—-]\s*([A-Z][A-Za-z.'()/ ]{1,24}))?\b"
)
IATA_PAIR_RE = re.compile(r"\b([A-Z]{3})\s*[–—/-]\s*([A-Z]{3})\b")
FROM_TO_RE = re.compile(
    r"\bbetween\s+([A-Z][A-Za-z.' ]{2,26}?)\s+and\s+([A-Z][A-Za-z.' ]{2,26}?)(?=\s+(?:starting|from|in|with|using|on|effective|,|\.))",
    re.IGNORECASE,
)
ADDS_FROM_ROUTES_RE = re.compile(
    r"\b(?:from|at)\s+([A-Z][A-Za-z' ]{2,24}?)\s+(?:for[^,.]+,\s*)?(?:adding\s+services?\s+)?to\s+([A-Z][A-Za-z' ]{2,24}(?:\s+and\s+[A-Z][A-Za-z' ]{2,24})?)",
    re.IGNORECASE,
)
CITY_TO_CITY_RE = re.compile(
    r"\bits\s+([A-Z][A-Za-z' ]{2,26}?(?:\s*\([A-Z]{3}\))?)\s+to\s+([A-Z][A-Za-z' ]{2,26}?(?:\s*\([A-Z]{3}\))?)\s+route\b"
)
SINGLE_ROUTE_RE = re.compile(r"\bon\s+(?:its\s+)?([A-Z][A-Za-z' ()]{2,34}?)\s+route\b")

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

NOISE_PAIR_WORDS = {
    "published", "airbus", "boeing", "embraer", "seater", "seat", "quarter", "winter", "summer",
    "first", "second", "third", "fourth", "monday", "sunday", "january", "february", "march",
    "april", "may", "june", "july", "august", "september", "october", "november", "december",
    "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "oct", "nov", "dec",
    "international", "domestic", "nonstop", "airline", "airlines", "airways",
}


def _clean_endpoint(raw, carrier_name=""):
    cleaned = str(raw or "")
    if carrier_name:
        short_carrier = re.sub(r"\s+(?:Airlines?|Airways|Air\s+Lines)\b", "", carrier_name, flags=re.IGNORECASE).strip()
        for prefix in (carrier_name, short_carrier):
            if prefix and cleaned.lower().startswith(prefix.lower() + " "):
                cleaned = cleaned[len(prefix):].strip()
    cleaned = re.sub(r"\s+\b(?:from|in|for|starting|effective|during|on|at|with|using)\b.*$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b(?:Adds|Expands|Plans|Planned|Schedules|Outlines|Launches|Resumes|Nonstop|Service|Flights?|Operations?|Selected|Aircraft|Changes|Network|Route)\b", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\b(?:NW2[6-9]|NS2[6-9]|[1-4]Q2[6-9]|202[6-9]|late|early|mid)\b", "", cleaned, flags=re.IGNORECASE)
    return " ".join(cleaned.strip(" ,.-–—/").split())


def _valid_endpoint(text):
    if not text or len(text) < 3 or len(text) > 32:
        return False
    if any(ch.isdigit() for ch in text):
        return False
    words = [w.lower().strip(".'()") for w in text.split()]
    if not words or len(words) > 4:
        return False
    if all(w in NOISE_PAIR_WORDS for w in words):
        return False
    return True


def _format_with_iata(pair, iata_code):
    if not iata_code:
        return pair
    norm_pair = re.sub(r"[\s–—/-]+", "", pair).upper()
    norm_iata = re.sub(r"[\s–—/-]+", "", iata_code).upper()
    if norm_iata in norm_pair or iata_code[:3] in pair:
        return pair
    return f"{pair} ({iata_code})"


def _extract_route_pair(story, carrier_name=""):
    orig = story.get("original_source") or {}
    orig_title = str(orig.get("title") or "")
    headline = str(story.get("headline") or "")
    lead = str(story.get("lead") or "")
    dps = [str(d) for d in (story.get("data_points") or []) if d]

    iata_code = ""
    for chunk in dps + [orig_title, headline, lead]:
        m_iata = IATA_PAIR_RE.search(chunk)
        if m_iata and m_iata.group(1) != m_iata.group(2):
            iata_code = f"{m_iata.group(1)}–{m_iata.group(2)}"
            break

    m_c2c = CITY_TO_CITY_RE.search(f"{lead} {headline}")
    if m_c2c:
        return _format_with_iata(f"{m_c2c.group(1).strip()} – {m_c2c.group(2).strip()}", iata_code)

    for source_text in [orig_title, headline] + dps + [lead]:
        for match in CITY_PAIR_DASH_RE.finditer(source_text):
            left = _clean_endpoint(match.group(1), carrier_name)
            right = _clean_endpoint(match.group(2), carrier_name)
            third = _clean_endpoint(match.group(3), carrier_name) if match.group(3) else ""
            if _valid_endpoint(left) and _valid_endpoint(right) and left.lower() != right.lower():
                pair = f"{left} – {right}" + (f" – {third}" if _valid_endpoint(third) else "")
                return _format_with_iata(pair, iata_code)

    m_bt = FROM_TO_RE.search(f"{lead} {headline}")
    if m_bt:
        left, right = _clean_endpoint(m_bt.group(1), carrier_name), _clean_endpoint(m_bt.group(2), carrier_name)
        if _valid_endpoint(left) and _valid_endpoint(right):
            return _format_with_iata(f"{left} – {right}", iata_code)

    m_from = ADDS_FROM_ROUTES_RE.search(f"{lead} {orig_title}")
    if m_from:
        origin = _clean_endpoint(m_from.group(1), carrier_name)
        dest = " ".join(m_from.group(2).split())
        if _valid_endpoint(origin) and dest:
            return f"{origin} – {dest}"

    m_single = SINGLE_ROUTE_RE.search(f"{lead} {headline}")
    if m_single:
        seg = _clean_endpoint(m_single.group(1), carrier_name)
        if len(seg) <= 36 and seg:
            return seg

    m_count = re.search(
        r"\b((?:\d+|two|three|four|five|six|seven|eight|nine|ten)\s+(?:Turkish\s+domestic|domestic|international|nonstop)\s+routes)\b",
        " ".join([headline, lead] + dps),
        re.IGNORECASE,
    )
    if m_count:
        return m_count.group(1).title()

    airports = (story.get("entities") or {}).get("airports") or []
    apt_names = []
    for apt in airports[:2]:
        if isinstance(apt, dict) and apt.get("name"):
            code = f" ({apt['iata']})" if apt.get("iata") else ""
            apt_names.append(f"{apt['name']}{code}")
    if len(apt_names) == 2:
        return f"{apt_names[0]} – {apt_names[1]}"
    if len(apt_names) == 1:
        return f"{apt_names[0]} network"
    return "Regional Network"


def _extract_carrier(story):
    entities = story.get("entities") or {}
    carriers = [c for c in (entities.get("carriers") or []) if isinstance(c, dict) and c.get("name")]
    headline = str(story.get("headline") or "")
    orig_title = str((story.get("original_source") or {}).get("title") or "")
    combined_head = f"{orig_title} {headline}".lower()

    for c in carriers:
        name = c["name"]
        short_name = re.sub(r"\s+(?:Airlines?|Airways|Air\s+Lines)\b", "", name, flags=re.IGNORECASE).strip()
        if name.lower() in combined_head or (len(short_name) >= 4 and short_name.lower() in combined_head):
            return name, c.get("iata") or "", c.get("slug") or ""

    prefix_match = re.match(
        r"^([A-Z][A-Za-z0-9&' .-]{1,28}?)\s+(?:Adds|Launches|Resumes|Expands|Increases|Reduces|Cuts|Cancels|Suspends|Outlines|Schedules|Restructures|Consolidates|to\s+Deploy|to\s+Launch|NW2[6-9]|NS2[6-9]|[1-4]Q2[6-9]|Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b",
        orig_title or headline,
    )
    if prefix_match:
        guessed = prefix_match.group(1).strip()
        if guessed.lower() not in {"global", "routes", "european", "turkey", "romanian airline"}:
            return guessed, "", guessed.lower().replace(" ", "-")

    if carriers:
        top = carriers[0]
        return top["name"], top.get("iata") or "", top.get("slug") or ""
    return "", "", ""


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
    carrier, iata, slug = _extract_carrier(story)
    if not carrier:
        return None

    route_pair = _extract_route_pair(story, carrier)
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
