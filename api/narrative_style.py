"""Last check on a generated story text: no filler takeaways, no repeated bullets, no publisher posing as an affected company.

The prompt asks for all of this; the model follows it most of the time. What slips through is removed here, because an
empty field is hidden in the reader while a hollow sentence costs the reader time.
"""

import re

MAX_BULLETS = {"short": 2, "medium": 4, "long": 5}
# A text repeats another when nearly all its words are there, or half of them and it brings no new figure or name.
REPEATS_SHARE, REPEATS_SHARE_WITHOUT_NEWS = 0.8, 0.5
MIN_WORDS_TO_COMPARE = 4
TAKEAWAY_FIELDS = ("why_it_matters", "strategic_impact")
# An airline or manufacturer that publishes news is its subject; a data provider, association or regulator usually is not.
SELF_REPORTING_SOURCE_TYPES = ("airline", "oem")
WORD = re.compile(r"[^\W_]{3,}")
DIGIT = re.compile(r"\d")
FIGURE = re.compile(r"\d+(?:[.,]\d+)*")
NAME_AFTER_FIRST_WORD = re.compile(r"(?<=[\w,;:’'] )[A-Z][\w’'-]+")
STOCK_VERB = re.compile(r"\b(?:underscor|highlight|reinforc|reflect|signal|demonstrat|emphasi[sz]|illustrat|showcas)\w*", re.IGNORECASE)
SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def _is_concrete(sentence):
    if DIGIT.search(sentence):
        return True
    return bool(NAME_AFTER_FIRST_WORD.search(sentence)) and not STOCK_VERB.search(sentence)


def _concrete_sentences(text):
    return " ".join(sentence for sentence in SENTENCE_SPLIT.split(str(text or "").strip()) if sentence and _is_concrete(sentence))


def _words(text):
    return set(WORD.findall(str(text).lower()))


def _facts(text):
    return set(FIGURE.findall(text)) | {name.lower() for name in NAME_AFTER_FIRST_WORD.findall(text)}


def _repeats(text, earlier):
    words = _words(text)
    if len(words) < MIN_WORDS_TO_COMPARE:
        return False
    share = len(words & _words(earlier)) / len(words)
    brings_news = bool({fact for fact in _facts(text) if fact not in earlier.lower()})
    return share >= REPEATS_SHARE or (share >= REPEATS_SHARE_WITHOUT_NEWS and not brings_news)


def _is_only_the_publisher(name, source):
    if str(source.get("source_type") or "").startswith(SELF_REPORTING_SOURCE_TYPES):
        return False
    publisher = str(source.get("source_name") or "").lower()
    return bool(publisher) and re.search(rf"\b{re.escape(name.lower())}\b", publisher) is not None


def tidy(fields, story, source_length):
    """A copy of the generated fields without the pieces that tell the reader nothing."""
    source = story.get("original_source") or {}
    lead = str(fields.get("lead") or "")
    bullets = [bullet for bullet in fields.get("detailed_analysis") or [] if not _repeats(bullet, lead)]
    why, impact = (_concrete_sentences(fields.get(key)) for key in TAKEAWAY_FIELDS)
    why = "" if _repeats(why, lead) else why
    impact = "" if _repeats(impact, lead) or _repeats(impact, why) else impact
    return {
        **fields,
        "why_it_matters": why,
        "strategic_impact": impact,
        "detailed_analysis": bullets[:MAX_BULLETS[source_length]],
        "market_exposure": [item for item in fields.get("market_exposure") or [] if not _is_only_the_publisher(item["carrier"], source)],
    }
