"""Collect publisher-written strategic reports under the CSV's current permissions.

Search/model helpers remain for compatibility but are disabled as production evidence.
Reports without reliable publication metadata keep an explicitly unknown date.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
import logging
import json
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

try:
    from . import language, source_catalog, source_registry
    from .urls import canonicalize_url, unshorten_google_news_url
except ImportError:
    import language
    import source_catalog
    import source_registry
    from urls import canonicalize_url, unshorten_google_news_url

SOURCE_NAME = "Verified Strategic Publications"
LOGGER = logging.getLogger(__name__)
COLLECTION_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "report_collection.json"


def collection_config():
    return json.loads(COLLECTION_CONFIG_PATH.read_text(encoding="utf-8"))
GEMINI_SEARCH_MODEL = "gemini-3.5-flash"
GEMINI_FALLBACK_MODELS = (
    "gemini-3-flash-preview",
    "gemini-3.7-flash",
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
    "gemini-2.5-pro",
    "gemini-2.5-flash",
)
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GOOGLE_NEWS_RSS_URL = "https://news.google.com/rss/search?q={query}&hl=en-US&gl=US&ceid=US:en"
REQUEST_TIMEOUT_SECONDS = 20
RSS_QUERY_TIMEOUT_SECONDS = 10
MAX_ITEMS_PER_QUERY = 8
MAX_BENCHMARK_ITEMS = 28

BENCHMARK_PUBLISHERS = {
    "ideaworkscompany.com": {
        "name": "IdeaWorksCompany",
        "source_type": "trade_media",
        "official": True,
        "tier": 2,
        "reliability_weight": 0.9,
        "region": "Global",
        "category_hint": "Other areas",
    },
    "oag.com": {
        "name": "OAG",
        "source_type": "trade_media",
        "official": True,
        "tier": 2,
        "reliability_weight": 0.9,
        "region": "Global",
        "category_hint": "Route news",
    },
    "cirium.com": {
        "name": "Cirium",
        "source_type": "trade_media",
        "official": True,
        "tier": 2,
        "reliability_weight": 0.9,
        "region": "Global",
        "category_hint": "Other areas",
    },
    "ch-aviation.com": {
        "name": "ch-aviation",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.9,
        "region": "Global",
        "category_hint": "European and other global airlines",
    },
    "iata.org": {
        "name": "IATA",
        "source_type": "regulator",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "Global",
        "category_hint": "Other areas",
    },
    "aci.aero": {
        "name": "ACI World",
        "source_type": "regulator",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "Global",
        "category_hint": "Other areas",
    },
    "centreforaviation.com": {
        "name": "CAPA Centre for Aviation",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.9,
        "region": "Global",
        "category_hint": "European and other global airlines",
    },
    "eurocontrol.int": {
        "name": "Eurocontrol",
        "source_type": "regulator",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "Europe",
        "category_hint": "European and other global airlines",
    },
    "icao.int": {
        "name": "ICAO",
        "source_type": "regulator",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "Global",
        "category_hint": "Other areas",
    },
    "faa.gov": {
        "name": "FAA",
        "source_type": "regulator",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "North America",
        "category_hint": "Other areas",
    },
    "easa.europa.eu": {
        "name": "EASA",
        "source_type": "regulator",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "Europe",
        "category_hint": "European and other global airlines",
    },
    "oliverwyman.com": {
        "name": "Oliver Wyman",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.9,
        "region": "Global",
        "category_hint": "Other areas",
    },
    "atag.org": {
        "name": "ATAG",
        "source_type": "regulator",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "Global",
        "category_hint": "Other areas",
    },
    "reuters.com": {
        "name": "Reuters",
        "source_type": "mainstream",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.9,
        "region": "Global",
        "category_hint": "European and other global airlines",
    },
    "bloomberg.com": {
        "name": "Bloomberg",
        "source_type": "mainstream",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.9,
        "region": "Global",
        "category_hint": "European and other global airlines",
    },
    "ft.com": {
        "name": "Financial Times",
        "source_type": "mainstream",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.9,
        "region": "Global",
        "category_hint": "European and other global airlines",
    },
    "wsj.com": {
        "name": "The Wall Street Journal",
        "source_type": "mainstream",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.9,
        "region": "Global",
        "category_hint": "European and other global airlines",
    },
    "apnews.com": {
        "name": "Associated Press",
        "source_type": "mainstream",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Global",
        "category_hint": "European and other global airlines",
    },
    "cnbc.com": {
        "name": "CNBC",
        "source_type": "mainstream",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Global",
        "category_hint": "European and other global airlines",
    },
    "aviationweek.com": {
        "name": "Aviation Week",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.9,
        "region": "Global",
        "category_hint": "European and other global airlines",
    },
    "economist.com": {
        "name": "The Economist",
        "source_type": "mainstream",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Global",
        "category_hint": "European and other global airlines",
    },
    "nytimes.com": {
        "name": "The New York Times",
        "source_type": "mainstream",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.9,
        "region": "Global",
        "category_hint": "European and other global airlines",
    },
    "asia.nikkei.com": {
        "name": "Nikkei Asia",
        "source_type": "mainstream",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Asia-Pacific",
        "category_hint": "European and other global airlines",
    },
    # Blocked / 403 / Timeout Official Airline Newsrooms & Investor Relations
    "turkishairlines.com": {
        "name": "Turkish Airlines",
        "source_type": "airline_newsroom",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "Turkey",
        "category_hint": "Turkey / THY and Turkish aviation",
        "airline": "Turkish Airlines",
        "airline_code": "TK",
    },
    "iairgroup.com": {
        "name": "IAG Newsroom",
        "source_type": "airline_ir",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "Europe",
        "category_hint": "European and other global airlines",
        "airline": "International Airlines Group",
        "airline_code": "IB",
    },
    "airfranceklm.com": {
        "name": "Air France-KLM",
        "source_type": "airline_ir",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "Europe",
        "category_hint": "European and other global airlines",
        "airline": "Air France-KLM",
        "airline_code": "AF",
    },
    "qatarairways.com": {
        "name": "Qatar Airways",
        "source_type": "airline_newsroom",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "Middle East",
        "category_hint": "European and other global airlines",
        "airline": "Qatar Airways",
        "airline_code": "QR",
    },
    "etihad.com": {
        "name": "Etihad Airways",
        "source_type": "airline_newsroom",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "Middle East",
        "category_hint": "European and other global airlines",
        "airline": "Etihad Airways",
        "airline_code": "EY",
    },
    "united.com": {
        "name": "United Airlines",
        "source_type": "airline_newsroom",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "North America",
        "category_hint": "European and other global airlines",
        "airline": "United Airlines",
        "airline_code": "UA",
    },
    "swamedia.com": {
        "name": "Southwest Airlines",
        "source_type": "airline_newsroom",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "North America",
        "category_hint": "European and other global airlines",
        "airline": "Southwest Airlines",
        "airline_code": "WN",
    },
    "aircanada.com": {
        "name": "Air Canada",
        "source_type": "airline_newsroom",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "North America",
        "category_hint": "European and other global airlines",
        "airline": "Air Canada",
        "airline_code": "AC",
    },
    "qantasnewsroom.com.au": {
        "name": "Qantas",
        "source_type": "airline_newsroom",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "Asia-Pacific",
        "category_hint": "European and other global airlines",
        "airline": "Qantas",
        "airline_code": "QF",
    },
    "singaporeair.com": {
        "name": "Singapore Airlines",
        "source_type": "airline_newsroom",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "Asia-Pacific",
        "category_hint": "European and other global airlines",
        "airline": "Singapore Airlines",
        "airline_code": "SQ",
    },
    "ana.co.jp": {
        "name": "ANA Group",
        "source_type": "airline_newsroom",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "Asia-Pacific",
        "category_hint": "European and other global airlines",
        "airline": "ANA",
        "airline_code": "NH",
    },
    "jal.co.jp": {
        "name": "Japan Airlines",
        "source_type": "airline_newsroom",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "Asia-Pacific",
        "category_hint": "European and other global airlines",
        "airline": "Japan Airlines",
        "airline_code": "JL",
    },
    "goindigo.in": {
        "name": "IndiGo",
        "source_type": "airline_newsroom",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "Asia-Pacific",
        "category_hint": "European and other global airlines",
        "airline": "IndiGo",
        "airline_code": "6E",
    },
    "airindia.com": {
        "name": "Air India",
        "source_type": "airline_newsroom",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "Asia-Pacific",
        "category_hint": "European and other global airlines",
        "airline": "Air India",
        "airline_code": "AI",
    },
    "jetblue.com": {
        "name": "JetBlue",
        "source_type": "airline_ir",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "North America",
        "category_hint": "European and other global airlines",
        "airline": "JetBlue",
        "airline_code": "B6",
    },
    "latamairlines.com": {
        "name": "LATAM Airlines",
        "source_type": "airline_ir",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "Latin America",
        "category_hint": "European and other global airlines",
        "airline": "LATAM Airlines",
        "airline_code": "LA",
    },
    "copaair.com": {
        "name": "Copa Airlines",
        "source_type": "airline_ir",
        "official": True,
        "tier": 1,
        "reliability_weight": 1.0,
        "region": "Latin America",
        "category_hint": "European and other global airlines",
        "airline": "Copa Airlines",
        "airline_code": "CM",
    },
    # Blocked / Key OEMs & Engine Manufacturers
    "airbus.com": {
        "name": "Airbus",
        "source_type": "airline_newsroom",
        "official": True,
        "tier": 1,
        "reliability_weight": 0.95,
        "region": "Europe",
        "category_hint": "European and other global airlines",
    },
    "boeing.com": {
        "name": "Boeing",
        "source_type": "airline_newsroom",
        "official": True,
        "tier": 1,
        "reliability_weight": 0.95,
        "region": "North America",
        "category_hint": "European and other global airlines",
    },
    "embraer.com": {
        "name": "Embraer",
        "source_type": "airline_newsroom",
        "official": True,
        "tier": 1,
        "reliability_weight": 0.95,
        "region": "Latin America",
        "category_hint": "European and other global airlines",
    },
    "rtx.com": {
        "name": "RTX / Pratt & Whitney",
        "source_type": "airline_newsroom",
        "official": True,
        "tier": 1,
        "reliability_weight": 0.95,
        "region": "North America",
        "category_hint": "Other areas",
    },
    "safran-group.com": {
        "name": "Safran",
        "source_type": "airline_newsroom",
        "official": True,
        "tier": 1,
        "reliability_weight": 0.95,
        "region": "Europe",
        "category_hint": "Other areas",
    },
    "rolls-royce.com": {
        "name": "Rolls-Royce",
        "source_type": "airline_newsroom",
        "official": True,
        "tier": 1,
        "reliability_weight": 0.95,
        "region": "Europe",
        "category_hint": "Other areas",
    },
    # Blocked Press Release Wires & Travel Tech Media
    "prnewswire.com": {
        "name": "PR Newswire",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Global",
        "category_hint": "European and other global airlines",
    },
    "globenewswire.com": {
        "name": "GlobeNewswire",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Global",
        "category_hint": "European and other global airlines",
    },
    "businesswire.com": {
        "name": "Business Wire",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Global",
        "category_hint": "European and other global airlines",
    },
    "phocuswire.com": {
        "name": "PhocusWire",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Global",
        "category_hint": "Other areas",
    },
    # Aviation Trade Media & Aviation Intelligence Radars
    "theaircurrent.com": {
        "name": "The Air Current",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.95,
        "region": "North America",
        "category_hint": "European and other global airlines",
    },
    "airlineweekly.com": {
        "name": "Airline Weekly",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.9,
        "region": "North America",
        "category_hint": "European and other global airlines",
    },
    "flightglobal.com": {
        "name": "FlightGlobal",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.9,
        "region": "Global",
        "category_hint": "European and other global airlines",
    },
    "simpleflying.com": {
        "name": "Simple Flying",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Global",
        "category_hint": "European and other global airlines",
    },
    "aerotime.aero": {
        "name": "AeroTime",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Europe",
        "category_hint": "European and other global airlines",
    },
    "airwaysmag.com": {
        "name": "Airways Magazine",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Global",
        "category_hint": "European and other global airlines",
    },
    "aviationbusinessme.com": {
        "name": "Aviation Business Middle East",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Middle East",
        "category_hint": "European and other global airlines",
    },
    "runwaygirlnetwork.com": {
        "name": "Runway Girl Network",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Global",
        "category_hint": "Other areas",
    },
    "futuretravelexperience.com": {
        "name": "Future Travel Experience",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Global",
        "category_hint": "Other areas",
    },
    "aviation24.be": {
        "name": "Aviation24",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Europe",
        "category_hint": "European and other global airlines",
    },
    "asianaviation.com": {
        "name": "Asian Aviation",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Asia-Pacific",
        "category_hint": "European and other global airlines",
    },
    "aviationnews.eu": {
        "name": "Aviation News.eu",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Europe",
        "category_hint": "European and other global airlines",
    },
    "aero-news.net": {
        "name": "Aero-News Network",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Global",
        "category_hint": "European and other global airlines",
    },
    "ainonline.com": {
        "name": "AIN Online",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.9,
        "region": "Global",
        "category_hint": "European and other global airlines",
    },
    "leehamnews.com": {
        "name": "Leeham News",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.9,
        "region": "Global",
        "category_hint": "European and other global airlines",
    },
    "aircargonews.net": {
        "name": "Air Cargo News",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Global",
        "category_hint": "Other areas",
    },
    "skift.com": {
        "name": "Skift",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Global",
        "category_hint": "European and other global airlines",
    },
    "thepointsguy.com": {
        "name": "The Points Guy",
        "source_type": "trade_media",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.8,
        "region": "North America",
        "category_hint": "Route news",
    },
    "dailysabah.com": {
        "name": "Daily Sabah",
        "source_type": "mainstream",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Turkey",
        "category_hint": "Turkey / THY and Turkish aviation",
    },
    "aa.com.tr": {
        "name": "Anadolu Agency",
        "source_type": "mainstream",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.9,
        "region": "Turkey",
        "category_hint": "Turkey / THY and Turkish aviation",
    },
    "hurriyetdailynews.com": {
        "name": "Hürriyet Daily News",
        "source_type": "mainstream",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Turkey",
        "category_hint": "Turkey / THY and Turkish aviation",
    },
    "trtworld.com": {
        "name": "TRT World",
        "source_type": "mainstream",
        "official": False,
        "tier": 2,
        "reliability_weight": 0.85,
        "region": "Turkey",
        "category_hint": "Turkey / THY and Turkish aviation",
    },
}

PUBLISHER_BY_NAME = {
    meta["name"].lower(): meta for meta in BENCHMARK_PUBLISHERS.values()
}
PUBLISHER_BY_NAME.update({
    "capa": BENCHMARK_PUBLISHERS["centreforaviation.com"],
    "ideaworks": BENCHMARK_PUBLISHERS["ideaworkscompany.com"],
    "aci": BENCHMARK_PUBLISHERS["aci.aero"],
    "oag aviation": BENCHMARK_PUBLISHERS["oag.com"],
    "bloomberg.com": BENCHMARK_PUBLISHERS["bloomberg.com"],
    "wsj": BENCHMARK_PUBLISHERS["wsj.com"],
    "wall street journal": BENCHMARK_PUBLISHERS["wsj.com"],
    "ft": BENCHMARK_PUBLISHERS["ft.com"],
    "ap": BENCHMARK_PUBLISHERS["apnews.com"],
    "ap news": BENCHMARK_PUBLISHERS["apnews.com"],
    "nikkei": BENCHMARK_PUBLISHERS["asia.nikkei.com"],
    "pratt & whitney": BENCHMARK_PUBLISHERS["rtx.com"],
    "rtx": BENCHMARK_PUBLISHERS["rtx.com"],
    "latam.com": BENCHMARK_PUBLISHERS["latamairlines.com"],
    "runway girl": BENCHMARK_PUBLISHERS["runwaygirlnetwork.com"],
    "aviation24.be": BENCHMARK_PUBLISHERS["aviation24.be"],
    "anadolu ajansı": BENCHMARK_PUBLISHERS["aa.com.tr"],
    "nyt": BENCHMARK_PUBLISHERS["nytimes.com"],
    "new york times": BENCHMARK_PUBLISHERS["nytimes.com"],
    "the new york times": BENCHMARK_PUBLISHERS["nytimes.com"],
    "the air current": BENCHMARK_PUBLISHERS["theaircurrent.com"],
    "theaircurrent": BENCHMARK_PUBLISHERS["theaircurrent.com"],
    "jon ostrower": BENCHMARK_PUBLISHERS["theaircurrent.com"],
    "airline weekly": BENCHMARK_PUBLISHERS["airlineweekly.com"],
    "airlineweekly": BENCHMARK_PUBLISHERS["airlineweekly.com"],
    "ned russell": BENCHMARK_PUBLISHERS["airlineweekly.com"],
})

DISALLOWED_HOSTS = {"youtube.com", "youtu.be", "facebook.com", "instagram.com", "tiktok.com"}

CIVIL_AVIATION_TITLE_PATTERN = re.compile(
    r"\b(?:"
    r"airline|airlines|airways|airliner|airliners|aviation|"
    r"the\s+air\s+current|jon\s+ostrower|ned\s+russell|airline\s+weekly|dominic\s+gates|"
    r"flight|flights|flying|flier|flyer|frequent-flier|frequent\s+flyer|"
    r"airport|airports|airspace|air\s+traffic|atc|faa|easa|iata|icao|eurocontrol|"
    r"oag|cirium|ideaworks|ideaworkscompany|capa|ch-aviation|"
    r"airbus|boeing|embraer|atr|(?:737|747|767|777|787)s?|"
    r"(?:a220|a319|a320|a321|a321xlr|a330|a350|a380)s?|max\s+10|max\s+8|max\s+9|"
    r"narrowbody|widebody|wet\s+lease|wet-lease|acmi|ancillary|unbundl\w*|megahubs?|"
    r"commercial\s+market\s+outlook|global\s+market\s+forecast|seven-year\s+forecast|seven‑year\s+forecast|"
    r"cask|rask|aog|gtf|leap-1[ab]?|cfm|pratt\s+&\s+whitney|rolls-royce|"
    r"lufthansa|delta\s+air|united\s+airlines|american\s+airlines|southwest|ryanair|"
    r"easyjet|wizz\s+air|turkish\s+airlines|turkish\s+technic|thy|pegasus|sunexpress|ajet|emirates|qatar\s+airways|"
    r"etihad|klm|air\s+france|iag|british\s+airways|iberia|tap\s+air|tap\s+portugal|qantas|"
    r"singapore\s+airlines|cathay|air\s+canada|indigo|air\s+india|latam|copa\s+airlines|"
    r"jetblue|alaska\s+air|spirit\s+airlines|frontier\s+airlines|vietnam\s+airlines|vietjet|"
    r"korean\s+air|all\s+nippon|japan\s+airlines|avelo|somon\s+air"
    r")\b",
    flags=re.IGNORECASE,
)

OFF_TOPIC_TITLE_TERMS = (
    "spacex", "starlink", "tesla", "roadster", "golf", "asian tour", "nba", "nfl",
    "premier league", "crypto", "bitcoin", "streaming subscription",
    "things to watch in the stock market", "webinar |", "aviation daily,",
    "you could win", "how to earn mileageplus", "what's new with mileageplus", "what’s new with mileageplus",
    "wi-fi & entertainment", "airplane art", "careers -", "iphone",
)


def is_civil_aviation_item(title, description="", publisher=None):
    lower_title = str(title or "").lower()
    if any(term in lower_title for term in OFF_TOPIC_TITLE_TERMS):
        return False
    publisher = publisher or {}
    if publisher.get("source_type") in {"regulator", "trade_media", "airline_newsroom", "airline_ir"}:
        combined = f"{title or ''} {description or ''}"
        return bool(CIVIL_AVIATION_TITLE_PATTERN.search(combined))
    return bool(CIVIL_AVIATION_TITLE_PATTERN.search(str(title or "")))


GOOGLE_NEWS_QUERIES = (
    ("reuters", "site:reuters.com (airline OR airlines OR aviation OR airbus OR boeing OR airport) when:2d"),
    ("bloomberg", "site:bloomberg.com (airline OR airlines OR aviation OR airbus OR boeing OR airport) when:2d"),
    ("ft_wsj", "(site:ft.com OR site:wsj.com) (airline OR airlines OR aviation OR airbus OR boeing) when:2d"),
    ("nyt", "(site:nytimes.com) (airline OR airlines OR aviation OR airbus OR boeing OR airport OR flight) when:3d"),
    ("cnbc_ap", "(site:cnbc.com OR site:apnews.com) (airline OR airlines OR aviation OR airbus OR boeing) when:2d"),
    ("trade_intel", "(site:aviationweek.com OR site:ch-aviation.com OR site:centreforaviation.com) (airline OR fleet OR capacity OR route OR engine) when:3d"),
    ("benchmarks", "(site:oag.com OR site:cirium.com OR site:ideaworkscompany.com OR OAG OR Cirium OR IdeaWorksCompany) (airline OR aviation OR ancillary OR megahubs OR fleet OR capacity) when:7d"),
    (
        "outlooks_forecasts",
        "(\"Commercial Market Outlook\" OR \"Global Market Forecast\" OR \"Eurocontrol Forecast\" "
        "OR \"Seven-Year Forecast\" OR site:eurocontrol.int/publication OR \"Megahubs\" OR \"Yearbook of Ancillary Revenue\" "
        "OR \"World Air Transport Statistics\" OR \"Air Passenger Market Analysis\" OR \"Air Cargo Market Analysis\" "
        "OR \"Global Outlook for Air Transport\" OR \"World Airport Traffic\") when:30d",
    ),
    (
        "iata_aci_reports",
        "(site:iata.org OR site:aci.aero) (passenger OR cargo OR forecast OR outlook OR traffic OR demand OR capacity) when:14d",
    ),
    (
        "authorities_and_mro",
        "(site:icao.int OR site:faa.gov OR site:easa.europa.eu OR site:oliverwyman.com OR site:atag.org) "
        "(forecast OR outlook OR \"passenger traffic\" OR \"fleet\" OR \"MRO\" OR safety OR cargo) when:14d",
    ),
    (
        "blocked_airlines",
        "(site:turkishairlines.com OR site:iairgroup.com OR site:airfranceklm.com OR site:qatarairways.com OR site:etihad.com "
        "OR site:united.com OR site:swamedia.com OR site:aircanada.com OR site:qantasnewsroom.com.au OR site:singaporeair.com "
        "OR site:jal.co.jp OR site:goindigo.in OR site:airindia.com OR site:jetblue.com OR site:latamairlines.com OR site:copaair.com) "
        "(flight OR route OR fleet OR aircraft OR results OR passenger OR cargo) when:3d",
    ),
    (
        "oems_and_wires",
        "(site:airbus.com OR site:boeing.com OR site:embraer.com OR site:rtx.com OR site:safran-group.com OR site:rolls-royce.com "
        "OR site:prnewswire.com OR site:globenewswire.com OR site:businesswire.com) "
        "(airline OR airlines OR airbus OR boeing OR aircraft OR fleet OR engine OR route) when:3d",
    ),
    (
        "analyst_radar",
        "(\"The Air Current\" OR \"Jon Ostrower\" OR \"Ned Russell\" OR \"Airline Weekly\" OR \"Dominic Gates\" OR site:theaircurrent.com) "
        "(airline OR aircraft OR fleet OR route OR boeing OR airbus OR FAA) when:3d",
    ),
)

DEEP_MORNING_QUERIES = (
    (
        "deep_airline_results",
        "(airline OR airlines OR airways) (earnings OR revenue OR profit OR yield OR RASK OR CASK OR guidance OR capacity) when:2d",
    ),
    (
        "deep_fleet_aog",
        "(airbus OR boeing OR embraer OR \"Pratt & Whitney\" OR CFM OR Rolls-Royce) (delivery OR order OR MOU OR AOG OR GTF OR LEAP OR fleet OR \"wet lease\") when:3d",
    ),
    (
        "deep_network_hubs",
        "(airline OR airport OR slot OR bilateral OR codeshare OR \"fifth freedom\") (route OR hub OR frequency OR launch OR suspend) when:2d",
    ),
    (
        "deep_turkey_region",
        "(\"Turkish Airlines\" OR \"Turkish Technic\" OR THY OR Pegasus OR SunExpress OR AJet OR \"Istanbul Airport\" OR IGA) (flight OR route OR fleet OR engine OR MRO OR passenger OR cargo) when:4d",
    ),
    (
        "deep_trade_media",
        "(site:flightglobal.com OR site:simpleflying.com OR site:aerotime.aero OR site:airwaysmag.com OR site:runwaygirlnetwork.com OR site:ainonline.com OR site:leehamnews.com OR site:aircargonews.net) (airline OR fleet OR route OR Airbus OR Boeing) when:2d",
    ),
)


def _clean_html_text(raw):
    if not raw:
        return ""
    text = re.sub(r"<.*?>", " ", str(raw))
    return " ".join(unescape(text).split()).strip()


def build_search_prompt(now, cutoff, seed_articles=None, deep_scan=False):
    today_str = now.strftime("%Y-%m-%d")
    cutoff_str = cutoff.strftime("%Y-%m-%d")
    seed_block = ""
    max_seeds = 20 if deep_scan else 16
    if seed_articles:
        lines = [
            f"{idx}. [{item.get('source', '')}] {item.get('title', '')}"
            for idx, item in enumerate(seed_articles[:max_seeds])
        ]
        seed_block = (
            "\nTASK 1 — CROSS-SOURCE CONTEXT ENRICHMENT FOR DISCOVERED HEADLINES:\n"
            "Search Google for each headline below across open press releases, wire reports, and aviation trade media. "
            "For each headline, return in `enrichments` a 2-4 sentence factual summary containing the exact numbers, "
            "aircraft/engine counts, dollar/euro amounts, percentages, routes, frequencies, dates, and named carriers reported.\n"
            + "\n".join(lines)
            + "\n"
        )
    return f"""You are an aviation intelligence research engine with Google Search access.
Today is {today_str}. Search Google for newly published aviation reports, indices, data bulletins, flagship market outlooks/forecasts, official airline/OEM announcements, and breaking airline industry news published between {cutoff_str} and {today_str}.
{seed_block}
TASK 2 — DISCOVER NEW REPORTS, FLAGSHIP OUTLOOKS & BREAKING ITEMS FROM PRIORITY SOURCE GROUPS:
GROUP A — Mandatory Aviation Intelligence, Benchmark & Flagship Forecast Sources:
1. IdeaWorksCompany (ideaworkscompany.com): Ancillary revenue yearbooks, a la carte pricing reports, frequent flyer program (FFP) / loyalty revenues, unbundling trends.
2. OAG (oag.com): Capacity trends, Megahubs indices, connecting banks, on-time performance (OTP).
3. Cirium (cirium.com) & ch-aviation (ch-aviation.com): Fleet deliveries, Fleet Forecast, aircraft utilization rates, GTF/LEAP engine inspections, AOG statistics, wet-lease / ACMI capacity.
4. IATA (iata.org) & ACI World (aci.aero): Global passenger demand (RPK), air cargo demand (CTK), jet fuel crack spread, airport passenger volumes, Global Outlook for Air Transport.
5. CAPA Centre for Aviation (centreforaviation.com) & Eurocontrol (eurocontrol.int): EUROCONTROL Seven-Year Forecast (e.g. 2026-2032), European Aviation Overview, strategic airline analyses, bilateral air service agreements, European slot/ATC delays, hub-bypass dynamics at slot-constrained hubs (LHR, CDG, AMS, FRA), and fleet unit cost (CASK/RASK) developments for A321XLR, A350, B787, E2, B737 MAX.
6. OEM Flagship Market Outlooks: Boeing Commercial Market Outlook (CMO, boeing.com/commercial/market/commercial-market-outlook) and Airbus Global Market Forecast (GMF, airbus.com).

GROUP B — Global Wire, Financial, Official Airline/OEM & Press Wire Sources (Civil Aviation / Airlines Only):
7. Reuters (reuters.com), Bloomberg (bloomberg.com), Financial Times (ft.com), The Wall Street Journal (wsj.com), Associated Press (apnews.com), CNBC (cnbc.com), Aviation Week (aviationweek.com), Nikkei Asia (asia.nikkei.com).
8. Official Airline & OEM Newsrooms / Press Wires: Turkish Airlines (turkishairlines.com), IAG (iairgroup.com), Air France-KLM (airfranceklm.com), Qatar Airways (qatarairways.com), Etihad (etihad.com), United (united.com), Qantas, IndiGo, Air India, LATAM, Airbus (airbus.com), Boeing (boeing.com), Embraer (embraer.com), RTX/Pratt & Whitney (rtx.com), Safran (safran-group.com), Rolls-Royce (rolls-royce.com), PR Newswire (prnewswire.com), GlobeNewswire (globenewswire.com), Business Wire (businesswire.com).
9. Aviation Intelligence & Analyst Radar (Flash Alerts): The Air Current (theaircurrent.com, Jon Ostrower), Airline Weekly (airlineweekly.com, Ned Russell), Dominic Gates.

Rules:
- Include ONLY real, verifiable civil aviation / airline items published between {cutoff_str} and {today_str}. Never invent URLs, titles, dates, or figures.
- Include concrete numerical figures (RPK, CTK, ASK, CASK, RASK, OTP %, AOG counts, ancillary revenue $, capacity %, MCT, slot counts, order counts, revenue/profit figures) in `description` whenever stated by the source.
- Return ONLY a valid JSON object with this exact schema (no markdown commentary outside the JSON):
{{
  "enrichments": [
    {{
      "index": 0,
      "description": "2-4 factual sentences with exact numbers, routes, aircraft/engine counts, deal value, and dates from open coverage.",
      "corroborating_sources": ["Publisher A", "Publisher B"]
    }}
  ],
  "items": [
    {{
      "title": "Exact headline or report title",
      "url": "https://direct-url-to-the-report-or-article",
      "source_name": "Reuters | Bloomberg | Financial Times | The Wall Street Journal | Aviation Week | Turkish Airlines | Airbus | Boeing | RTX / Pratt & Whitney | IdeaWorksCompany | OAG | Cirium | ch-aviation | IATA | ACI World | CAPA Centre for Aviation | Eurocontrol",
      "published_at": "YYYY-MM-DD",
      "description": "2-4 factual sentences summarizing the findings, concrete numbers, and commercial/network/fleet implications."
    }}
  ]
}}"""


def _extract_json_object(raw_text):
    if not raw_text:
        return {}
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip(), flags=re.IGNORECASE)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
        if not match:
            return {}
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            return {}


def resolve_publisher_meta(url, source_name=""):
    parsed = urllib.parse.urlparse(str(url or ""))
    host = (parsed.hostname or "").lower().removeprefix("www.")
    for domain, meta in BENCHMARK_PUBLISHERS.items():
        if host == domain or host.endswith("." + domain):
            return meta
    if host in ("", "news.google.com", "google.com") and source_name:
        clean_name = str(source_name).strip().lower()
        if clean_name in PUBLISHER_BY_NAME:
            return PUBLISHER_BY_NAME[clean_name]
    return None


def approved_publisher(url):
    """Source identity and permissions come from the CSV, never a model's source_name."""
    parsed = urllib.parse.urlparse(str(url or ""))
    if parsed.scheme != "https" or parsed.username or parsed.password or parsed.port not in (None, 443):
        return None
    host = (parsed.hostname or "").lower().removeprefix("www.")
    alias = collection_config().get("publisher_source_names", {}).get(host)
    rows = source_catalog.read_rows()
    matching = [row for row in rows if source_catalog.registrable_key(row["url"]) == source_catalog.registrable_key(url)
                or (alias and row["name"] == alias)]
    for row in matching:
        notes = source_catalog.notes_of(row)
        if row.get("active") != "1" or row.get("status") != "active" or row.get("mode") != "full":
            continue
        if notes.get("license_required") or row.get("license_status") != "public":
            continue
        identity = resolve_publisher_meta(url)
        if identity is None:
            continue
        tier = int(row["tier"])
        return {**identity, "name": row["name"], "tier": tier,
                "reliability_weight": source_registry.reliability_weight_for_tier(tier),
                "official": str(row.get("official", "")).lower() == "true",
                "region": row["region"], "license_status": row["license_status"]}
    return None


def _parse_date_in_window(date_str, now, cutoff):
    if not date_str:
        return None
    raw = str(date_str).strip()
    parsed = None
    try:
        parsed = parsedate_to_datetime(raw)
    except (TypeError, ValueError, IndexError):
        parsed = None
    if parsed is None:
        for fmt in ("%Y-%m-%d", "%d %B %Y", "%d %b %Y", "%B %d, %Y"):
            try:
                parsed = datetime.strptime(raw, fmt)
                break
            except ValueError:
                continue
    if parsed is None:
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    if parsed < cutoff or parsed > now:
        return None
    return parsed


def _grounding_urls(response):
    """Extract grounded web URLs from Gemini groundingMetadata when present."""
    urls = []
    candidates = response.get("candidates") if isinstance(response, dict) else []
    for candidate in candidates if isinstance(candidates, list) else []:
        metadata = candidate.get("groundingMetadata") if isinstance(candidate, dict) else {}
        chunks = metadata.get("groundingChunks") if isinstance(metadata, dict) else []
        for chunk in chunks if isinstance(chunks, list) else []:
            web = chunk.get("web") if isinstance(chunk, dict) else {}
            uri = web.get("uri") if isinstance(web, dict) else ""
            if isinstance(uri, str) and uri.startswith(("http://", "https://")):
                urls.append(uri)
    return urls


def _is_allowed_url(url):
    parsed = urllib.parse.urlparse(str(url or ""))
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False
    host = (parsed.hostname or "").lower().removeprefix("www.")
    return not any(host == blocked or host.endswith("." + blocked) for blocked in DISALLOWED_HOSTS)


def _build_article(title, url, description, publisher, published_at, now, classify_topics_fn=None, headline_only=False):
    try:
        from . import story_lifecycle as _story_lifecycle
    except ImportError:
        import story_lifecycle as _story_lifecycle
    topics = classify_topics_fn(f"{title} {description}") if classify_topics_fn else []
    article = {
        "title": title,
        "link": url,
        "description": description[:300] if headline_only else description[:1200],
        "source": publisher["name"],
        "language": language.detect_language(f"{title} {description}"),
        "category_hint": publisher["category_hint"],
        "source_type": publisher["source_type"],
        "official": publisher["official"],
        "airline": publisher.get("airline", ""),
        "airline_code": publisher.get("airline_code", ""),
        "license_required": False,
        "license_status": publisher.get("license_status", "public"),
        "source_id": None,
        "region": publisher["region"],
        "tier": publisher["tier"],
        "reliability_weight": publisher["reliability_weight"],
        "topics": topics,
        "pub_date": published_at.strftime("%d %b %H:%M") if published_at else "",
        "timestamp": published_at.timestamp() if published_at else 0,
        "publication_date_status": "verified" if published_at else "unknown",
        "source_verified": True,
        "via_benchmark_search": True,
    }
    if headline_only:
        article["basis"] = "headline_only"
    if _story_lifecycle.is_strategic_report(article):
        article["strategic_publication"] = True
        article["is_strategic_report"] = True
    if _story_lifecycle.is_flash_alert(article):
        article["is_flash_alert"] = True
    return article


def fetch_google_news_query(query, now, cutoff, classify_topics_fn=None, opener=urllib.request.urlopen, max_items=MAX_ITEMS_PER_QUERY):
    if not collection_config().get("allow_google_news", False):
        return []
    window_match = re.search(r"when:(\d+)d\b", str(query or ""))
    query_cutoff = min(cutoff, now - timedelta(days=int(window_match.group(1)))) if window_match else cutoff
    url = GOOGLE_NEWS_RSS_URL.format(query=urllib.parse.quote(query))
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; aviation-briefing-app)"})
    ctx = ssl.create_default_context()
    with opener(request, context=ctx, timeout=RSS_QUERY_TIMEOUT_SECONDS) as response:
        xml_bytes = response.read()
    root = ET.fromstring(xml_bytes)
    articles = []
    for item in root.findall("./channel/item")[:max_items]:
        raw_title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub_date_raw = (item.findtext("pubDate") or "").strip()
        description = _clean_html_text(item.findtext("description") or "")
        source_el = item.find("source")
        source_name = (source_el.text or "").strip() if source_el is not None else ""
        source_url = (source_el.attrib.get("url") or "").strip() if source_el is not None else ""

        if " - " in raw_title:
            title_part, trailing_source = (part.strip() for part in raw_title.rsplit(" - ", 1))
            if not source_name:
                source_name = trailing_source
            raw_title = title_part

        if len(raw_title) < 12 or not _is_allowed_url(link):
            continue
        published_at = _parse_date_in_window(pub_date_raw, now, query_cutoff)
        if published_at is None:
            continue
        publisher = resolve_publisher_meta(source_url or link, source_name)
        if publisher is None:
            continue
        if description.lower().startswith(raw_title.lower()):
            description = description[len(raw_title):].strip(" -–—·")
        if description.lower() == publisher["name"].lower() or len(description) <= len(source_name) + 3:
            description = ""
        if not is_civil_aviation_item(raw_title, description, publisher):
            continue
        articles.append(
            _build_article(
                raw_title,
                link,
                description,
                publisher,
                published_at,
                now,
                classify_topics_fn=classify_topics_fn,
                headline_only=publisher["source_type"] == "mainstream",
            )
        )
    return articles


def collect_google_news_rss(now, cutoff, classify_topics_fn=None, opener=urllib.request.urlopen, deep_scan=False):
    collected = []
    queries = GOOGLE_NEWS_QUERIES + DEEP_MORNING_QUERIES if deep_scan else GOOGLE_NEWS_QUERIES
    per_query_limit = 12 if deep_scan else MAX_ITEMS_PER_QUERY

    def _run_one(entry):
        _, query = entry
        try:
            return fetch_google_news_query(
                query,
                now,
                cutoff,
                classify_topics_fn=classify_topics_fn,
                opener=opener,
                max_items=per_query_limit,
            )
        except Exception:
            return []

    with ThreadPoolExecutor(max_workers=min(8, len(queries)), thread_name_prefix="benchmark-rss") as pool:
        for batch in pool.map(_run_one, queries):
            collected.extend(batch)

    # Parallel URL unshortening: resolve news.google.com links directly to publisher articles
    google_news_articles = [a for a in collected if "news.google.com" in str(a.get("link", ""))]
    if google_news_articles:
        def _unshorten_item(article):
            curr_link = article.get("link", "")
            resolved = unshorten_google_news_url(curr_link, timeout=5, opener=opener)
            if resolved and resolved != curr_link:
                article["link"] = resolved
                if article.get("source") in {"Google News", "Unknown", ""}:
                    meta = resolve_publisher_meta(resolved)
                    if meta:
                        article["source"] = meta["name"]
                        article["category_hint"] = meta["category_hint"]
                        article["source_type"] = meta["source_type"]
                        article["official"] = meta["official"]
                        article["region"] = meta["region"]
                        article["tier"] = meta["tier"]
                        article["reliability_weight"] = meta["reliability_weight"]

        with ThreadPoolExecutor(max_workers=min(12, len(google_news_articles)), thread_name_prefix="rss-unshorten") as pool:
            list(pool.map(_unshorten_item, google_news_articles))

    return collected


CORROBORATION_STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "into", "over", "after",
    "amid", "says", "said", "will", "plan", "plans", "set", "new", "its", "their",
    "are", "has", "have", "not", "yet", "soon", "next", "week", "sources", "say",
    "exclusive", "update", "updates", "report", "reports",
}

NUMBER_WORDS = {
    "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
    "seven": "7", "eight": "8", "nine": "9", "ten": "10", "eleven": "11", "twelve": "12",
}


def _normalize_number_words(text):
    """Append digit equivalents to number words so narrative.grounded_numbers recognizes both."""
    def _repl(match):
        word = match.group(0)
        digit = NUMBER_WORDS.get(word.lower())
        return f"{word} ({digit})" if digit else word

    return re.sub(r"\b(?:" + "|".join(NUMBER_WORDS) + r")\b", _repl, str(text or ""), flags=re.IGNORECASE)


def _corroboration_tokens(title):
    words = re.findall(r"[A-Za-z0-9€$£-]+", str(title or ""))
    tokens = []
    for word in words:
        clean = word.strip("-").lower()
        if len(clean) < 3 and not any(ch.isdigit() for ch in clean):
            continue
        if clean in CORROBORATION_STOPWORDS:
            continue
        tokens.append(word.strip("-"))
    return tokens[:7]


def corroborate_one_article(article, classify_topics_fn=None, opener=urllib.request.urlopen):
    if not collection_config().get("allow_google_news", False):
        return False
    title = str(article.get("title") or "").strip()
    tokens = _corroboration_tokens(title)
    if len(tokens) < 3:
        return False
    query = " ".join(tokens[:6]) + " when:3d"
    url = GOOGLE_NEWS_RSS_URL.format(query=urllib.parse.quote(query))
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; aviation-briefing-app)"})
    ctx = ssl.create_default_context()
    with opener(request, context=ctx, timeout=RSS_QUERY_TIMEOUT_SECONDS) as response:
        xml_bytes = response.read()
    root = ET.fromstring(xml_bytes)
    base_tokens = {tok.lower() for tok in tokens}
    snippets = []
    corroborating_sources = []
    seen_titles = {title.lower()}
    for item in root.findall("./channel/item")[:6]:
        raw_cand = (item.findtext("title") or "").strip()
        source_el = item.find("source")
        cand_source = (source_el.text or "").strip() if source_el is not None else ""
        if " - " in raw_cand:
            cand_title, trailing_src = (part.strip() for part in raw_cand.rsplit(" - ", 1))
            if not cand_source:
                cand_source = trailing_src
        else:
            cand_title = raw_cand
        if not cand_title or cand_title.lower() in seen_titles:
            continue
        cand_tokens = {tok.lower() for tok in _corroboration_tokens(cand_title)}
        if len(base_tokens & cand_tokens) < 2:
            continue
        seen_titles.add(cand_title.lower())
        normalized_title = _normalize_number_words(cand_title)
        snippets.append(f"[{cand_source}] {normalized_title}" if cand_source else normalized_title)
        if cand_source and cand_source not in corroborating_sources:
            corroborating_sources.append(cand_source)
        if len(snippets) >= 3:
            break

    if not snippets:
        return False
    max_len = 300 if article.get("basis") == "headline_only" else 1200
    prefix = _normalize_number_words(title)
    combined = f"{prefix} | " + " | ".join(snippets)
    article["description"] = combined[:max_len]
    if corroborating_sources:
        article["corroborating_sources"] = corroborating_sources[:4]
    if classify_topics_fn:
        article["topics"] = classify_topics_fn(f"{title} {article['description']}")
    return True


def corroborate_thin_articles(articles, classify_topics_fn=None, opener=urllib.request.urlopen, max_articles=24):
    thin = [article for article in articles if len(str(article.get("description") or "")) < 60][:max_articles]
    if not thin:
        return 0

    def _run(article):
        try:
            return corroborate_one_article(article, classify_topics_fn=classify_topics_fn, opener=opener)
        except Exception:
            return False

    with ThreadPoolExecutor(max_workers=min(8, len(thin)), thread_name_prefix="benchmark-corroborate") as pool:
        results = list(pool.map(_run, thin))
    return sum(1 for ok in results if ok)


STRATEGIC_PUBLICATION_PAGES = (
    (
        "https://www.boeing.com/commercial/market/commercial-market-outlook",
        "Boeing",
        "Boeing Commercial Market Outlook",
    ),
    (
        "https://www.eurocontrol.int/publication/eurocontrol-forecast-2026-2032",
        "Eurocontrol",
        "EUROCONTROL Forecast Update 2026-2032",
    ),
    (
        "https://www.airbus.com/en/products-services/commercial-aircraft/market/global-market-forecast",
        "Airbus",
        "Airbus Global Market Forecast",
    ),
    (
        "https://www.oag.com/megahubs-airports-2025",
        "OAG",
        "OAG Megahubs Global Airport Connectivity Index",
    ),
)

PUBLICATION_BOILERPLATE_TERMS = (
    "cookie",
    "privacy policy",
    "terms of use",
    "all rights reserved",
    "subscribe",
    "click on any item",
    "download button",
    "javascript enabled",
    "follow our director general",
    "what are you looking for?",
    "eurofighter typhoon",
    "uncrewed aerial systems",
)

QUANTITATIVE_BLOCK_PATTERN = re.compile(
    r"(?:\d+(?:\.\d+)?%|\b\d{1,3}(?:,\d{3})+\b|\b\d+(?:\.\d+)?\s*(?:million|billion|airplanes|aircraft|flights|jets|airports|airlines)\b)",
    flags=re.IGNORECASE,
)


class NoPublicationRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _fetch_html_page(url, opener=urllib.request.urlopen, timeout=RSS_QUERY_TIMEOUT_SECONDS, redirects_remaining=None):
    publisher = approved_publisher(url)
    if publisher is None:
        raise ValueError("publication source is not approved for page reading")
    if redirects_remaining is None:
        redirects_remaining = collection_config()["max_redirects"]
    try:
        from .feed_discovery import RobotsRules, ROBOTS_TOKEN, USER_AGENT, MAX_BODY_BYTES
    except ImportError:
        from feed_discovery import RobotsRules, ROBOTS_TOKEN, USER_AGENT, MAX_BODY_BYTES
    if opener is urllib.request.urlopen:
        opener = urllib.request.build_opener(NoPublicationRedirects()).open
    parsed = urllib.parse.urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    robots_request = urllib.request.Request(origin + "/robots.txt", headers={"User-Agent": USER_AGENT})
    try:
        with opener(robots_request, timeout=timeout) as reply:
            robots = RobotsRules(reply.read(MAX_BODY_BYTES).decode("utf-8", errors="replace").splitlines())
    except urllib.error.HTTPError as exc:
        if exc.code not in (404, 410):
            raise
        robots = RobotsRules()
    if not robots.can_fetch(ROBOTS_TOKEN, url):
        raise ValueError("publication path disallowed by robots.txt")
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT},
    )
    try:
        with opener(request, timeout=timeout) as response:
            final_publisher = approved_publisher(response.geturl())
            if final_publisher is None or final_publisher["name"] != publisher["name"]:
                raise ValueError("publication redirected to a different publisher")
            return response.read(MAX_BODY_BYTES).decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        if exc.code not in (301, 302, 303, 307, 308) or redirects_remaining <= 0:
            raise
        target = urllib.parse.urljoin(url, exc.headers.get("Location", ""))
        target_publisher = approved_publisher(target)
        if target_publisher is None or target_publisher["name"] != publisher["name"]:
            raise ValueError("publication redirect is not approved") from None
        return _fetch_html_page(target, opener=opener, timeout=timeout, redirects_remaining=redirects_remaining - 1)


class PublicationDateParser(HTMLParser):
    """Only explicit publisher metadata qualifies; forecast years are not release dates."""

    def __init__(self):
        super().__init__()
        self.values = []
        self.publication_depth = 0

    def handle_endtag(self, tag):
        if tag == "div" and self.publication_depth:
            self.publication_depth -= 1

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        key = attrs.get("property") or attrs.get("name") or attrs.get("itemprop")
        if tag == "meta" and key in ("article:published_time", "datePublished", "date", "DC.date.issued"):
            self.values.append(attrs.get("content", ""))
        # EUROCONTROL also has separate dates for attached files and related articles.
        if tag == "div" and (self.publication_depth or "field--publication-date" in (attrs.get("class") or "").split()):
            self.publication_depth += 1
        if tag == "time" and (attrs.get("itemprop") == "datePublished" or self.publication_depth):
            self.values.append(attrs.get("datetime", ""))


def publication_date(html_text, now, report_title=""):
    parser = PublicationDateParser()
    parser.feed(html_text)
    try:
        from .feed_discovery import JSONLD_PATTERN
    except ImportError:
        from feed_discovery import JSONLD_PATTERN

    def dates(node):
        if isinstance(node, list):
            for child in node:
                dates(child)
        elif isinstance(node, dict):
            if node.get("datePublished"):
                parser.values.append(node["datePublished"])
            for key in ("@graph", "mainEntity"):
                dates(node.get(key))

    for block in JSONLD_PATTERN.findall(html_text):
        try:
            dates(json.loads(unescape(block)))
        except (ValueError, TypeError):
            LOGGER.warning("Invalid publication JSON-LD metadata")
    for value in parser.values:
        published = _parse_date_in_window(value, now, datetime.min.replace(tzinfo=timezone.utc))
        if published:
            edition = re.search(r"\b(20\d{2})\s*[-–]\s*20\d{2}\b", report_title)
            if edition and published.year < int(edition.group(1)) - collection_config()["max_edition_lead_years"]:
                LOGGER.warning("Publication metadata predates the report edition; release date remains unknown")
                continue
            return published
    return None


def extract_publication_page(html_text, fallback_title="", brand_prefix=""):
    """Extract title and quantitative summary paragraphs from a flagship publication HTML page."""
    if not html_text:
        return "", ""
    og_title_m = re.search(
        r"<meta[^>]+property=[\"']og:title[\"'][^>]+content=[\"']([^\"']+)[\"']",
        html_text,
        flags=re.IGNORECASE,
    ) or re.search(
        r"<meta[^>]+content=[\"']([^\"']+)[\"'][^>]+property=[\"']og:title[\"']",
        html_text,
        flags=re.IGNORECASE,
    )
    og_desc_m = re.search(
        r"<meta[^>]+(?:property=[\"']og:description[\"']|name=[\"']description[\"'])[^>]+content=[\"']([^\"']+)[\"']",
        html_text,
        flags=re.IGNORECASE,
    ) or re.search(
        r"<meta[^>]+content=[\"']([^\"']+)[\"'][^>]+(?:property=[\"']og:description[\"']|name=[\"']description[\"'])",
        html_text,
        flags=re.IGNORECASE,
    )

    body = re.sub(
        r"<(?:nav|header|footer|script|style|noscript|form)\b[^>]*>.*?</(?:nav|header|footer|script|style|noscript|form)>",
        " ",
        html_text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    h1_m = re.search(r"<h1\b[^>]*>(.*?)</h1>", body, flags=re.IGNORECASE | re.DOTALL)
    doc_title_m = re.search(r"<title\b[^>]*>(.*?)</title>", html_text, flags=re.IGNORECASE | re.DOTALL)
    title = (
        _clean_html_text(og_title_m.group(1))
        if og_title_m
        else (_clean_html_text(h1_m.group(1)) if h1_m else fallback_title)
    )
    title = re.sub(r"\s*\|\s*(?:EUROCONTROL|Airbus|Boeing|OAG).*$", "", title, flags=re.IGNORECASE).strip()
    if doc_title_m:
        doc_title = re.sub(
            r"\s*\|\s*(?:EUROCONTROL|Airbus|Boeing|OAG).*$",
            "",
            _clean_html_text(doc_title_m.group(1)),
            flags=re.IGNORECASE,
        ).strip()
        if doc_title and title and title.lower() in doc_title.lower() and len(doc_title) > len(title):
            title = doc_title

    if not re.search(r"202[5-9]", title):
        for h_m in re.finditer(r"<(?:h2|h3|h4)\b[^>]*>(.*?)</(?:h2|h3|h4)>", body, flags=re.IGNORECASE | re.DOTALL):
            htxt = _clean_html_text(h_m.group(1))
            if (
                12 <= len(htxt) < 75
                and re.search(r"202[5-9]\s*[-–]\s*20[345][0-9]", htxt)
                and re.search(r"\b(?:outlook|forecast)\b", htxt, flags=re.IGNORECASE)
            ):
                title = htxt
                break

    if not title or title.lower() in {"discover the most connected airports in the world"}:
        title = fallback_title or title
    if brand_prefix and brand_prefix.lower() not in title.lower():
        title = f"{brand_prefix} {title}".strip()

    blocks = []
    if og_desc_m:
        desc_meta = _clean_html_text(og_desc_m.group(1))
        if len(desc_meta) >= 40 and not any(term in desc_meta.lower() for term in PUBLICATION_BOILERPLATE_TERMS):
            blocks.append(desc_meta)

    body = re.sub(r"<br\s*/?>", "</p><p>", body, flags=re.IGNORECASE)
    for m in re.finditer(r"<(?:p|li)\b[^>]*>(.*?)</(?:p|li)>", body, flags=re.IGNORECASE | re.DOTALL):
        txt = _clean_html_text(m.group(1))
        if len(txt) < 40 or len(txt) > 900:
            continue
        lower_txt = txt.lower()
        if any(term in lower_txt for term in PUBLICATION_BOILERPLATE_TERMS):
            continue
        if txt not in blocks:
            blocks.append(txt)

    if not blocks:
        return title, ""

    scored = sorted(
        enumerate(blocks),
        key=lambda pair: (
            1 if QUANTITATIVE_BLOCK_PATTERN.search(pair[1]) else 0,
            -pair[0],
        ),
        reverse=True,
    )
    quant_indices = sorted(idx for idx, blk in scored if QUANTITATIVE_BLOCK_PATTERN.search(blk))
    other_indices = sorted(idx for idx, blk in scored if not QUANTITATIVE_BLOCK_PATTERN.search(blk))
    ordered_indices = (quant_indices + other_indices)[:6]
    description = _normalize_number_words(" ".join(blocks[idx] for idx in ordered_indices))[:1200]
    return title, description


def extract_ideaworks_reports(html_text, max_reports=2):
    """Extract recent reports (title, url, description) from IdeaWorksCompany reports index HTML."""
    if not html_text:
        return []
    body = re.sub(
        r"<(?:nav|header|footer|script|style|noscript|form)\b[^>]*>.*?</(?:nav|header|footer|script|style|noscript|form)>",
        " ",
        html_text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    heading_matches = list(
        re.finditer(
            r"<h[234]\b[^>]*>\s*<a\b[^>]+href=[\"'](https?://(?:www\.)?ideaworkscompany\.com/[^\"']+)[\"'][^>]*>(.*?)</a>\s*</h[234]>",
            body,
            flags=re.IGNORECASE | re.DOTALL,
        )
    )
    reports = []
    for idx, match in enumerate(heading_matches[:max_reports]):
        link = match.group(1).strip()
        raw_title = _clean_html_text(match.group(2))
        if not raw_title or not link:
            continue
        if "ideaworks" not in raw_title.lower():
            raw_title = f"IdeaWorksCompany: {raw_title}"
        chunk_start = match.end()
        chunk_end = heading_matches[idx + 1].start() if idx + 1 < len(heading_matches) else len(body)
        chunk = re.sub(r"<br\s*/?>", "</p><p>", body[chunk_start:chunk_end], flags=re.IGNORECASE)
        paras = []
        for p_m in re.finditer(r"<(?:p|li)\b[^>]*>(.*?)</(?:p|li)>", chunk, flags=re.IGNORECASE | re.DOTALL):
            ptxt = _clean_html_text(p_m.group(1))
            if len(ptxt) < 40 or any(term in ptxt.lower() for term in PUBLICATION_BOILERPLATE_TERMS):
                continue
            if ptxt not in paras:
                paras.append(ptxt)
        if paras:
            quant_paras = [p for p in paras if QUANTITATIVE_BLOCK_PATTERN.search(p)]
            other_paras = [p for p in paras if not QUANTITATIVE_BLOCK_PATTERN.search(p)]
            ordered_paras = (quant_paras + other_paras)[:4]
            reports.append((raw_title, link, _normalize_number_words(" ".join(ordered_paras))[:1200]))
    return reports


IATA_ECONOMICS = "https://www.iata.org/en/publications/economics/"
IATA_SERIES = (
    "air-passenger-monthly-analysis-", "air-cargo-monthly-analysis-",
    "global-outlook-for-air-transport-", "quarterly-air-transport-chartbook-",
)


def discover_iata_publications(opener=urllib.request.urlopen):
    """Follow the editions featured by IATA. A reporting period is not a publication date."""
    try:
        html = _fetch_html_page(IATA_ECONOMICS, opener=opener)
    except Exception:
        LOGGER.warning("IATA economics index unavailable", exc_info=True)
        return []
    editions = {}
    for href in re.findall(r"""<a\b[^>]*?\shref=["']([^"']+)["']""", html, re.I):
        url = urllib.parse.urljoin(IATA_ECONOMICS, href)
        if not url.startswith(IATA_ECONOMICS + "reports/"):
            continue
        slug = url.removeprefix(IATA_ECONOMICS + "reports/").rstrip("/")
        for series in IATA_SERIES:
            if slug.startswith(series) and re.fullmatch(r"[a-z0-9-]+-20\d{2}", slug):
                editions.setdefault(series, url)
    return list(editions.values())


def iata_metadata(html):
    # The article body lives on a separate embedded site. Never treat site navigation
    # or surrounding marketing text as part of the publisher's report.
    fields = {}
    for tag in re.findall(r"<meta\s[^>]*>", html, re.I):
        attrs = dict(re.findall(r'([a-z]+)="([^"]*)"', tag))
        if attrs.get("property") in ("og:title", "og:description"):
            fields[attrs["property"]] = _clean_html_text(attrs.get("content", ""))
    return fields.get("og:title", ""), fields.get("og:description", "")


def discover_eurocontrol_publications(opener=urllib.request.urlopen):
    """Discover the latest Eurocontrol Seven-Year Forecast and Weekly European Aviation Overview URLs."""
    try:
        html = _fetch_html_page("https://www.eurocontrol.int/forecasting", opener=opener)
    except Exception:
        LOGGER.warning("EUROCONTROL publication discovery failed", exc_info=True)
        return []
    discovered = []
    # The same page also lists long-term scenarios. Keep the seven-year series separate.
    for pattern in (r"/publication/eurocontrol-forecast-(?:update-)?(20\d{2})-(20\d{2})",
                    r"/publication/eurocontrol-european-aviation-overview-(20\d{2})-week-(\d{1,2})"):
        releases = {}
        for match in re.finditer(pattern + r"""(?=["'?#])""", html, re.I):
            year, number = map(int, match.groups())
            if ("-week-" in pattern and 1 <= number <= 53) or number == year + 6:
                releases.setdefault((year, number), match.group())
        if releases:
            discovered.append("https://www.eurocontrol.int" + releases[max(releases)])
    return discovered


def collect_strategic_publications(now, cutoff, classify_topics_fn=None, opener=urllib.request.urlopen):
    """Fetch flagship industry outlooks, forecasts, and benchmark reports directly."""
    del cutoff
    pages_to_fetch = list(STRATEGIC_PUBLICATION_PAGES)
    for url in discover_iata_publications(opener=opener):
        pages_to_fetch.append((url, "IATA", ""))
    seen_urls = {url for url, _, _ in pages_to_fetch}

    for euro_url in discover_eurocontrol_publications(opener=opener):
        if euro_url not in seen_urls:
            seen_urls.add(euro_url)
            pages_to_fetch.append((euro_url, "Eurocontrol", "EUROCONTROL Aviation Outlook"))

    articles = []

    def _fetch_one(spec):
        url, source_hint, fallback_title = spec
        publisher = approved_publisher(url)
        if publisher is None:
            LOGGER.info("Skipped unapproved publication source: %s", source_hint)
            return None
        try:
            html_text = _fetch_html_page(url, opener=opener)
            if source_hint == "IATA":
                title, description = iata_metadata(html_text)
                if len(title) < 12 or len(description) < 20:
                    return None
            else:
                title, description = extract_publication_page(
                    html_text, fallback_title=fallback_title, brand_prefix=publisher["name"],
                )
                if len(title) < 12 or len(description) < 40:
                    return None
            item = _build_article(
                title,
                url,
                description,
                publisher,
                publication_date(html_text, now, title),
                now,
                classify_topics_fn=classify_topics_fn,
                headline_only=source_hint == "IATA",
            )
            item["strategic_publication"] = True
            return item
        except Exception:
            LOGGER.warning("Publication collection failed: %s", source_hint, exc_info=True)
            return None

    with ThreadPoolExecutor(max_workers=min(6, len(pages_to_fetch)), thread_name_prefix="strategic-pubs") as pool:
        for item in pool.map(_fetch_one, pages_to_fetch):
            if item is not None:
                articles.append(item)

    iw_pub = approved_publisher("https://ideaworkscompany.com/reports/")
    try:
        iw_html = _fetch_html_page("https://ideaworkscompany.com/reports/", opener=opener) if iw_pub else ""
        for title, link, desc in extract_ideaworks_reports(iw_html, max_reports=2):
            report_html = _fetch_html_page(link, opener=opener)
            iw_item = _build_article(
                title,
                link,
                extract_publication_page(report_html, fallback_title=title)[1],
                iw_pub,
                publication_date(report_html, now),
                now,
                classify_topics_fn=classify_topics_fn,
                headline_only=False,
            )
            iw_item["strategic_publication"] = True
            articles.append(iw_item)
    except Exception:
        LOGGER.warning("IdeaWorks publication collection failed", exc_info=True)

    return articles


def post_search_query(api_key, now, cutoff, seed_articles=None, timeout=REQUEST_TIMEOUT_SECONDS, deep_scan=False):
    if not collection_config().get("allow_llm_source_data", False):
        raise ValueError("LLM source data is disabled; narratives run after deterministic selection")
    prompt_text = build_search_prompt(now, cutoff, seed_articles=seed_articles, deep_scan=deep_scan)
    ctx = ssl.create_default_context()
    last_error = None
    for model_name in (GEMINI_SEARCH_MODEL, *GEMINI_FALLBACK_MODELS):
        payload = {
            "contents": [{"parts": [{"text": prompt_text}]}],
            "tools": [{"google_search": {}}],
            "generationConfig": {
                "temperature": 0.1,
                **({"thinkingConfig": {"thinkingBudget": 0}} if "flash" in model_name and "2.5" in model_name else {}),
            },
        }
        request = urllib.request.Request(
            GEMINI_URL.format(model=model_name),
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
        )
        try:
            with urllib.request.urlopen(request, context=ctx, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code in {404, 429, 500, 503}:
                continue
            raise
    raise last_error


def apply_search_enrichment(response, seed_articles, classify_topics_fn=None):
    """Legacy entry point: search-generated prose is never publisher evidence."""
    return 0


def parse_search_response(response, now, cutoff, classify_topics_fn=None):
    """Legacy entry point: model JSON cannot establish a real article, date or publisher."""
    return []


def collect(api_key, now, cutoff, post=None, classify_topics_fn=None, include_rss=None, deep_scan=False):
    """Collect publisher-written strategic reports and wire/trade articles without using LLM output as source data.

    Legacy arguments remain for compatibility. Existing RSS/newsroom collection handles daily news.
    """
    if include_rss is False:
        return [], {"status": "not_configured", "error": "Direct publication collection disabled", "articles": 0}
    articles = []
    errors = []
    try:
        strat_articles = collect_strategic_publications(now, cutoff, classify_topics_fn=classify_topics_fn)
        articles.extend(strat_articles)
    except Exception as exc:
        LOGGER.warning("Strategic publication collection failed", exc_info=True)
        errors.append(type(exc).__name__)
    if collection_config().get("allow_google_news", False):
        try:
            gnews_articles = collect_google_news_rss(now, cutoff, classify_topics_fn=classify_topics_fn, deep_scan=deep_scan)
            articles.extend(gnews_articles)
        except Exception as exc:
            LOGGER.warning("Google News RSS collection failed", exc_info=True)
            errors.append(type(exc).__name__)
    if not articles and errors:
        return [], {"status": "error", "error": "; ".join(errors), "articles": 0}
    if not articles:
        return [], {"status": "error", "error": "No verified strategic publications available", "articles": 0}
    return articles, {"status": "active", "error": "; ".join(errors), "articles": len(articles)}
