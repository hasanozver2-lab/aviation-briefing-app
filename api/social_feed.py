"""Official airline social posts as ONE logical catalog source ("Official social (airline accounts)").

Posts are collected on the owner's own computer (scripts/collect_social.py, with the owner's own session) and published as
briefings/social_items.json on the data branch. The daily pipeline only READS that file: no session value ever reaches GitHub.
An item is a post's first line (title), a short summary, its time and the post's own link; the stories are headline_only.
"""

import re
from datetime import datetime, timedelta, timezone

try:
    from . import briefing_store, feed_discovery as fd, feed_sources, source_catalog, source_registry
except ImportError:
    import briefing_store
    import feed_discovery as fd
    import feed_sources
    import source_catalog
    import source_registry

SOURCE_NAME = "Official social (airline accounts)"
ITEMS_PATH = f"{briefing_store.BRIEFING_PREFIX}/social_items.json"
STATUS_NO_DATA = "not_configured"
NO_DATA_NOTE = "Yerel sosyal toplayıcı henüz veri yayınlamadı (scripts/collect_social.py --publish)"
STALE_AFTER_HOURS = 36
TITLE_CHARS = 140
URL_PATTERN = re.compile(r"https?://\S+")
RETWEET_PREFIX_PATTERN = re.compile(r"^(?:RT\s+@\w+:\s*)+", re.IGNORECASE)


def _clean_social_text(text):
    cleaned = RETWEET_PREFIX_PATTERN.sub("", (text or "").strip())
    return URL_PATTERN.sub("", cleaned).strip()


def post_title(text):
    """First line of the post without links or RT prefixes, shortened at a word boundary."""
    raw_first_line = RETWEET_PREFIX_PATTERN.sub("", (text or "").strip()).split("\n")[0]
    first_line = URL_PATTERN.sub("", raw_first_line).strip()
    if len(first_line) <= TITLE_CHARS:
        return first_line
    return first_line[:TITLE_CHARS].rsplit(" ", 1)[0].rstrip(",;:- ") + "…"


def post_summary(text):
    return " ".join(_clean_social_text(text).split())[:feed_sources.FEED_ONLY_SUMMARY_CHARS]


def parse_time(value):
    parsed = fd.parse_datetime(value)
    if parsed:
        return parsed
    try:
        return datetime.strptime(str(value), "%a %b %d %H:%M:%S %z %Y")      # X's own format
    except ValueError:
        return None


WIRE_HANDLES = {"reutersbiz", "business", "ft", "wsj", "cnbc", "markets", "reuters"}
TIER_2_MEDIA_HANDLES = {
    "theaircurrent", "airlineweekly", "flightglobal", "aviationweek",
    "chaviation", "capa_aviation", "cirium", "oag_aviation", "leehamnews",
}
TIER_4_MEDIA_HANDLES = {"simple_flying", "aerotime", "airlinegeeks"}
ANALYST_HANDLES = {"jonostrower", "nedrussell", "byerussell", "dominicgates", "briansumers", "alexinair"}
OFFICIAL_INSTITUTION_ROLES = {
    "OEM Manufacturer",
    "Air Transport Association",
    "European Air Traffic",
    "Civil Aviation Regulator",
    "European Aviation Safety Agency",
}
ANALYST_ROLES = {
    "Aviation Analyst & Broadcaster",
    "Editor-in-Chief, The Air Current",
    "Pulitzer Aerospace Reporter",
    "The Airline Observer",
    "Aviation Reporter, Skift & Airline Weekly",
    "Aerospace Analyst",
}
BREAKING_KEYWORDS = re.compile(
    r"\b(breaking|alert|urgent|flaş|flas|son dakika|just in|emergency|ground stop|directive)\b",
    re.IGNORECASE,
)


def _classify_social_account(handle, airline, author, role):
    """Return (is_official_channel, tier, is_wire, is_analyst) without letting media accounts masquerade as airlines."""
    is_wire = handle in WIRE_HANDLES
    is_analyst = (
        role in ANALYST_ROLES
        or handle in ANALYST_HANDLES
        or any(a in (author or "").lower() for a in ("jon ostrower", "ned russell", "edward russell", "dominic gates", "brian sumers", "alex macheras"))
    )
    if handle in TIER_4_MEDIA_HANDLES:
        return False, 4, False, False
    if is_wire or is_analyst or handle in TIER_2_MEDIA_HANDLES:
        return False, 2, is_wire, is_analyst
    # Non-airline media/commentary rows carry a role outside official OEM/regulator institutions
    if role and role not in OFFICIAL_INSTITUTION_ROLES:
        return False, 3, False, False
    if airline:
        return True, 1, False, False
    return False, 2, False, False


def article_from_post(post, record):
    published = parse_time(post.get("published_at"))
    title, link = post_title(post.get("text", "")), post.get("link", "")
    if not (published and title and link.startswith("https://")):
        return None
    handle = (post.get("handle") or "").lower()
    text = post.get("text", "")
    if handle in WIRE_HANDLES:
        filter_cfg = feed_sources.load_aviation_filter()
        if not feed_sources.keyword_hit(text, filter_cfg["keywords"]):
            return None
    article = feed_sources.article_from_item(fd.Item(title, link, published, post_summary(text)), record)
    airline = post.get("airline", "")
    author = post.get("author", "")
    role = post.get("role", "")
    platform = post.get("platform", "X")

    is_official_channel, tier, is_wire, is_analyst = _classify_social_account(handle, airline, author, role)
    display_owner = airline if is_official_channel else (airline or author)
    source_label = f"{display_owner} on {platform}" if display_owner else SOURCE_NAME
    has_breaking = bool(BREAKING_KEYWORDS.search(text))
    is_flash = is_wire or is_analyst or handle in {"theaircurrent", "airlineweekly"} or has_breaking

    article.update(
        source=source_label,
        airline=airline if is_official_channel else "",
        airline_code=post.get("airline_code", "") if is_official_channel else "",
        via_social=True,
        is_flash_alert=is_flash,
        official=is_official_channel,
        source_type="official_social" if is_official_channel else "social",
        tier=tier,
        reliability_weight=source_registry.reliability_weight_for_tier(tier),
    )
    return article


def catalog_record(rows=None):
    row = next((row for row in (rows or source_catalog.read_rows()) if row["name"] == SOURCE_NAME), None)
    return feed_sources.source_record(row) if row else None


def collect(now, cutoff, read_json=None, rows=None):
    """(articles, report) for the whole logical source; report never carries post text."""
    payload = (read_json or briefing_store.read_json)(ITEMS_PATH)
    if not payload or not payload.get("posts"):
        return [], {"status": STATUS_NO_DATA, "error": NO_DATA_NOTE, "articles": 0}
    record = catalog_record(rows)
    if record is None:
        return [], {"status": "error", "error": f"{SOURCE_NAME} is missing from the catalog", "articles": 0}
    generated = parse_time(payload.get("generated_at"))
    note = ""
    if not generated or now - generated > timedelta(hours=STALE_AFTER_HOURS):
        note = "yerel toplama 36 saatten eski; toplayıcıyı yeniden çalıştırın"
    articles = [article for article in (article_from_post(post, record) for post in payload["posts"])
                if article and article["timestamp"] >= cutoff.timestamp()]
    articles.sort(key=lambda article: article["timestamp"], reverse=True)
    return articles, {"status": "active", "error": note, "articles": len(articles), "posts_read": len(payload["posts"])}
