"""Narrative (LLM) step.

A story's narrative is generated once and stored with its story_id, so an unchanged story never
costs a call. Pending stories are sent in ONE batched request; 429/5xx answers are retried with
exponential backoff and, when that fails, the stories simply stay narrative_status="pending" and are
tried again on the next run. Scores, badges, ordering and the archive never depend on this step.
"""

import json
import ssl
import time
import unicodedata
from difflib import SequenceMatcher
import urllib.error
import urllib.request
from datetime import datetime, timezone
import re
from pathlib import Path

try:
    from . import language, narrative_style
except ImportError:
    import language
    import narrative_style


BASE_DIR = Path(__file__).resolve().parent.parent
NARRATIVE_CONFIG_PATH = BASE_DIR / "config" / "narrative.json"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
NARRATIVE_DONE, NARRATIVE_PENDING = "done", "pending"
IMPACT_LABELS = {"Positive", "Negative", "Neutral", "Competitive Headwind"}
MAX_TEXT_LENGTH = 1200
LANGUAGE_NAMES = {"en": "English", "tr": "Turkish"}
# Characters of publisher text below which a source is short or medium; it decides how much the model may write.
SHORT_SOURCE_CHARS, MEDIUM_SOURCE_CHARS = 600, 2000


class NarrativeUnavailable(RuntimeError):
    """The LLM could not be reached or kept answering with a retryable error."""


def load_narrative_config():
    return json.loads(NARRATIVE_CONFIG_PATH.read_text(encoding="utf-8"))


SYSTEM_PROMPT = """You write authoritative, Financial-Times and Aviation-Week grade executive intelligence briefs for global aviation leaders (network planning, fleet strategy, airline finance, MRO, airports, and leasing).
Rules:
- Use ONLY facts present in the provided items (including corroborating_headlines when present). Never invent figures, names, fleets, routes, or operators.
- Name a person only when the item itself names that person. Never add an office holder from memory: write "the US President" or "the airline's CEO" when the item gives no name.
- Copy numbers, percentages, currencies, flight frequencies, and capacities accurately and keep comparative figures together (for example airport A versus airport B, or revenue growth versus fuel cost change).
- When `corroborating_headlines` lists multiple publishers covering the same event from complementary angles (e.g., an official airline release and a financial wire), synthesize all confirmed facts cohesively.
- Do not attribute anything to a carrier that the item does not name. The analysis is global; do not single out any one airline.
- Every item has target_language: "en" (English) or "tr" (Turkish). Write headline, lead, detailed_analysis, data_points, strategic_impact, the details of market_exposure and why_it_matters strictly in `target_language`, translating accurately if the source item is in Turkish or another language.
- An item with `language_correction` was answered in the wrong language before. Follow that instruction for every field of the item.
- Numbers, dates, proper names, aircraft types, airport and airline codes come from the item and are never changed, converted, rounded or re-spelled by the translation. market_exposure impact stays one of the English labels listed below.
- For "tr", write natural Turkish as an aviation professional would (havayolu, uçuş, hat, filo, sefer, yolcu, birim gelir/maliyet); avoid word-for-word English calques. Established industry terms may stay as they are (ASK, RPK, doluluk oranı, yield, slot, codeshare, MRO, SAF, CASK, RASK).
- Never include raw social prefixes (`RT @...`), RSS timestamps (`Published at 0530PCT...`), hashtags, emojis, or meta-filler phrases ("An article highlights...", "Recent data sheds light on...", "Separately,") in headline, lead, or bullets.
- Open `lead` directly with the primary actor and confirmed operational, financial, fleet, or regulatory development in 1 to 3 complete sentences (Who, What, Route/Fleet/Financial scope, and Timeline). Never merely repeat the headline as the lead.
- Each story covers one event. When `description` or `corroborating_headlines` also mention another airline's unrelated news, leave that news out.
- `source_length` says how much text the publisher gave. "short": a lead of 1 to 2 sentences and at most 2 bullets. "medium": at most 4 bullets. "long": 3 to 5 bullets that cover the whole text, not only its opening. A short, complete story is better than a padded one.
- Every bullet adds a fact that the lead does not have. Leave out bullets that only describe the source, its method or its importance.
- `why_it_matters` names who is affected (an airline, airport, lessor, regulator or group of passengers) and what changes for them, and rests on a figure, date, route or comparison from the item. Good: "Airlines that planned on the spring forecast of 2.7% growth now face 1.7%, with Northwestern Europe lagging the south and east." Bad: "The revision highlights the sensitivity of the network to geopolitical volatility."
- `strategic_impact` follows the same rule and says something `why_it_matters` does not: the next decision, deadline, competitor or cost the item points to. Neither field restates the lead, and each stays under 30 words.
- In both fields never use underscores, highlights, reinforces, reflects, signals, demonstrates, illustrates or emphasizes, and never say that something is critical, vital, essential, strategic or robust. When the item supports no concrete sentence, return "".
- An item with basis "headline_only" comes from a press headline feed: only its title and a short summary exist. Write a clear 1 to 2 sentence executive lead and 1 to 2 concise analytical bullets strictly from what they state, in your own words. Do not add any number, date, percentage, count, price, ranking or other figure that is not literally in the title or summary, and never estimate one. data_points holds only figures that appear literally in the title or summary, otherwise [].
- CRITICAL FOCUS ON EXECUTIVE KPIs & ANALYTICAL DEPTH (`data_points` & `detailed_analysis`):
  * `data_points` is STRICTLY for self-explanatory quantified operational, commercial, fleet, or financial metrics WITH both their unit AND subject (e.g. "42,060 new aircraft forecast", "+4.6% YoY cargo CTK growth", "$1.3B operating profit", "86.4% load factor", "2x weekly CAN–ADD flights", "Up to 74 E195-E2 order", "6 E195-E2 delivered").
  * NEVER put bare contextless fragments ("2 weekly", "5 weekly", "160-seater"), standalone calendar years ("2026", "2026-2045"), calendar dates ("Oct 22, 2026", "15 Dec 2027"), timetable codes ("NW26", "25OCT26", "1HNS27"), bare aircraft models without a count ("787", "A350-900", "Airbus A320"), bare flight numbers ("SQ876", "EK068"), or page/anniversary ordinals ("18-page", "26th") into `data_points`.
  * For regular full-text items (`basis` is empty):
    - Extract up to 6 self-explanatory quantified KPIs into `data_points` (or `[]` if the source contains no concrete metrics).
    - Write specific bullets in `detailed_analysis`, as many as `source_length` allows, with the key operational facts of the text: exact routes/hubs, aircraft gauge/variants, frequency changes, effective dates, regulatory orders, counterparties, and unit-revenue/cost or capacity implications.
- Return pure JSON: {"stories": [ ... ]} with exactly one object per input item, using the item's story_id unchanged.
Each object has: story_id, headline (one crisp active-voice executive headline, max 15 words), lead (1 to 3 substantive sentences), detailed_analysis (array of concrete analytical bullet strings), data_points (array of self-contained KPI strings with subject + unit; empty when none), strategic_impact (1 concrete sentence on network, capacity, unit revenue/cost, fleet or hub competition, or ""), market_exposure (array of {carrier, impact, details} for named carriers, airports, regulators or manufacturers whose business the event changes, never the publisher or author of a report; impact is one of Positive, Negative, Neutral, Competitive Headwind), why_it_matters (one concrete sentence, or "")."""


RETWEET_CLEAN_PATTERN = re.compile(r"^(?:RT\s+@\w+:\s*)+", re.IGNORECASE)
MONTH_NAMES = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|"
    r"ocak|şubat|subat|mart|nisan|mayıs|mayis|haziran|temmuz|ağustos|agustos|eylül|eylul|ekim|kasım|kasim|aralık|aralik)"
)
JUNK_DATA_POINT_PATTERNS = (
    # Bare year or year range: "2026", "2026 - 2045", "2026/27"
    re.compile(r"^(?:fy\s*)?(?:19|20)\d{2}(?:\s*[-–/]\s*(?:19|20)?\d{2,4})?$", re.IGNORECASE),
    # Season + year: "Autumn 2026", "Northern winter 2026/27", "1H Summer 2027", "late-Oct 2026"
    re.compile(r"^(?:(?:northern|southern|1h|2h|early|mid|late)[-\s]+)*(?:spring|summer|autumn|fall|winter|q[1-4]|h[12])\s*(?:19|20)?\d{2}(?:[/–-]\d{2,4})?$", re.IGNORECASE),
    # Calendar dates: "Oct. 22, 2026", "15 December 2027", "21 October", "18 Eylül-15 Ekim", "late-Oct 2026"
    re.compile(rf"^(?:(?:early|mid|late)[-\s]+)?(?:\d{{1,2}}\s*[-–]\s*)?(?:\d{{1,2}}\.?\s+{MONTH_NAMES}|{MONTH_NAMES}\.?(?:\s+\d{{1,2}})?)(?:[,\s]+(?:19|20)\d{{2}})?(?:\s*[-–]\s*\d{{1,2}}\s+{MONTH_NAMES})?$", re.IGNORECASE),
    re.compile(rf"^{MONTH_NAMES}\.?\s+(?:19|20)\d{{2}}$", re.IGNORECASE),
    re.compile(r"^\d{4}-\d{2}-\d{2}$"),
    # IATA timetable / schedule codes: "1HNS27", "NW26", "NS27", "25OCT26", "03DEC26"
    re.compile(r"^(?:[12]H)?(?:NW|NS)\d{2}(?:/\d{2})?$", re.IGNORECASE),
    re.compile(r"^\d{2}(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)\d{2}$", re.IGNORECASE),
    # Bare aircraft model without count: "787", "737-800", "A350-900", "Airbus A320", "Airbus A320ceo/320neo", "Boeing 787-9"
    re.compile(r"^(?:(?:airbus|boeing|embraer|atr|bombardier|comac)\s+)?(?:[ab]?\d{3}(?:[-\s]?(?:\d{1,4}|max(?:\s*[-–]?\s*\d{1,2})?|neo|ceo|xlr|lr|er|bcf|sf|f|x))*(?:/\d{3}(?:neo|ceo)?)?|e-?1[79][05](?:-e2)?|atr\s*72(?:-\d{3})?|c919)$", re.IGNORECASE),
    # Bare flight number: "EK068", "SQ876", "FS7625"
    re.compile(r"^[A-Z0-9]{2}\s?\d{2,4}[A-Z]?$"),
    # Bare ordinal / page count / contextless frequency or seat count / bare 1-2 digit number: "18-page", "26th", "3 weekly", "160-seater"
    re.compile(r"^\d+\s*-\s*page$", re.IGNORECASE),
    re.compile(r"^\d+(?:\s*[-–]\s*\d+)?\s*(?:x\s*)?(?:weekly|daily|monthly|times\s+weekly)$", re.IGNORECASE),
    re.compile(r"^\d+\s*-\s*seater$", re.IGNORECASE),
    re.compile(r"^(?:\d+(?:st|nd|rd|th)|first|second|third|fourth|fifth)(?:\s+(?:consecutive\s+)?year)?$", re.IGNORECASE),
    re.compile(r"^\d{1,2}$"),
)


def is_junk_data_point(value):
    text = str(value or "").strip()
    if not text:
        return True
    return any(pattern.match(text) for pattern in JUNK_DATA_POINT_PATTERNS)


def clean_data_points(values):
    """Keep genuine KPIs/metrics while stripping standalone dates, years, timetable codes, flight codes and bare aircraft models."""
    if not isinstance(values, list):
        return []
    cleaned = []
    seen = set()
    for item in values:
        text = _text(item)
        if not text or is_junk_data_point(text):
            continue
        # Reject text with zero digits if it came from LLM extraction unless it is a pre-stored non-LLM test fixture
        key = text.casefold()
        if key not in seen:
            seen.add(key)
            cleaned.append(text)
    return cleaned


def _best_source_text(story, description_limit):
    desc = str(story.get("source_description") or "")
    if story.get("basis") == "headline_only":
        return desc[:min(description_limit, 300)]
    if story.get("license_required") or story.get("license_status") == "paid":
        return ""
    body = str(story.get("article_body") or "")
    if not body:
        return desc[:description_limit]
    if not desc or desc in body:
        return body[:description_limit]
    if body in desc:
        return desc[:description_limit]
    if " | [" in desc:
        return f"{desc}\n\n{body}"[:description_limit]
    return (body if len(body) > len(desc) else desc)[:description_limit]


def source_length(text):
    if len(text) < SHORT_SOURCE_CHARS:
        return "short"
    return "medium" if len(text) < MEDIUM_SOURCE_CHARS else "long"


def build_request_items(stories, description_limit):
    items = []
    for story in stories:
        corroborating = [
            f"{s.get('name', '')}: {s.get('title', '')}".strip(": ")
            for s in (story.get("sources") or [])[:5]
            if isinstance(s, dict) and s.get("title")
        ]
        description = _best_source_text(story, description_limit)
        entry = {
            "story_id": story["story_id"],
            "title": story.get("original_source", {}).get("title") or story.get("headline", ""),
            "source": story.get("original_source", {}).get("source_name", ""),
            "published_at": story.get("published_at", ""),
            "event_type": story.get("event_type"),
            "description": description,
            "source_length": source_length(description),
            "publishers": story.get("source_count", 1),
            "target_language": language.story_language(story),
            "basis": story.get("basis", ""),
        }
        if len(corroborating) > 1:
            entry["corroborating_headlines"] = corroborating
        if needs_language_rewrite(story):
            wanted = LANGUAGE_NAMES[entry["target_language"]]
            entry["language_correction"] = f"The previous version was not in {wanted}. Write every field in {wanted}, even though the source is in another language."
        items.append(entry)
    return items


def _text(value):
    if not isinstance(value, (str, int, float)):
        return ""
    cleaned = RETWEET_CLEAN_PATTERN.sub("", str(value).strip())
    return cleaned[:MAX_TEXT_LENGTH]


def _text_list(value):
    return [_text(item) for item in value if isinstance(item, (str, int, float)) and _text(item)] if isinstance(value, list) else []


def _exposure(value):
    exposures = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, dict) and _text(item.get("carrier")):
            impact = _text(item.get("impact")) if _text(item.get("impact")) in IMPACT_LABELS else "Neutral"
            exposures.append({"carrier": _text(item["carrier"]), "impact": impact, "details": _text(item.get("details"))})
    return exposures


def parse_narratives(response, expected_ids):
    """{story_id: narrative fields}; unknown ids are dropped, items without a headline or lead ignored."""
    text = response["candidates"][0]["content"]["parts"][0]["text"]
    items = json.loads(text).get("stories", [])
    parsed = {}
    for item in items if isinstance(items, list) else []:
        story_id = item.get("story_id") if isinstance(item, dict) else None
        if story_id not in expected_ids or not _text(item.get("headline")) or not _text(item.get("lead")):
            continue
        parsed[story_id] = {
            "headline": _text(item["headline"]),
            "lead": _text(item["lead"]),
            "detailed_analysis": _text_list(item.get("detailed_analysis")),
            "data_points": [dp for dp in clean_data_points(item.get("data_points")) if any(ch.isdigit() for ch in dp)],
            "strategic_impact": _text(item.get("strategic_impact")),
            "market_exposure": _exposure(item.get("market_exposure")),
            "why_it_matters": _text(item.get("why_it_matters")),
        }
    return parsed


def post_to_gemini(items, api_key, config, silent_models):
    """One answer from the first configured model that gives one; raises the last error for retry.

    A model that does not answer in time is added to `silent_models` and not asked again in this run.
    """
    payload = {
        "contents": [{"parts": [{"text": SYSTEM_PROMPT}, {"text": "ITEMS:\n" + json.dumps(items, ensure_ascii=False)}]}],
        "generationConfig": {"temperature": config["temperature"], "responseMimeType": "application/json"},
    }
    fallbacks = config.get("fallback_models") or ["gemini-3-flash-preview", "gemini-2.5-pro"]
    models = [config["model"]] + [m for m in fallbacks if m != config["model"]]
    last_error = TimeoutError("no model answered in time")
    for model_name in models:
        if model_name in silent_models:
            continue
        request = urllib.request.Request(
            GEMINI_URL.format(model=model_name),
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        )
        try:
            with urllib.request.urlopen(request, context=ssl.create_default_context(), timeout=config["request_timeout_seconds"]) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code in {404, 429, 500, 503}:
                continue
            raise
        except OSError as exc:          # timeouts and connection errors
            silent_models.add(model_name)
            last_error = exc
    raise last_error


def retry_delay(attempt, retry_config, retry_after=None):
    """Exponential backoff (base x 2^(attempt-1)), never beyond max_delay; a server Retry-After wins if shorter."""
    delay = min(retry_config["max_delay_seconds"], retry_config["base_delay_seconds"] * 2 ** (attempt - 1))
    if retry_after is not None:
        delay = min(retry_config["max_delay_seconds"], max(delay, retry_after))
    return delay


def call_with_backoff(send, retry_config, sleep=time.sleep):
    """Run send(); retry 429/5xx and network errors with exponential backoff, a bounded number of times."""
    attempts = retry_config["max_attempts"]
    for attempt in range(1, attempts + 1):
        try:
            return send()
        except urllib.error.HTTPError as exc:
            if exc.code not in retry_config["retry_statuses"]:
                raise NarrativeUnavailable(f"HTTP {exc.code} (not retried)") from None
            reason, retry_after = f"HTTP {exc.code}", _retry_after(exc)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason, retry_after = type(exc).__name__, None
        if attempt == attempts:
            raise NarrativeUnavailable(f"{reason} after {attempts} attempts")
        sleep(retry_delay(attempt, retry_config, retry_after))


def _retry_after(error):
    value = error.headers.get("Retry-After") if getattr(error, "headers", None) else None
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


BASIS_HEADLINE_ONLY = "headline_only"
NARRATIVE_SCHEMA_VERSION = 2
NARRATIVE_TEXT_FIELDS = ("headline", "lead", "why_it_matters", "strategic_impact", "detailed_analysis", "market_exposure")
NUMBER_PATTERN = re.compile(r"\d+(?:[.,]\d+)*")
SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
# Timetable notation: 28MAR27, 2Q27 and 1H27 mean 2027, NS27 is summer 2027 and NW26 the winter of 2026/27.
SHORT_YEAR_PATTERN = re.compile(r"(?<![A-Za-z])(?:\d{0,2}(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)|[1-4]Q|[12]H(?:NS|NW)?|NS)(\d{2})(?!\d)", re.IGNORECASE)
WINTER_PATTERN = re.compile(r"(?<![A-Za-z])(?:[12]H)?NW(\d{2})(?!\d)", re.IGNORECASE)
CENTURY = 2000
WORD_NUMBER_MAP = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
    "eleven": "11", "twelve": "12", "thirteen": "13", "fourteen": "14", "fifteen": "15",
    "sixteen": "16", "seventeen": "17", "eighteen": "18", "nineteen": "19", "twenty": "20",
    "thirty": "30", "forty": "40", "fifty": "50", "sixty": "60", "seventy": "70", "eighty": "80", "ninety": "90",
    "hundred": "100", "thousand": "1000", "twice": "2", "double": "2", "triple": "3",
    "bir": "1", "iki": "2", "üç": "3", "dört": "4", "beş": "5",
    "altı": "6", "yedi": "7", "sekiz": "8", "dokuz": "9", "on": "10",
    "yirmi": "20", "otuz": "30", "kırk": "40", "elli": "50", "yüz": "100",
}


def _digits(token):
    return re.sub(r"[.,]", "", token)


def grounded_numbers(source_text):
    """Every number written in the source (both digits and spelled-out number words), with separators removed."""
    raw = str(source_text)
    found = {_digits(token) for token in NUMBER_PATTERN.findall(raw)}
    for word in re.findall(r"[^\W\d_]+", raw.lower(), flags=re.UNICODE):
        if word in WORD_NUMBER_MAP:
            found.add(WORD_NUMBER_MAP[word])
    found.update(str(CENTURY + int(year)) for year in SHORT_YEAR_PATTERN.findall(raw))
    for year in map(int, WINTER_PATTERN.findall(raw)):
        found.update({str(CENTURY + year), str(CENTURY + year + 1), str(year + 1)})
    return found


def has_ungrounded_number(text, known):
    return any(_digits(token) not in known for token in NUMBER_PATTERN.findall(str(text)))


def _keep_grounded_sentences(text, known):
    kept = [sentence for sentence in SENTENCE_SPLIT.split(str(text).strip()) if sentence and not has_ungrounded_number(sentence, known)]
    return " ".join(kept)


def sanitize_headline_only(fields, source_text):
    """Remove every figure the model was not given. Returns (fields, number_of_removed_pieces).

    A headline-only narrative rests on a title and a short summary; a number that is in neither is invented, so the
    sentence, bullet, data point or exposure detail that carries it is dropped (the headline falls back to the title).
    """
    known = grounded_numbers(source_text)
    removed = 0
    clean = dict(fields)
    for key in ("lead", "why_it_matters", "strategic_impact"):
        kept = _keep_grounded_sentences(clean.get(key, ""), known)
        removed += kept != clean.get(key, "")
        clean[key] = kept
    for key in ("detailed_analysis", "data_points"):
        kept = [item for item in clean.get(key, []) if not has_ungrounded_number(item, known)]
        removed += len(clean.get(key, [])) - len(kept)
        clean[key] = kept
    exposures = []
    for exposure in clean.get("market_exposure", []):
        if has_ungrounded_number(exposure.get("details", ""), known):
            removed += 1
            exposure = {**exposure, "details": ""}
        exposures.append(exposure)
    clean["market_exposure"] = exposures
    return clean, removed


OFFICES = (
    r"(?:Vice )?President", r"Prime Minister", r"Minister", r"Secretary[- ]General", r"Secretary", r"Administrator", r"Governor", r"Senator",
    r"Commissioner", r"Director[- ]General", r"Chair(?:man|woman|person)?", r"CEO", r"CFO", r"COO", r"CCO",
    r"Chief (?:Executive|Financial|Operating|Commercial)(?: Officer)?",
)
NAME_WORD = r"[^\W\d_a-zß-öø-ÿ][\w’'-]*[^\W\d_]"
OFFICE_AND_NAME = re.compile(rf"\b(?P<office>{'|'.join(OFFICES)})(?P<name>(?: {NAME_WORD}){{1,3}})")
NOT_NAMES = {"general", "officer", "executive", "and", "of"}
POSSESSIVE = re.compile(r"['’]s$")
# Chemezov and Çemezov are one person; Biden and Trump are not.
SAME_NAME_SIMILARITY = 0.8
ARTICLE_NOT_NEEDED_AFTER = {"the", "a", "an", "its", "their", "his", "her", "and", "or", "as", "new", "former", "acting"}


def _plain_words(text):
    """Lower-case words without accents and apostrophes, so spelling variants of a name can be compared."""
    folded = unicodedata.normalize("NFKD", str(text).replace("ı", "i").replace("’", "").replace("'", ""))
    return re.findall(r"[^\W\d_]+", "".join(ch for ch in folded if not unicodedata.combining(ch)).lower())


def _is_known_name(words, known):
    if any(word in known or word in NOT_NAMES for word in words):
        return True
    return any(SequenceMatcher(None, word, other).ratio() >= SAME_NAME_SIMILARITY for word in words for other in known)


def _without_invented_names(text, known, invented):
    """Drop a name after an office when no source gives it; "President X has signed" becomes "The President has signed"."""
    def replace(match):
        name = match["name"].strip()
        words = _plain_words(POSSESSIVE.sub("", name))
        if not words or _is_known_name(words, known):
            return match[0]
        invented.update(words)
        before = text[:match.start()].rstrip()
        previous = before.rsplit(None, 1)[-1] if before else ""
        is_start = not previous or previous[-1] in ".!?"
        needs_article = is_start or (previous[0].islower() and previous.lower() not in ARTICLE_NOT_NEEDED_AFTER)
        article = "" if not needs_article else "The " if is_start else "the "
        return article + match["office"] + ("'s" if POSSESSIVE.search(name) else "")
    return OFFICE_AND_NAME.sub(replace, text)


def remove_invented_names(fields, source_text, title):
    """Returns (fields, number_of_changed_pieces). The model fills in office holders from memory, and that memory is out of date.

    Headlines are written in title case, where "CEO Warns" looks like a name. They are only checked for names already found in the text.
    """
    known, invented = set(_plain_words(source_text)), set()
    clean = dict(fields)
    text_keys, list_keys = ("lead", "why_it_matters", "strategic_impact"), ("detailed_analysis",)
    for key in text_keys:
        clean[key] = _without_invented_names(clean.get(key) or "", known, invented)
    for key in list_keys:
        clean[key] = [_without_invented_names(item, known, invented) for item in clean.get(key) or []]
    clean["market_exposure"] = [{**item, "details": _without_invented_names(item.get("details") or "", known, invented)} for item in clean.get("market_exposure") or []]
    if not invented:
        return fields, 0

    def is_clean(text):
        return not invented.intersection(_plain_words(text))

    def keep(text):
        return " ".join(sentence for sentence in SENTENCE_SPLIT.split(text) if is_clean(sentence))

    for key in text_keys:
        clean[key] = keep(clean[key])
    for key in list_keys:
        clean[key] = [kept for kept in map(keep, clean[key]) if kept]
    clean["market_exposure"] = [{**item, "details": keep(item["details"])} for item in clean["market_exposure"]]
    clean["lead"] = clean["lead"] or title
    if not is_clean(clean.get("headline") or ""):
        clean["headline"] = title
    before = [fields.get(key) for key in ("headline", *text_keys)] + [*(fields.get("detailed_analysis") or []), *(item.get("details") for item in fields.get("market_exposure") or [])]
    after = {*(clean.get(key) for key in ("headline", *text_keys)), *clean["detailed_analysis"], *(item["details"] for item in clean["market_exposure"])}
    return clean, sum(1 for text in before if text and text not in after)


def _source_title(story):
    return (story.get("original_source") or {}).get("title") or story.get("headline", "")


def _source_text(story):
    """Everything the publishers wrote about the story that is still stored."""
    titles = " ".join(str(s.get("title", "")) for s in (story.get("sources") or []) if isinstance(s, dict))
    return f"{_source_title(story)} {titles} {story.get('source_description', '')} {story.get('article_body', '')} {story.get('description', '')}"


def correct_stored_names(story):
    """Repair a published story. Without the publisher's text a name cannot be judged, so such a story is left alone."""
    has_source_text = story.get("basis") != BASIS_HEADLINE_ONLY and (story.get("source_description") or story.get("article_body"))
    if story.get("narrative_status") != NARRATIVE_DONE or not has_source_text:
        return 0
    clean, removed = remove_invented_names(story, _source_text(story), _source_title(story))
    if removed:
        story.update({key: clean[key] for key in NARRATIVE_TEXT_FIELDS})
    return removed


def written_language(fields, target):
    """The language a narrative is really in. The model sometimes answers a Turkish source in Turkish although English was asked for."""
    body = " ".join([fields.get("lead") or "", *(fields.get("detailed_analysis") or []), fields.get("why_it_matters") or ""])
    return "tr" if language.is_turkish_text(body) else target


def needs_language_rewrite(story):
    """A finished narrative that is labelled, or really written, in another language than the story's target language."""
    if story.get("narrative_status") != NARRATIVE_DONE:
        return False
    target = language.story_language(story)
    return (story.get("narrative_language") or "en") != target or written_language(story, target) != target


def fill_pending(stories, api_key, description_limit, config=None, post=None, sleep=time.sleep, now=None):
    """Generate narratives for stories that have none (or whose facts changed). Returns a report.

    Never raises for LLM trouble: failed stories keep narrative_status="pending".
    """
    config = config or load_narrative_config()
    silent_models = set()
    post = post or (lambda items: post_to_gemini(items, api_key, config, silent_models))
    now_iso = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    # Stories without a narrative come first; then those whose stored narrative is in the wrong language (narratives written
    # before languages existed are English). A mismatched story keeps showing its old narrative until the new one arrives.
    pending = sorted(
        (s for s in stories if s.get("narrative_status") != NARRATIVE_DONE or needs_language_rewrite(s)),
        key=lambda s: (s.get("narrative_status") == NARRATIVE_DONE, -float(s.get("relevance_score", 0)), s["story_id"]),
    )
    report = {"calls": 0, "narrated": 0, "rewritten": 0, "pending": sum(1 for s in pending if s.get("narrative_status") != NARRATIVE_DONE), "error": ""}
    names_removed = sum(correct_stored_names(story) for story in stories)
    if names_removed:
        report["names_removed"] = names_removed
    if not pending:
        return report
    if not api_key:
        report["error"] = "GEMINI_API_KEY is not configured"
        return report

    batch_size = config["max_stories_per_call"]
    queue, corrected = pending, set()
    while queue and report["calls"] < config["max_calls_per_run"]:
        batch, queue = queue[:batch_size], queue[batch_size:]
        corrected.update(story["story_id"] for story in batch if needs_language_rewrite(story))
        report["calls"] += 1
        try:
            response = call_with_backoff(lambda: post(build_request_items(batch, description_limit)), config["retry"], sleep)
            parsed = parse_narratives(response, {story["story_id"] for story in batch})
        except NarrativeUnavailable as exc:
            report["error"] = str(exc)
            break          # do not hammer an API that is refusing us; the next run tries again
        except (KeyError, IndexError, ValueError, TypeError) as exc:
            report["error"] = f"unreadable narrative response ({type(exc).__name__})"
            break
        for story in batch:
            fields = parsed.get(story["story_id"])
            if fields:
                is_headline_only = story.get("basis") == BASIS_HEADLINE_ONLY
                title = _source_title(story)
                if is_headline_only:
                    source_context = f"{title} {story.get('source_description', '')}"
                    fields, removed = sanitize_headline_only(fields, source_context)
                    report["numbers_removed"] = report.get("numbers_removed", 0) + removed
                    fields["lead"] = fields["lead"] or title
                    if has_ungrounded_number(fields["headline"], grounded_numbers(title)):
                        fields["headline"] = title
                        report["numbers_removed"] = report.get("numbers_removed", 0) + 1
                else:
                    # Enforce number grounding on regular stories when the source provides verified figures
                    source_body = _source_text(story)
                    source_nums = grounded_numbers(source_body)
                    if source_nums:
                        fields, _ = sanitize_headline_only(fields, source_body)
                        fields["lead"] = fields["lead"] or title
                        if has_ungrounded_number(fields["headline"], source_nums):
                            fields["headline"] = title
                fields, removed = remove_invented_names(fields, _source_text(story), title)
                if removed:
                    report["names_removed"] = report.get("names_removed", 0) + removed
                fields = narrative_style.tidy(fields, story, source_length(_best_source_text(story, description_limit)))
            was_rewrite = story.get("narrative_status") == NARRATIVE_DONE
            target = language.story_language(story)
            if fields and was_rewrite and written_language(fields, target) != target:
                continue           # Still the wrong language: keep the stored text, the next run asks again.
            if fields:
                story.update(fields)
                story["narrative_status"] = NARRATIVE_DONE
                story["narrative_generated_at"] = now_iso
                story["narrative_language"] = written_language(fields, target)
                story["narrative_version"] = NARRATIVE_SCHEMA_VERSION
                report["rewritten" if was_rewrite else "narrated"] += 1
        # Ask again at once, but only one time per story and run, so a stubborn answer cannot use up the quota.
        queue = queue + [story for story in batch if needs_language_rewrite(story) and story["story_id"] not in corrected]
    for story in stories:
        if story.get("basis") == BASIS_HEADLINE_ONLY and story.get("narrative_status") == NARRATIVE_DONE:
            story["source_description"] = ""      # the publisher's summary is used for this run's requests and not kept
    wrong_language = sum(1 for s in stories if needs_language_rewrite(s))
    if wrong_language:
        report["wrong_language"] = wrong_language
    report["pending"] = sum(1 for s in stories if s.get("narrative_status") != NARRATIVE_DONE)
    return report
