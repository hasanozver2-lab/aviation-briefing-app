"""Reads the airline and the city pair of a route story from its own words.

Nothing is guessed: a pair counts only when the text writes it as a route ("A – B", "A to B service",
"between A and B"), and the airline is the one the headline is about, not any airline it mentions.
"""

import re
from functools import lru_cache

try:
    from . import entities, text_match
except ImportError:
    import entities
    import text_match

MAX_PLACE_WORDS = 4
CARRIER_GAP = " | "
# Headlines are in title case, so a capital letter alone does not make a word part of a city name.
ACTION_WORDS = set("""
add adds added adjust adjusts announce announces announced appoint axe axes base bases begin begins boost boosts bring brings build builds cancel cancels
celebrate celebrates commence commences confirm confirms connect connects consolidate consolidates cut cuts debut debuts delay delays deliver delivers deploy
deploys discontinue discontinues double doubles drop drops end ends enhance enhances enter enters expand expands extend extends eye eyes file files form forms gain gains grow grows halt halts
increase increases inaugurate inaugurates initiate initiates introduce introduces launch launches link links linking maintain maintains modify modifies move moves open opens
operate operates outline outlines partner partners permanently plan plans planned postpone postpones prepare prepares pull pulls rebalance rebalances reduce reduces reinstate
reinstates remove removes replace replaces restart restarts restore restores restructure restructures resume resumes return returns returned reveal reveals revive revives
roll rolls say says schedule schedules scheduled select selects set sets sign signs start starts suspend suspends swap swaps switch switches target targets temporarily terminate terminates
trim trims unveil unveils update updates upgrade upgrades upgauge welcome welcomes will is are has have to
""".split())
ROUTE_NOUNS = set("""
route routes service services flight flights nonstop codeshare codeshares network networks frequency frequencies link links connection connections operation
operations seasonal launch resumption capacity rotation rotations corridor market
""".split())
OTHER_WORDS = set("""
a after ahead aircraft airline airlines airways airport airports airbus alliance all amid an and announcement as at atr before beginning below boeing cancellation
cancellations carrier carriers change changes charter charters city-pair class connectivity daily direct domestic during early eff effective embraer equipment ever every
expansion extra famous final first five flying following for four from full fleet global haul hiatus historic hour hours hub hubs in including increased increase increases
inaugural initial international its jet jets late launching legacy long low major map marketing mid month months more new next nine no non northern of on one
only other over partnership passenger per peak premium reciprocal reduction reductions regional returning schedule season sector selected seat seats second seven several
short six southern stop summer suspension systemwide taxes ten term that the their third this three time times transatlantic transpacific transborder trans
tasman twice two ultra us u.s uk usa eu using various via way week weekly weeks when which why widebody narrowbody winter with year years york-based
monday tuesday wednesday thursday friday saturday sunday january february march april may june july august september october november december jan feb mar apr
jun jul aug sep sept oct nov dec being operating nations turkish
""".split())
NOT_PLACE_WORDS = ACTION_WORDS | ROUTE_NOUNS | OTHER_WORDS
CONTINENTS = {"europe", "asia", "africa", "north america", "south america", "latin america", "nordics", "scandinavia"}
CONNECTORS = {"es", "de", "del", "da", "do", "dos", "di", "la", "el", "al", "of"}
# City names that start with a word from the lists above.
COMPOUND_PLACES = re.compile(r"\b(New|Long)\s+(?=(?:York|Delhi|Orleans|Plymouth|Caledonia|Beach|Island)\b)")
JOINED = "_"
GENERIC_SUBJECT_WORDS = OTHER_WORDS | {"european", "turkish", "american", "canadian", "romanian", "routes", "flights", "why", "how"}
AIRLINE_WORDS = {"air", "airlines", "airline", "airways", "jet", "fly", "lines"}
COMPANY_ENDING = re.compile(r"\s+(?:air\s+lines|airlines?|airways|air)$")
PARTNER_SPLIT = re.compile(r"\s+(?:and|ve|&)\s+|\s*[,/]\s*")
SEPARATOR = re.compile(r"\s+[–—-]\s+|[–—]|(?<=\w)-(?=\w)")
SPOKEN_PAIR = re.compile(r"\b(?:between|linking|links?|connects?|connecting)\s+(?P<linked>[^.;]+?)\s+(?:and|with|to)\s+|\s(?P<to>to)\s+", re.IGNORECASE)
CODE_PAIR = re.compile(r"(?<![\w–—-])([A-Z]{3})\s?[–—/-]\s?([A-Z]{3})(?![\w–—-])")
SINGLE_CODE = re.compile(r"(?:.* )?([A-Z]{3})$")
POSSESSIVE = re.compile(r"['’]s$")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[^\W\d_])|,?\s+(?:while|whereas)\s+")
STRONG_PUNCTUATION = ".,:;!?|"


@lru_cache(maxsize=1)
def _index():
    return entities.EntityIndex.from_csv()


@lru_cache(maxsize=1)
def _airport_cities():
    return {airport.payload["iata"]: text_match.fold(airport.payload["city"]) for airport in _index().airports if airport.payload["iata"]}


@lru_cache(maxsize=1)
def _countries():
    return {text_match.fold(airport.payload["country"]) for airport in _index().airports}


@lru_cache(maxsize=1)
def _known_places():
    """Words of known cities, and hyphenated airport names that only look like a route ("Seattle-Tacoma")."""
    cities = set(_airport_cities().values())
    hyphenated = {text_match.fold(word) for airport in _index().airports
                  for name in (airport.payload["name"], *airport.payload["aliases"]) for word in name.split() if "-" in word}
    return cities, hyphenated


@lru_cache(maxsize=1)
def _carriers_by_short_name():
    """ "United" and "United Airlines" are the same airline; names that would be ambiguous are left out."""
    owners = {}
    for carrier in _index().carriers:
        short = COMPANY_ENDING.sub("", text_match.fold(carrier.payload["name"]))
        owners.setdefault(short, []).append(carrier.payload)
    return {short: found[0] for short, found in owners.items() if len(found) == 1}


@lru_cache(maxsize=1)
def _searchable():
    """(entity, folded aliases): a plain substring test first, because this runs on every page view."""
    marks = text_match.CASE_SENSITIVE_MARK + text_match.STEM_MARK
    index = _index()
    return [[(entity, [text_match.fold(term.strip(marks)) for term in entity.terms.terms]) for entity in kind] for kind in (index.carriers, index.groups)]


@lru_cache(maxsize=2048)
def _carrier_spans(text):
    """(start, end, airline) in order of appearance. "Emirates" in "United Arab Emirates" and a group name are not airlines."""
    prepared = text_match.prepare(text)
    carriers, groups = ([(start, end, entity.payload) for entity, aliases in kind if any(alias in prepared.folded for alias in aliases)
                         for _, start, end in entity.terms.spans(prepared)] for kind in _searchable())
    excluded = [(start, end) for _, start, end in _index().exclusions.spans(prepared)] if carriers else []

    def is_shadowed(start, end):
        inside_longer = any(s <= start and end <= e and e - s > end - start for s, e, _ in carriers + groups)
        return inside_longer or any(s <= start and end <= e for s, e in excluded)

    return tuple(sorted((span for span in carriers if not is_shadowed(span[0], span[1])), key=lambda span: span[:2]))


def carriers_in(text):
    """Known airlines in the text, in order of appearance, as (name, iata, slug)."""
    return tuple(dict.fromkeys((c["name"], c["iata"], c["slug"]) for _, _, c in _carrier_spans(str(text or ""))))


def _is_word(token, words):
    plain = text_match.fold(token).strip(".,:;!?()'\"|")
    return plain in words or any(part in words for part in plain.split("-") if "-" in plain)


def _words_before_verb(text):
    """Returns (words, has_verb). "Belgrade to Miami: ..." opens with a route, not with a subject."""
    words, tokens = [], str(text or "").split()
    for position, token in enumerate(tokens):
        is_season = bool(re.search(r"\d{2}", token))
        if _is_word(token, ACTION_WORDS) or is_season:
            is_city_pair = token.lower() == "to" and not any(_is_word(word, ACTION_WORDS) for word in tokens[position + 1:position + 2])
            return ([] if is_city_pair else words), True
        words.append(token)
    return words, False


def headline_subject(text):
    """The airline a headline is about: the name before the first verb. Returns (name, iata, slug) or None."""
    words, has_verb = _words_before_verb(text)
    if len(words) > 1 and POSSESSIVE.search(words[0]):
        words = words[1:]
    subject = " ".join(words)
    known = carriers_in(subject)
    first = PARTNER_SPLIT.split(subject)[0].strip(" :'\"")
    if known and (known[0] in carriers_in(first) or not _looks_like_airline(first)):
        return known[0]
    short = _carriers_by_short_name().get(COMPANY_ENDING.sub("", text_match.fold(first)))
    if short:
        return short["name"], short["iata"], short["slug"]
    if not has_verb or not _looks_like_airline(first):
        return None
    return first, "", text_match.fold(first).replace(" ", "-")


def _looks_like_airline(name):
    words = [text_match.fold(word).strip(".,'") for word in name.split()]
    if not words or len(words) > MAX_PLACE_WORDS or not name[0].isupper():
        return False
    if any(word[0].islower() and not word.startswith("d") for word in name.split()):
        return False
    is_named_airline = any(word in AIRLINE_WORDS for word in words)
    is_generic = all(word in GENERIC_SUBJECT_WORDS or word in AIRLINE_WORDS for word in words) or words[0] in GENERIC_SUBJECT_WORDS
    has_generic_word = not is_named_airline and any(word in GENERIC_SUBJECT_WORDS for word in words)
    if is_generic or has_generic_word or " ".join(words) in _countries():
        return False
    names_a_city = any(city in " ".join(words) for city in _known_places()[0])
    return is_named_airline or not names_a_city


def find_carrier(headline, source_title):
    """The headline decides, because the card shows the story that the headline tells."""
    for text in (headline, source_title):
        subject = headline_subject(text)
        if subject:
            return subject
    named = carriers_in(headline) or carriers_in(source_title)
    return named[0] if named else None


def _without_carriers(text, carrier_name):
    """Blank out airline names, so that "VietJet Air Bangkok" cannot read as a city."""
    raw = text_match.prepare(text).raw
    for start, end, _ in reversed(_carrier_spans(text)):
        raw = raw[:start] + CARRIER_GAP + raw[end:]
    return re.sub(rf"(?<!\w){re.escape(carrier_name)}(?!\w)", CARRIER_GAP, raw, flags=re.IGNORECASE)


def _is_place_word(token):
    bare = token.strip("(),.:;!?'\"")
    return bool(bare) and bare[0].isupper() and not any(ch.isdigit() for ch in bare) and not _is_word(bare, NOT_PLACE_WORDS)


def _tidy(words):
    while words and words[0].lower() in CONNECTORS and words[0].islower():
        words = words[1:]
    while words and (words[-1].lower() in CONNECTORS and words[-1].islower() or words[-1] == "/"):
        words = words[:-1]
    place = " ".join(words).strip(" ,.:;!?'\"/")
    if place.count("(") != place.count(")"):
        place = place.split("(")[0].strip()
    return place if 0 < len(words) <= MAX_PLACE_WORDS and len(place) >= 3 else ""


def _place_before(text):
    words = []
    for token in reversed(text.split()):
        ends_phrase = token[-1] in STRONG_PUNCTUATION and not (words and token in {"St.", "Ft.", "Mt."})
        if (words or token[-1] == "|") and ends_phrase:
            break
        if not (_is_place_word(token) or words and token in CONNECTORS):
            break
        words.insert(0, token)
    return _tidy(words)


def _place_after(text):
    """Returns (place, rest of the text after it)."""
    words, tokens = [], text.split()
    for position, token in enumerate(tokens):
        is_joint = words and (token in CONNECTORS or token == "/")
        if not (_is_place_word(token) or is_joint):
            break
        words.append(POSSESSIVE.sub("", token))
        is_end = token[-1] in STRONG_PUNCTUATION and token not in {"St.", "Ft.", "Mt."}
        if is_end or POSSESSIVE.search(token):
            break
    return _tidy(words), " ".join(tokens[len(words):])


def _has_known_city(*places):
    cities = _known_places()[0]
    return any(city in text_match.fold(place) for place in places for city in cities)


def _is_hyphenated_name(text, position):
    start, end = text.rfind(" ", 0, position) + 1, text.find(" ", position)
    word = text[start:end if end >= 0 else None].strip(".,()").replace("–", "-")
    return text_match.fold(word) in _known_places()[1]


def _dash_pair(text):
    """Dashes with spaces or a real en dash come first; a plain hyphen also joins ordinary words."""
    matches = list(SEPARATOR.finditer(text))
    for match in sorted(matches, key=lambda found: found[0] == "-"):
        is_hyphen = match[0] == "-"
        left, (right, rest) = _place_before(text[:match.start()]), _place_after(re.split(r"\s+[–—-]\s+|[–—]", text[match.end():])[0])
        if not left or not right or left.lower() == right.lower():
            continue
        if is_hyphen:
            next_word = rest.split()[0] if rest else ""
            has_known_end = _has_known_city(left, right) or left in _airport_cities() or right in _airport_cities()
            if not (_is_word(next_word, ROUTE_NOUNS) and has_known_end):
                continue
        if not match[0].startswith(" ") and _is_hyphenated_name(text, match.start()):
            continue
        places = [left, right]
        onward = re.match(r"\s*[–—]\s*", text[match.end():][len(right):]) if text[match.end():].startswith(right) else None
        third = _place_after(re.split(r"[–—]", text[match.end() + len(right) + onward.end():])[0])[0] if onward else ""
        return places + ([third] if third else [])
    return []


def _spoken_pair(text):
    for match in SPOKEN_PAIR.finditer(text):
        left = _place_before(match["linked"] or text[:match.start()])
        if match["linked"] and left != match["linked"]:
            continue
        right = _place_after(text[match.end():])[0]
        is_certain = bool(match["linked"]) or _has_known_city(left, right)
        if left and right and left.lower() != right.lower() and is_certain:
            return [left, right]
    return []


def _with_city_names(places):
    """SIN – DXB reads as Singapore – Dubai when every code is known. "Alaska SFO" is the airline and a code."""
    cities = {airport.payload["iata"]: airport.payload["city"] for airport in _index().airports}
    codes = [SINGLE_CODE.match(place) for place in places]
    if not all(codes):
        return places
    names = [cities.get(code[1]) for code in codes]
    return names if all(names) and len(set(names)) == len(names) else [code[1] for code in codes]


def _usable(text, carrier_name, needs_name):
    """A sentence about another airline says nothing about this airline's route."""
    others = [name for name, _, _ in carriers_in(text)]
    short = COMPANY_ENDING.sub("", text_match.fold(carrier_name))
    is_named = carrier_name in others or short in text_match.fold(text)
    return is_named or not (others or needs_name)


def _code_suffix(places, texts):
    """(PEK–VTE) helps a professional reader, but only when the codes are known to be these cities."""
    cities = _airport_cities()
    for text in texts:
        for codes in CODE_PAIR.findall(text):
            known = [(cities[code], text_match.fold(place)) for code, place in zip(codes, places) if code in cities]
            if known and all(city in place for city, place in known):
                return f" ({'–'.join(codes)})"
    return ""


def _is_named_for(text, place, carrier_name):
    """In "X adds flights, while Y starts A–B" the route belongs to Y, the airline named last before it."""
    position = text_match.prepare(text).raw.find(place)
    before = [payload["name"] for start, _, payload in _carrier_spans(text) if start < position]
    return not before or before[-1] == carrier_name


def find_route_pair(headline, source_title, data_points, lead, carrier_name):
    """"A – B" as the story writes it, or an empty text when it names no single route."""
    subject = headline_subject(source_title)
    is_short_name = subject is not None and carrier_name.lower().startswith(subject[0].lower() + " ")
    is_same_airline = subject is None or subject[0] == carrier_name or is_short_name or _usable(source_title, carrier_name, True)
    has_partner = len(PARTNER_SPLIT.split(" ".join(_words_before_verb(headline)[0]))) > 1
    has_several_airlines = has_partner or len(carriers_in(headline)) > 1
    titles = [text for text in ([source_title] if is_same_airline else []) + [headline] if text and not text.isupper()]
    details = list(data_points) + SENTENCE_END.split(lead)
    texts = titles + [text for text in details if _usable(text, carrier_name, has_several_airlines)]
    for text in texts:
        plain = COMPOUND_PLACES.sub(rf"\1{JOINED}", _without_carriers(text, carrier_name))
        places = [place.replace(JOINED, " ") for place in _with_city_names(_dash_pair(plain) or _spoken_pair(plain))]
        is_shared_route = "codeshare" in f"{headline} {source_title}".lower()
        has_owner = is_shared_route or not places or _is_named_for(text, places[0], carrier_name)
        has_continent = any(text_match.fold(place) in CONTINENTS for place in places)
        if places and has_owner and not has_continent:
            return " – ".join(places) + (_code_suffix(places, titles + details) if len(places) == 2 else "")
    return ""
