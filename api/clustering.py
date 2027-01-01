"""Group articles that report the same event (deterministic, no LLM). Settings: config/clustering.json."""

import html
import json
import re
from functools import lru_cache
from pathlib import Path

try:
    from . import entities as entity_matching, source_registry, text_match
except ImportError:
    import entities as entity_matching
    import source_registry
    import text_match


CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "clustering.json"
TOKEN_PATTERN = re.compile(r"[a-z0-9]{3,}")
ENTITY_KINDS = ("groups", "carriers", "airports", "aircraft")
YEAR_RANGE = range(1900, 2100)
NUMBER_PATTERN = re.compile(r"(?<![\w.])\d{2,5}(?![\w])")
MODEL_PATTERN = re.compile(r"(?<!\w)[a-z]+-?\d[a-z0-9-]*(?!\w)")
ENTITY_NAME_FIELDS = ("name", "slug", "iata", "code", "family")


PHRASE_REPLACEMENTS = (
    (re.compile(r"\bfederal\s+aviation\s+administration\b"), "faa"),
    (re.compile(r"\beuropean\s+union\s+aviation\s+safety\s+agency\b"), "easa"),
    (re.compile(r"\bdepartment\s+of\s+transportation\b"), "dot"),
    (re.compile(r"\bturkish\s+airlines\b"), "thy"),
    (re.compile(r"\bturk\s+hava\s+yollari\b"), "thy"),
    (re.compile(r"\b737\s+max[\s-]+(7|8|9|10)\b"), r"737-\1"),
    (re.compile(r"\bb737[\s-]+(7|8|9|10)\b"), r"737-\1"),
)
TOKEN_CANONICAL_MAP = {
    "certified": "certification",
    "certifies": "certification",
    "certify": "certification",
    "grounded": "grounding",
    "grounds": "grounding",
    "acquires": "acquisition",
    "acquired": "acquisition",
    "merging": "merger",
    "merges": "merger",
    "cancels": "cancellation",
    "cancelled": "cancellation",
    "canceled": "cancellation",
    "cancellations": "cancellation",
    "delivers": "delivery",
    "delivered": "delivery",
    "deliveries": "delivery",
}


def _normalize_phrases(folded_text):
    for pattern, replacement in PHRASE_REPLACEMENTS:
        folded_text = pattern.sub(replacement, folded_text)
    return folded_text


def load_clustering_config():
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def title_tokens(title, generic):
    folded = _normalize_phrases(text_match.fold(title))
    tokens = set()
    for token in TOKEN_PATTERN.findall(folded):
        canonical = TOKEN_CANONICAL_MAP.get(token, token)
        if canonical not in source_registry.TITLE_STOP_WORDS and canonical not in generic:
            tokens.add(canonical)
    return tokens


def entity_ids(article, config=None):
    """Strong entities only: carriers, groups, airports and specific aircraft variants (never a whole family)."""
    entities = article.get("entities") or {}
    broad = set((config or {}).get("broad_aircraft_codes", []))
    return {
        item["entity_id"] for kind in ENTITY_KINDS for item in entities.get(kind, [])
        if item.get("entity_id") and not (kind == "aircraft" and item.get("code") in broad)
    }


def _ids(article, kinds, config):
    entities = article.get("entities") or {}
    broad = set(config.get("broad_aircraft_codes", []))
    return {
        item["entity_id"] for kind in kinds for item in entities.get(kind, [])
        if item.get("entity_id") and not (kind == "aircraft" and item.get("code") in broad)
    }


EARNINGS_TITLE_TERMS = {
    "earnings", "quarterly", "quarter", "revenue", "profit", "loss",
    "outlook", "guidance", "results", "zarar", "gelir", "kar", "ceyrek",
}


def signals(article, config):
    """Distinctive facts in the title and the start of the description: numbers, model designators, engine makers."""
    raw_text = html.unescape(f"{article.get('title', '')} {str(article.get('description', ''))[:config['signal_description_chars']]}")
    text = _normalize_phrases(text_match.fold(raw_text))
    models = {token for token in MODEL_PATTERN.findall(text) if not token.isdigit()}
    # Digits that belong to a model designator (the 130 in c-130j) are not a second, independent number.
    without_models = MODEL_PATTERN.sub(" ", text)
    found = {number for number in NUMBER_PATTERN.findall(without_models) if int(number) not in YEAR_RANGE}
    found |= models
    found |= {f"maker:{maker}" for maker in config["makers"] if re.search(rf"(?<!\w){re.escape(maker)}(?!\w)", text)}
    return found


def compatible_types(left, right):
    left_type, right_type = left.get("event_type"), right.get("event_type")
    return left_type is None or right_type is None or left_type == right_type


def entity_words(article, generic):
    """Words that merely name the entities (so 'Lufthansa' or 'A350' never counts as shared evidence)."""
    entities = article.get("entities") or {}
    words = set()
    for kind in ENTITY_KINDS:
        for item in entities.get(kind, []):
            text = " ".join(str(item.get(field, "")).replace("-", " ") for field in ENTITY_NAME_FIELDS)
            words |= title_tokens(text, generic)
    return words


def is_roundup(article, config):
    folded = text_match.fold(article.get("title", ""))
    return any(term in folded for term in config["roundup_terms"])


def _shares_carrier_and_variant(left, right, config):
    carriers = _ids(left, ("carriers", "groups"), config) & _ids(right, ("carriers", "groups"), config)
    variants = _ids(left, ("aircraft",), config) & _ids(right, ("aircraft",), config)
    return bool(carriers and variants)


def _shares_distinctive_signals(left, right, config):
    shared = signals(left, config) & signals(right, config)
    has_number = any(item.isdigit() for item in shared)
    has_model_or_maker = any(not item.isdigit() for item in shared)
    return len(shared) >= config["min_shared_signals"] and has_number and has_model_or_maker


def _shares_variant_milestone(left, right, config):
    """Same specific aircraft variant + rare program milestone (e.g. FAA 737-10 / 737 MAX 10 certification)."""
    variants = _ids(left, ("aircraft",), config) & _ids(right, ("aircraft",), config)
    milestones = set(config.get("program_milestones") or ())
    if not (variants and milestones):
        return False
    generic = set(config["generic_tokens"])
    left_tokens = title_tokens(f"{left.get('title', '')} {str(left.get('description', ''))[:240]}", generic)
    right_tokens = title_tokens(f"{right.get('title', '')} {str(right.get('description', ''))[:240]}", generic)
    return bool(left_tokens & right_tokens & milestones)


def _shares_carrier_earnings(left, right, config):
    """Official release and financial wire covering the same single carrier's earnings within 24 hours."""
    if abs(left.get("timestamp", 0) - right.get("timestamp", 0)) > 24 * 3600:
        return False
    allowed_types = {None, "airline_financials"}
    if left.get("event_type") not in allowed_types or right.get("event_type") not in allowed_types:
        return False
    left_carriers = _ids(left, ("carriers", "groups"), config)
    right_carriers = _ids(right, ("carriers", "groups"), config)
    if len(left_carriers) != 1 or left_carriers != right_carriers:
        return False
    generic = set(config["generic_tokens"])
    own = entity_words(left, generic) | entity_words(right, generic)
    left_title = title_tokens(left.get("title", ""), generic) - own
    right_title = title_tokens(right.get("title", ""), generic) - own
    if not ((left_title & EARNINGS_TITLE_TERMS) and (right_title & EARNINGS_TITLE_TERMS)):
        return False
    shared_context = (left_title - EARNINGS_TITLE_TERMS) & (right_title - EARNINGS_TITLE_TERMS)
    return len(shared_context) >= 1 or ("quarterly" in (left_title | right_title) and (left.get("event_type") == "airline_financials" or right.get("event_type") == "airline_financials"))


@lru_cache(maxsize=1)
def _entity_index():
    return entity_matching.EntityIndex.from_csv()


@lru_cache(maxsize=4096)
def _title_airlines(title):
    """Airlines named in a title, each under its group so that British Airways and IAG agree."""
    found = _entity_index().find(title)
    return frozenset(item.get("group_entity_id") or item["entity_id"] for item in found["carriers"]) | frozenset(item["entity_id"] for item in found["groups"])


def _is_airline_list(article, airlines, config):
    carriers = (article.get("entities") or {}).get("carriers", [])
    return not airlines and len(carriers) > config["max_carriers_per_story"]


def _have_different_subjects(left, right, config):
    left_airlines, right_airlines = _title_airlines(left.get("title", "")), _title_airlines(right.get("title", ""))
    if left_airlines and right_airlines:
        return not left_airlines & right_airlines
    return _is_airline_list(left, left_airlines, config) or _is_airline_list(right, right_airlines, config)


def same_story(left, right, config):
    window = config["window_hours"] * 3600
    if abs(left.get("timestamp", 0) - right.get("timestamp", 0)) > window:
        return False
    if source_registry.title_similarity(left.get("title", ""), right.get("title", "")) >= config["title_similarity"]:
        return True
    if is_roundup(left, config) or is_roundup(right, config):
        return False
    return _share_evidence(left, right, config) and not _have_different_subjects(left, right, config)


def _share_evidence(left, right, config):
    if compatible_types(left, right) and _shares_carrier_and_variant(left, right, config):
        return True
    if compatible_types(left, right) and _shares_variant_milestone(left, right, config):
        return True
    if _shares_carrier_earnings(left, right, config):
        return True
    if compatible_types(left, right) and _shares_distinctive_signals(left, right, config):
        return True
    if not (entity_ids(left, config) & entity_ids(right, config)):
        return False
    generic = set(config["generic_tokens"])
    own_words = entity_words(left, generic) | entity_words(right, generic)
    shared = (title_tokens(left.get("title", ""), generic) - own_words) & (title_tokens(right.get("title", ""), generic) - own_words)
    distinctive = [token for token in shared if any(char.isdigit() for char in token) or len(token) >= config["distinctive_min_length"]]
    return len(shared) >= config["min_shared_tokens"] and len(distinctive) >= config["min_distinctive_tokens"]


def cluster_articles(articles, config=None):
    """Lists of article indexes, one list per story, in order of first appearance."""
    config = config or load_clustering_config()
    parent = list(range(len(articles)))

    def find(index):
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for i in range(len(articles)):
        for j in range(i + 1, len(articles)):
            if same_story(articles[i], articles[j], config):
                parent[find(i)] = find(j)
    groups = {}
    for index in range(len(articles)):
        groups.setdefault(find(index), []).append(index)
    return sorted(groups.values(), key=lambda indexes: indexes[0])
