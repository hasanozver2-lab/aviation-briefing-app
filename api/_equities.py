"""Airline & OEM Equities and Fuel Cost Sensitivity Radar (_equities.py).

- Collection-time (`fetch_equities_snapshot`): Queries public 1-year daily bars for major global
  carriers and OEMs via Yahoo Finance v8 chart API (standard library only, never blocks pipeline).
- Read-time (`present_equities_watch`): Zero network calls. Combines stored quotes (if collected)
  with current Brent/Jet A-1 fuel regime sensitivity and verified briefing story catalysts.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import urllib.error
import urllib.parse
import urllib.request

YAHOO_CHART_BASE = "https://query1.finance.yahoo.com/v8/finance/chart"
FETCH_TIMEOUT_SECONDS = 8
MAX_WORKERS = 5
SPARKLINE_POINTS = 30
FUEL_HEADWIND_WEEKLY_PCT = 2.5
FUEL_TAILWIND_WEEKLY_PCT = -2.5

TRACKED_EQUITIES = (
    {
        "symbol": "LHA.DE",
        "entity": "Lufthansa Group",
        "short_ticker": "LHA",
        "currency": "EUR",
        "segment": "carrier",
        "region": "Europe",
        "fuel_opex_share": 0.24,
        "unhedged_ratio": 0.25,
        "hedge_note": "~75% rolling 12M hedged",
        "match_terms": ("lufthansa", "swiss", "eurowings", "austrian"),
    },
    {
        "symbol": "IAG.L",
        "entity": "IAG (BA & Iberia)",
        "dossier_entity": "British Airways",
        "short_ticker": "IAG",
        "currency": "GBp",
        "segment": "carrier",
        "region": "Europe",
        "fuel_opex_share": 0.26,
        "unhedged_ratio": 0.30,
        "hedge_note": "~70% 4Q rolling hedged",
        "match_terms": ("iag", "british airways", "iberia", "vueling", "aer lingus"),
    },
    {
        "symbol": "AF.PA",
        "entity": "Air France-KLM",
        "short_ticker": "AF",
        "currency": "EUR",
        "segment": "carrier",
        "region": "Europe",
        "fuel_opex_share": 0.25,
        "unhedged_ratio": 0.32,
        "hedge_note": "~68% rolling hedged",
        "match_terms": ("air france", "klm", "transavia"),
    },
    {
        "symbol": "RYAAY",
        "entity": "Ryanair Holdings",
        "dossier_entity": "Ryanair",
        "short_ticker": "RYAAY",
        "currency": "USD",
        "segment": "carrier",
        "region": "Europe",
        "fuel_opex_share": 0.38,
        "unhedged_ratio": 0.20,
        "hedge_note": "~80% FY forward hedged",
        "match_terms": ("ryanair",),
    },
    {
        "symbol": "THYAO.IS",
        "entity": "Turkish Airlines",
        "short_ticker": "THYAO",
        "currency": "TRY",
        "segment": "carrier",
        "region": "Europe",
        "fuel_opex_share": 0.29,
        "unhedged_ratio": 0.45,
        "hedge_note": "~50-55% layered collars",
        "match_terms": ("turkish airlines", "türk hava yolları", "thy", "ajet"),
    },
    {
        "symbol": "PGSUS.IS",
        "entity": "Pegasus Airlines",
        "dossier_entity": "Pegasus",
        "short_ticker": "PGSUS",
        "currency": "TRY",
        "segment": "carrier",
        "region": "Europe",
        "fuel_opex_share": 0.34,
        "unhedged_ratio": 0.42,
        "hedge_note": "~55-60% forward hedged",
        "match_terms": ("pegasus",),
    },
    {
        "symbol": "DAL",
        "entity": "Delta Air Lines",
        "dossier_entity": "Delta",
        "short_ticker": "DAL",
        "currency": "USD",
        "segment": "carrier",
        "region": "Americas",
        "fuel_opex_share": 0.22,
        "unhedged_ratio": 0.85,
        "hedge_note": "Trainer refinery crack hedge",
        "match_terms": ("delta air lines", "delta"),
    },
    {
        "symbol": "UAL",
        "entity": "United Airlines",
        "dossier_entity": "United",
        "short_ticker": "UAL",
        "currency": "USD",
        "segment": "carrier",
        "region": "Americas",
        "fuel_opex_share": 0.23,
        "unhedged_ratio": 1.00,
        "hedge_note": "Unhedged spot fuel exposure",
        "match_terms": ("united airlines", "united"),
    },
    {
        "symbol": "AIR.PA",
        "entity": "Airbus SE",
        "dossier_entity": "Airbus",
        "short_ticker": "AIR",
        "currency": "EUR",
        "segment": "oem",
        "region": "OEM",
        "fuel_opex_share": None,
        "unhedged_ratio": 0.0,
        "hedge_note": "OEM backlog & neo/XLR demand",
        "match_terms": ("airbus", "a320", "a321", "a350"),
    },
    {
        "symbol": "BA",
        "entity": "Boeing",
        "short_ticker": "BA",
        "currency": "USD",
        "segment": "oem",
        "region": "OEM",
        "fuel_opex_share": None,
        "unhedged_ratio": 0.0,
        "hedge_note": "OEM 737/787/777X rate driver",
        "match_terms": ("boeing", "737", "787", "777x"),
    },
)


def _pct_change(current, prior):
    if prior is None or prior <= 0 or current is None:
        return None
    return round(((current - prior) / prior) * 100.0, 2)


def _fetch_single_symbol(meta, opener=None):
    symbol = meta["symbol"]
    encoded = urllib.parse.quote(symbol, safe="")
    url = f"{YAHOO_CHART_BASE}/{encoded}?range=1y&interval=1d"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (AviationBriefing/1.0)", "Accept": "application/json"},
    )
    open_fn = opener or urllib.request.urlopen
    try:
        with open_fn(req, timeout=FETCH_TIMEOUT_SECONDS) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError, OSError):
        return symbol, None

    results = (payload.get("chart") or {}).get("result") or []
    if not results:
        return symbol, None
    first = results[0] or {}
    timestamps = first.get("timestamp") or []
    closes = (((first.get("indicators") or {}).get("quote") or [{}])[0]).get("close") or []
    currency = (first.get("meta") or {}).get("currency") or meta["currency"]

    points = []
    for ts, val in zip(timestamps, closes):
        if val is None:
            continue
        try:
            num = float(val)
        except (TypeError, ValueError):
            continue
        if num <= 0:
            continue
        dt_str = datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d")
        points.append((dt_str, round(num, 3)))

    if len(points) < 2:
        return symbol, None

    latest_date, latest_val = points[-1]
    prev_val = points[-2][1]
    week_val = points[max(0, len(points) - 6)][1]
    month_val = points[max(0, len(points) - 22)][1]
    all_vals = [p[1] for p in points]
    low_52 = min(all_vals)
    high_52 = max(all_vals)
    span_52 = high_52 - low_52
    pos_52 = round(((latest_val - low_52) / span_52) * 100.0, 1) if span_52 > 0 else 50.0

    return symbol, {
        "symbol": symbol,
        "close": latest_val,
        "currency": currency,
        "as_of": latest_date,
        "daily_pct": _pct_change(latest_val, prev_val),
        "weekly_pct": _pct_change(latest_val, week_val),
        "monthly_pct": _pct_change(latest_val, month_val),
        "low_52_weeks": low_52,
        "high_52_weeks": high_52,
        "position_52_weeks_pct": pos_52,
        "sparkline": [{"date": d, "value": v} for d, v in points[-SPARKLINE_POINTS:]],
    }


def fetch_equities_snapshot(opener=None):
    """Fetch 1-year daily quote snapshots for tracked aviation equities during pipeline runs."""
    quotes = {}
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = [pool.submit(_fetch_single_symbol, meta, opener) for meta in TRACKED_EQUITIES]
        for fut in futures:
            sym, data = fut.result()
            if data:
                quotes[sym] = data
    return {
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "Exchange delayed daily close (Yahoo Finance)",
        "quotes": quotes,
    }


def _extract_fuel_weekly_pct(market):
    items = (market or {}).get("items") or []
    by_id = {it.get("series_id"): it for it in items if isinstance(it, dict)}
    for key in ("us_gulf_coast_jet_fuel", "brent_spot", "brent_futures"):
        entry = by_id.get(key)
        if not entry:
            continue
        wk = (entry.get("changes") or {}).get("weekly_pct")
        if wk is not None:
            try:
                return float(wk), entry.get("name") or key
            except (TypeError, ValueError):
                continue
    return None, ""


def _match_entity_stories(meta, stories):
    terms = meta["match_terms"]
    hits = []
    for story in stories or []:
        if not isinstance(story, dict) or story.get("is_strategic_report"):
            continue
        headline = str(story.get("headline") or "")
        orig_title = str((story.get("original_source") or {}).get("title") or "")
        haystack = f"{headline} {orig_title}".lower()
        if any(term in haystack for term in terms):
            hits.append(headline)
    return hits


def present_equities_watch(stored_equities=None, market=None, stories=None):
    """Build read-time Airline & OEM Equities & Fuel Sensitivity payload without network calls."""
    quotes = (stored_equities or {}).get("quotes") if isinstance(stored_equities, dict) else {}
    if not isinstance(quotes, dict):
        quotes = {}

    fuel_wk_pct, fuel_anchor = _extract_fuel_weekly_pct(market)
    if fuel_wk_pct is None:
        fuel_regime = "NEUTRAL"
    elif fuel_wk_pct >= FUEL_HEADWIND_WEEKLY_PCT:
        fuel_regime = "HEADWIND"
    elif fuel_wk_pct <= FUEL_TAILWIND_WEEKLY_PCT:
        fuel_regime = "TAILWIND"
    else:
        fuel_regime = "NEUTRAL"

    presented_items = []
    for meta in TRACKED_EQUITIES:
        quote = quotes.get(meta["symbol"]) or {}
        catalysts = _match_entity_stories(meta, stories)
        opex_share = meta["fuel_opex_share"]
        est_margin_bps = None
        if opex_share is not None and fuel_wk_pct is not None:
            # Negative bps when fuel rises (cost headwind), positive bps when fuel drops (cost tailwind)
            est_margin_bps = int(round(-1.0 * fuel_wk_pct * opex_share * meta["unhedged_ratio"] * 100))

        presented_items.append({
            "symbol": meta["symbol"],
            "short_ticker": meta["short_ticker"],
            "entity": meta["entity"],
            "dossier_entity": meta.get("dossier_entity") or meta["entity"],
            "segment": meta["segment"],
            "region": meta["region"],
            "currency": quote.get("currency") or meta["currency"],
            "has_quote": bool(quote.get("close") is not None),
            "close": quote.get("close"),
            "as_of": quote.get("as_of") or "",
            "daily_pct": quote.get("daily_pct"),
            "weekly_pct": quote.get("weekly_pct"),
            "monthly_pct": quote.get("monthly_pct"),
            "low_52_weeks": quote.get("low_52_weeks"),
            "high_52_weeks": quote.get("high_52_weeks"),
            "position_52_weeks_pct": quote.get("position_52_weeks_pct"),
            "sparkline": quote.get("sparkline") or [],
            "fuel_opex_share_pct": int(round(opex_share * 100)) if opex_share is not None else None,
            "hedge_note": meta["hedge_note"],
            "est_weekly_margin_bps": est_margin_bps,
            "catalyst_count": len(catalysts),
            "top_catalyst": catalysts[0] if catalysts else "",
        })

    return {
        "status": "ok",
        "quotes_available": sum(1 for it in presented_items if it["has_quote"]),
        "total_tracked": len(presented_items),
        "fuel_regime": fuel_regime,
        "fuel_weekly_pct": fuel_wk_pct,
        "fuel_anchor": fuel_anchor,
        "updated_at": (stored_equities or {}).get("updated_at", "") if isinstance(stored_equities, dict) else "",
        "disclaimer": "Delayed market & fuel sensitivity benchmarks for aviation analysis only — not investment advice.",
        "items": presented_items,
    }
