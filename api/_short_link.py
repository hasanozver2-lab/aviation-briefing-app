"""Short campaign links (/s/<code>/<campaign>).

The code itself carries the channel, photo, day and story, so a link never has to be stored and never expires.
public/marketing/center.js writes the same code; change both together.
"""
from datetime import date, timedelta
import html
import json
import re
import urllib.parse

try:
    import _engine as engine
except ImportError:
    from . import _engine as engine

HOME = "https://aviation-briefing-app-drvd.vercel.app"
PATH = "/s/"
CHANNELS = {"l": "linkedin", "x": "x_twitter", "i": "instagram", "w": "whatsapp", "t": "telegram", "r": "reddit", "f": "facebook",
            "n": "newsletter", "g": "google", "p": "producthunt", "u": "university", "b": "partner", "o": "other", "d": "direct"}
MEDIA = {"s": "social", "q": "qr", "e": "email"}
PHOTOS = {"w": "wing", "g": "gate", "e": "engine", "r": "runway", "s": "sunset", "k": "sky"}
FIRST_DAY = date(2026, 1, 1)
# The last code whose day is still a valid date is far away; anything later is a mistyped link.
MAX_DAYS = 36500
CODE = re.compile(r"([a-z])([a-z])([a-z])([0-9a-z]{3})([0-9a-f]{6})?")
CAMPAIGN = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
APP_TITLE = "Aviation Briefing"
APP_TEXT = "Airline news, route changes and industry reports, each with its original source."
MAX_TEXT = 200


def requested(path, query):
    """Return (code, campaign) when the address is a short link. Vercel rewrites add them to the query."""
    if path.startswith(PATH):
        code, _, campaign = path[len(PATH):].partition("/")
        return code, campaign
    if query.get("link"):
        return query["link"][0], (query.get("campaign") or [""])[0]
    return None


def _decode(code):
    match = CODE.fullmatch(code)
    if not match:
        return None
    channel, medium, photo, day, story = match.groups()
    days = int(day, 36)
    is_known = channel in CHANNELS and medium in MEDIA and photo in PHOTOS and days <= MAX_DAYS
    if not is_known:
        return None
    return CHANNELS[channel], MEDIA[medium], PHOTOS[photo], (FIRST_DAY + timedelta(days=days)).isoformat(), story


def _find_story(day, prefix):
    """A story that cannot be read must not stop the link from opening the app."""
    try:
        stories = engine.get_ready_briefing(date=day, include_low=True).get("stories") or []
    except Exception:
        return None
    found = [story for story in stories if str(story.get("story_id")).startswith("story-" + prefix)]
    return found[0] if len(found) == 1 else None


def page(code, campaign=""):
    """A small page: messengers read its title and picture, people are sent on to the reader at once."""
    title, text, photo, target = APP_TITLE, APP_TEXT, "wing", "/"
    decoded = _decode(code)
    if decoded:
        channel, medium, photo, day, prefix = decoded
        tags = {"utm_source": channel, "utm_medium": medium,
                "utm_campaign": campaign if CAMPAIGN.fullmatch(campaign) else "aviation-" + day}
        if prefix:
            tags["archive"] = day
        target = "/?" + urllib.parse.urlencode(tags)
        story = _find_story(day, prefix) if prefix else None
        if story:
            target += "#" + story["story_id"]
            title = story.get("headline") or title
            is_written = story.get("narrative_status") == "done" and story.get("lead")
            text = story["lead"] if is_written else text
    if len(text) > MAX_TEXT:
        text = text[:MAX_TEXT].rsplit(" ", 1)[0] + "…"
    title, text, link = html.escape(title), html.escape(text), html.escape(target)
    image = f"{HOME}/aviation/{photo}.jpg"
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{text}">
<meta property="og:type" content="article">
<meta property="og:site_name" content="{APP_TITLE}">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{text}">
<meta property="og:image" content="{image}">
<meta name="twitter:card" content="summary_large_image">
<script>location.replace({json.dumps(target)})</script>
<noscript><meta http-equiv="refresh" content="0;url={link}"></noscript>
</head><body style="font:16px/1.5 system-ui;padding:24px"><a href="{link}">{title}</a></body></html>"""


def respond(handler, link):
    body = page(*link).encode("utf-8")
    handler.send_response(200)
    handler.send_header("Content-Type", "text/html; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "public, max-age=0, s-maxage=300")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.end_headers()
    handler.wfile.write(body)
