"""Deterministic executive intelligence helpers: rival hub corridor watch & 30-second daily digest.

All outputs are strictly derived from verified story records and panel telemetry — never fabricated.
"""

import re

HUB_RIVALS = {
    # Gulf & Middle East super-connectors
    "emirates": ("Emirates", "gulf"),
    "qatar airways": ("Qatar Airways", "gulf"),
    "etihad": ("Etihad Airways", "gulf"),
    "etihad airways": ("Etihad Airways", "gulf"),
    "saudia": ("Saudia", "gulf"),
    "riyadh air": ("Riyadh Air", "gulf"),
    "flydubai": ("flydubai", "gulf"),
    "air arabia": ("Air Arabia", "gulf"),
    "gulf air": ("Gulf Air", "gulf"),
    "oman air": ("Oman Air", "gulf"),
    "kuwait airways": ("Kuwait Airways", "gulf"),
    "royal jordanian": ("Royal Jordanian", "gulf"),
    "middle east airlines": ("MEA", "gulf"),
    # European hub & LCC competitors
    "lufthansa": ("Lufthansa", "europe"),
    "lufthansa group": ("Lufthansa Group", "europe"),
    "swiss": ("SWISS", "europe"),
    "austrian airlines": ("Austrian", "europe"),
    "air france": ("Air France", "europe"),
    "klm": ("KLM", "europe"),
    "air france-klm": ("Air France-KLM", "europe"),
    "british airways": ("British Airways", "europe"),
    "iag": ("IAG", "europe"),
    "iberia": ("Iberia", "europe"),
    "ita airways": ("ITA Airways", "europe"),
    "lot polish airlines": ("LOT", "europe"),
    "aegean airlines": ("Aegean", "europe"),
    "wizz air": ("Wizz Air", "europe"),
    "ryanair": ("Ryanair", "europe"),
    "easyjet": ("easyJet", "europe"),
    "pegasus": ("Pegasus", "turkiye"),
    "pegasus airlines": ("Pegasus", "turkiye"),
    "sunexpress": ("SunExpress", "turkiye"),
    # Asia-Pacific & Africa hub competitors
    "indigo": ("IndiGo", "asia"),
    "air india": ("Air India", "asia"),
    "singapore airlines": ("Singapore Airlines", "asia"),
    "cathay pacific": ("Cathay Pacific", "asia"),
    "china southern": ("China Southern", "asia"),
    "china eastern": ("China Eastern", "asia"),
    "air china": ("Air China", "asia"),
    "ethiopian airlines": ("Ethiopian Airlines", "africa"),
    "egyptair": ("EgyptAir", "africa"),
    "royal air maroc": ("Royal Air Maroc", "africa"),
}

HOME_CARRIER_NAMES = {
    "turkish airlines", "türk hava yolları", "thy", "anadolujet", "ajet", "turkish cargo",
}

RIVAL_EVENT_TYPES = {
    "route_network",
    "route_network_change",
    "fleet_orders",
    "partnerships_mna",
    "airport_infrastructure",
}

NETWORK_ACTION_PATTERN = re.compile(
    r"\b(?:adds|launches|expands|increases|resumes|opens|introduces|boosts|doubles|outlines|"
    r"new\s+route|new\s+service|routing\s+change|routing\s+changes|service\s+change|service\s+changes|"
    r"daily\s+service|weekly\s+flights|codeshare|joint\s+venture|"
    r"orders|firm\s+order|takes\s+delivery|delivers\s+first|xlr|a350|777x|787|"
    r"yeni\s+hat|frekans|sefer\s+sayısı|teslim\s+aldı|sipariş|ortak\s+uçuş)\b",
    re.IGNORECASE,
)

CORRIDOR_KEYWORDS = (
    (
        re.compile(r"\b(?:istanbul|sabiha|antalya|ankara|izmir|bodrum|dalaman|türkiye|turkey)\b", re.IGNORECASE),
        "Türkiye & Bölgesel Pazar",
        "Türkiye & Regional Market",
    ),
    (
        re.compile(r"\b(?:new\s+york|jfk|newark|chicago|boston|miami|los\s+angeles|atlanta|toronto|sao\s+paulo|transatlantic|north\s+america)\b", re.IGNORECASE),
        "Transatlantik & Amerika Koridoru",
        "Transatlantic & Americas Corridor",
    ),
    (
        re.compile(r"\b(?:delhi|mumbai|bangalore|singapore|bangkok|tokyo|seoul|hong\s+kong|guangzhou|shanghai|beijing|manila|jakarta|asia|asya)\b", re.IGNORECASE),
        "Avrupa–Asya Uzun Menzil Koridoru",
        "Europe–Asia Long-Haul Corridor",
    ),
    (
        re.compile(r"\b(?:addis\s+ababa|cairo|nairobi|lagos|casablanca|johannesburg|accra|dakar|africa|afrika)\b", re.IGNORECASE),
        "Afrika Aktarma Koridoru",
        "Africa Transfer Corridor",
    ),
    (
        re.compile(r"\b(?:dubai|doha|abu\s+dhabi|riyadh|jeddah|beirut|amman|muscat|kuwait|bahrain|middle\s+east|gulf|orta\s+doğu|körfez)\b", re.IGNORECASE),
        "Körfez & Orta Doğu Aktarma Hattı",
        "Gulf & Middle East Hub Corridor",
    ),
)

GROUP_DEFAULT_CORRIDORS = {
    "gulf": ("Körfez & Orta Doğu Aktarma Hattı", "Gulf & Middle East Hub Corridor"),
    "europe": ("Avrupa Hub & Ağ Rekabeti", "European Hub & Network Competition"),
    "turkiye": ("Türkiye Çıkışlı Hat Rekabeti", "Türkiye Origin-Destination Competition"),
    "asia": ("Avrupa–Asya Uzun Menzil Koridoru", "Europe–Asia Long-Haul Corridor"),
    "africa": ("Afrika Aktarma Koridoru", "Africa Transfer Corridor"),
    "americas": ("Transatlantik & Amerika Koridoru", "Transatlantic & Americas Corridor"),
}

EXTENDED_HUB_CARRIERS = {
    **HUB_RIVALS,
    "turkish airlines": ("Turkish Airlines", "europe"),
    "türk hava yolları": ("Turkish Airlines", "europe"),
    "thy": ("Turkish Airlines", "europe"),
    "ajet": ("AJet", "turkiye"),
    "delta": ("Delta Air Lines", "americas"),
    "delta air lines": ("Delta Air Lines", "americas"),
    "united": ("United Airlines", "americas"),
    "united airlines": ("United Airlines", "americas"),
    "american airlines": ("American Airlines", "americas"),
    "air canada": ("Air Canada", "americas"),
    "latam": ("LATAM Airlines", "americas"),
    "qantas": ("Qantas", "asia"),
    "ana": ("All Nippon Airways", "asia"),
    "all nippon airways": ("All Nippon Airways", "asia"),
    "japan airlines": ("Japan Airlines", "asia"),
    "korean air": ("Korean Air", "asia"),
}

NEUTRAL_HOME_MODES = {"global", "neutral", "all", "none"}


def _entity_label(item):
    if isinstance(item, dict):
        return str(item.get("name") or item.get("slug") or "").strip()
    return str(item or "").strip()


def _match_rival_carrier(story, catalog=None):
    lookup = catalog or HUB_RIVALS
    entities = story.get("entities") or {}
    entity_names = [
        _entity_label(name).lower()
        for kind in ("carriers", "groups")
        for name in (entities.get(kind) or [])
        if _entity_label(name)
    ]
    orig_airline = str((story.get("original_source") or {}).get("airline") or "").strip().lower()
    if orig_airline:
        entity_names.append(orig_airline)

    headline_lower = str(story.get("headline") or "").lower()
    orig_title_lower = str((story.get("original_source") or {}).get("title") or "").lower()
    combined_title = f"{headline_lower} {orig_title_lower}"

    # Check explicit entity hits first
    for raw in entity_names:
        if raw in lookup:
            return lookup[raw]

    # Fallback: check whole-phrase match in title
    for key, info in sorted(lookup.items(), key=lambda kv: -len(kv[0])):
        if re.search(rf"\b{re.escape(key)}\b", combined_title):
            return info

    return None


def _is_solely_home_carrier(story, matched_rival_label, home_set=None):
    active_home = HOME_CARRIER_NAMES if home_set is None else home_set
    if not active_home:
        return False
    if matched_rival_label:
        m_low = matched_rival_label.lower()
        if any(h == m_low or (len(h) >= 4 and (h in m_low or m_low in h)) for h in active_home):
            return True
        return False
    entities = story.get("entities") or {}
    carriers = {_entity_label(c).lower() for c in (entities.get("carriers") or []) if _entity_label(c)}
    return bool(carriers) and carriers <= active_home


def _resolve_home_set(home_carrier):
    if home_carrier is None:
        return None
    norm = str(home_carrier).strip().lower()
    if not norm or norm in NEUTRAL_HOME_MODES:
        return set()
    if norm in HOME_CARRIER_NAMES:
        return HOME_CARRIER_NAMES
    aliases = {norm}
    short = re.sub(r"\s+(?:group|airlines?|airways|air\s+lines)\b", "", norm).strip()
    if len(short) >= 4:
        aliases.add(short)
    return aliases


def detect_rival_hub_move(story, home_carrier=None):
    """Return rival hub/corridor metadata dict when a story represents a competitor capacity/fleet/network move."""
    if not isinstance(story, dict) or story.get("is_strategic_report"):
        return None

    catalog = HUB_RIVALS if home_carrier is None else EXTENDED_HUB_CARRIERS
    matched = _match_rival_carrier(story, catalog=catalog)
    if not matched:
        return None
    carrier_label, group_key = matched
    home_set = _resolve_home_set(home_carrier)
    if _is_solely_home_carrier(story, carrier_label, home_set=home_set):
        return None

    event_type = story.get("event_type") or ""
    headline = str(story.get("headline") or "")
    orig_title = str((story.get("original_source") or {}).get("title") or "")
    lead = str(story.get("lead") or "")
    probe = f"{headline} {orig_title} {lead}"

    if event_type not in RIVAL_EVENT_TYPES and not NETWORK_ACTION_PATTERN.search(probe):
        return None

    # Exclude negative disruptions/strikes/incidents from being labelled a strategic expansion move
    if event_type in {"safety_incident", "operational_disruption", "operations_disruption", "geopolitics_airspace"}:
        return None

    if event_type == "fleet_orders":
        corridor_tr = "Filo & Kapasite Büyüme Hamlesi"
        corridor_en = "Fleet & Capacity Expansion Move"
    else:
        corridor_tr, corridor_en = GROUP_DEFAULT_CORRIDORS.get(
            group_key,
            ("Küresel Aktarma Ağı Rekabeti", "Global Hub Network Competition"),
        )
        for pattern, c_tr, c_en in CORRIDOR_KEYWORDS:
            if pattern.search(probe):
                corridor_tr, corridor_en = c_tr, c_en
                break

    return {
        "carrier": carrier_label,
        "group": group_key,
        "corridor": corridor_en,
        "corridor_en": corridor_en,
        "corridor_tr": corridor_en,
    }


AEROROUTES_PREFIX_RE = re.compile(
    r"^Published\s+at\s+\d{4}[A-Z]{2,4}(?:\s+\d{1,2}[A-Z]{3}\d{2})?\s*/\s*\d{4}GMT\s+\d{1,2}[A-Z]{3}\d{2}\s+",
    re.IGNORECASE,
)


def _short_summary(story):
    why = str(story.get("why_it_matters") or "").strip()
    if why:
        return why
    lead = AEROROUTES_PREFIX_RE.sub("", str(story.get("lead") or "").strip())
    if lead:
        first_sentence = re.split(r"(?<=[.!?])\s+", lead)[0].strip()
        return first_sentence[:200]
    return str(story.get("headline") or "").strip()


def _top_metric(story):
    pts = story.get("data_points")
    if isinstance(pts, list) and pts:
        return str(pts[0]).strip()
    return ""


def _story_item(pillar_key, label_tr, label_en, story, extra_badge_tr="", extra_badge_en=""):
    sid = str(story.get("story_id") or story.get("id") or "")
    lang = "tr" if story.get("language") == "tr" else "en"
    return {
        "pillar": pillar_key,
        "label_tr": label_tr,
        "label_en": label_en,
        "story_id": sid,
        "story_language": lang,
        "headline": str(story.get("headline") or ""),
        "summary": _short_summary(story),
        "source": str((story.get("original_source") or {}).get("source_name") or ""),
        "metric": _top_metric(story),
        "badge_tr": extra_badge_tr,
        "badge_en": extra_badge_en,
    }


# Regulators, manufacturers and airlines are the news when they name themselves; a news outlet is advertising.
MEDIA_SOURCE_TYPES = {"trade", "trade_media", "mainstream", "wire_headline"}


def _name_words(text):
    words = re.findall(r"\w+", str(text or "").casefold())
    return words[1:] if words[:1] == ["the"] else words


def _is_publisher_promo(story):
    """Whether a news outlet reports on its own product: its name opens the headline."""
    source = story.get("original_source") or {}
    if source.get("source_type") not in MEDIA_SOURCE_TYPES:
        return False
    publisher = _name_words(source.get("source_name"))
    return bool(publisher) and _name_words(story.get("headline"))[:len(publisher)] == publisher


def build_executive_digest(stories, market=None, radar=None, calendar=None):
    """Build the 'Today in 30 Seconds' digest: at most one verified story per heading, none when no story fits it."""
    eligible = [
        s for s in (stories or [])
        if isinstance(s, dict)
        and not s.get("is_strategic_report")
        and s.get("source_verification_status") != "unverified"
        and s.get("headline")
    ]
    candidates = [s for s in eligible if not _is_publisher_promo(s)]
    candidates.sort(key=lambda s: s.get("narrative_status") == "brief")      # a bare headline only when nothing better fits
    if not candidates:
        return {"status": "empty", "items": [], "pulse_tr": "", "pulse_en": ""}

    picked_ids = set()
    items = []

    def pick_first(predicate):
        for candidate in candidates:
            cid = candidate.get("story_id") or candidate.get("id") or candidate.get("headline")
            if cid not in picked_ids and predicate(candidate):
                picked_ids.add(cid)
                return candidate
        return None

    # Pillar 1: Operations, Safety, Regulation & Airspace
    ops_types = {"safety_incident", "geopolitics_airspace", "operational_disruption", "operations_disruption", "regulation_policy"}
    p1 = pick_first(lambda s: s.get("event_type") in ops_types)
    if p1 is not None:
        closed_count = int((radar or {}).get("do_not_operate_count") or 0) if isinstance(radar, dict) else 0
        b_en = f"{closed_count} Closed FIRs" if closed_count and p1.get("event_type") == "geopolitics_airspace" else ""
        items.append(_story_item("ops_risk", "Operations & Critical Agenda", "Operations & Critical Agenda", p1, b_en, b_en))

    # Pillar 2: Rival Hub Moves, Fleet & Route Network
    net_types = {"route_network", "route_network_change", "fleet_orders", "partnerships_mna", "mro_supply_chain"}
    p2 = pick_first(lambda s: bool(s.get("rival_move"))) or pick_first(lambda s: s.get("event_type") in net_types)
    if p2 is not None:
        rm = p2.get("rival_move") or {}
        b_en = f"Rival: {rm['carrier']}" if rm.get("carrier") else ""
        items.append(_story_item("fleet_network", "Fleet & Rival Network", "Fleet & Rival Network", p2, b_en, b_en))

    # Pillar 3: Financials, Demand, Airport Infrastructure & Cost
    fin_types = {"airline_financials", "macro_demand", "fuel_energy", "investor_disclosure", "airport_infrastructure", "sustainability_saf", "capital_markets", "fx_currency"}
    p3 = pick_first(lambda s: s.get("event_type") in fin_types)
    if p3 is not None:
        items.append(_story_item("commercial_cost", "Commercial, Demand & Cost", "Commercial, Demand & Cost", p3))

    if not items:
        return {"status": "empty", "items": [], "pulse_tr": "", "pulse_en": ""}

    # Build a deterministic 1-line market & calendar pulse bar from verified panels
    pulse_parts_en = []
    market_items = (market or {}).get("items") if isinstance(market, dict) else []
    if isinstance(market_items, list):
        brent = next((i for i in market_items if i.get("series_id") in ("brent_spot", "brent_futures") and i.get("value") is not None), None)
        crack = next((i for i in market_items if i.get("series_id") == "jet_fuel_brent_crack_spread" and i.get("value") is not None), None)
        eur_row = next((i for i in market_items if i.get("series_id") == "fx_usd_eur" and i.get("value")), None)
        try_row = next((i for i in market_items if i.get("series_id") == "fx_usd_try" and i.get("value")), None)
        if brent:
            pulse_parts_en.append(f"Brent: {float(brent['value']):.2f} USD")
        if crack:
            pulse_parts_en.append(f"Jet Crack: {float(crack['value']):.2f} USD/bbl")
        if eur_row and float(eur_row["value"]) > 0:
            eur_usd = 1.0 / float(eur_row["value"])
            pulse_parts_en.append(f"EUR/USD: {eur_usd:.3f}")
        if try_row:
            pulse_parts_en.append(f"USD/TRY: {float(try_row['value']):.2f}")

    if isinstance(radar, dict) and radar.get("do_not_operate_count"):
        cnt = int(radar["do_not_operate_count"])
        pulse_parts_en.append(f"EASA Closed Airspaces: {cnt}")

    next_ev = (calendar or {}).get("next_highlight") if isinstance(calendar, dict) else None
    if isinstance(next_ev, dict) and next_ev.get("entity") and next_ev.get("days_delta") is not None and int(next_ev["days_delta"]) >= 0:
        days_left = int(next_ev["days_delta"])
        day_lbl_en = "Today" if days_left == 0 else f"in {days_left}d"
        pulse_parts_en.append(f"Next Release: {next_ev['entity']} ({day_lbl_en})")

    rival_count = sum(1 for s in eligible if s.get("rival_move"))
    pulse_text = " · ".join(pulse_parts_en)

    return {
        "status": "ok",
        "story_count": len(eligible),
        "rival_move_count": rival_count,
        "items": items,
        "pulse": pulse_text,
        "pulse_en": pulse_text,
        "pulse_tr": pulse_text,
    }
