"""Official EUROCONTROL Network Manager daily flight traffic collector.

Pulls measured daily IFR flight statistics published by EUROCONTROL Aviation Intelligence Unit
(`https://www.eurocontrol.int/Economics/`):
- `tfc_ct_data.json`      -> Total Network Manager Area & Türkiye daily flights
- `tfc_apt_100_data.json` -> Top 100 European airports (including iGA Istanbul & Sabiha Gökçen)
- `tfc_ao_data.json`      -> Top European aircraft operator groups (including Turkish Airlines Group)

Never estimates or fabricates counts: if the official endpoint is unreachable, returns `unavailable`.
"""

import json
import re
import urllib.request
from datetime import date, datetime, timezone

EUROCONTROL_BASE = "https://www.eurocontrol.int/Economics"
CT_URL = f"{EUROCONTROL_BASE}/tfc_ct_data.json"
APT_URL = f"{EUROCONTROL_BASE}/tfc_apt_100_data.json"
AO_URL = f"{EUROCONTROL_BASE}/tfc_ao_data.json"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
STALE_AFTER_DAYS = 5

try:
    from . import feed_discovery
    _UA = feed_discovery.USER_AGENT
except ImportError:
    try:
        import feed_discovery
        _UA = feed_discovery.USER_AGENT
    except ImportError:
        _UA = "Mozilla/5.0 (compatible; aviation-briefing-app/1.0; +https://github.com/hasanozver2-lab/aviation-briefing-app)"

DEFAULT_HEADERS = {
    "User-Agent": _UA,
    "Accept": "application/json,text/plain,*/*",
}


def _fetch_json(url, timeout=12):
    req = urllib.request.Request(url, headers=DEFAULT_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _to_float(val):
    try:
        return float(str(val).strip())
    except (TypeError, ValueError):
        return None


def _fmt_int(val):
    if val is None:
        return "—"
    return f"{int(round(val)):,}"


def _fmt_pct(ratio):
    if ratio is None:
        return ""
    pct = ratio * 100.0
    sign = "+" if pct > 0 else ("−" if pct < 0 else "")
    return f"{sign}{abs(pct):.1f}%"


def _extract_latest_rows(table):
    """Parse Google Visualization array-of-arrays table into (header, latest_date_str, rows_for_latest_date)."""
    if not isinstance(table, list) or len(table) < 3:
        return [], "", []
    header = [str(col).strip() for col in table[0]]
    data_rows = [
        r for r in table[1:]
        if isinstance(r, list) and len(r) >= 7 and DATE_RE.match(str(r[2]).strip())
    ]
    if not data_rows:
        return header, "", []
    latest_day = max(str(r[2]).strip() for r in data_rows)
    day_rows = [r for r in data_rows if str(r[2]).strip() == latest_day]
    return header, latest_day, day_rows


def _yoy_col_index(header):
    """Find the '% vs <prev_year> (Daily)' column index dynamically so year rollovers work automatically."""
    for idx in range(len(header) - 1, -1, -1):
        col = header[idx].lower()
        if "(daily)" in col and "% vs" in col and "2019" not in col:
            return idx
    return len(header) - 2 if len(header) >= 2 else -1


def parse_eurocontrol_tables(ct_table, apt_table=None, ao_table=None, now=None):
    """Convert raw EUROCONTROL JSON tables into a verified `global_traffic` payload."""
    ct_header, latest_day, ct_rows = _extract_latest_rows(ct_table)
    if not latest_day or not ct_rows:
        return None

    ct_yoy_idx = _yoy_col_index(ct_header)
    by_country = {str(r[0]).strip(): r for r in ct_rows}
    total_row = by_country.get("-Total Network Manager Area")
    if not total_row:
        total_row = next((r for r in ct_rows if "total network" in str(r[0]).lower()), None)
    if not total_row:
        return None

    nm_flights = _to_float(total_row[4])
    nm_avg_7d = _to_float(total_row[6])
    nm_yoy = _to_float(total_row[ct_yoy_idx]) if ct_yoy_idx >= 0 and ct_yoy_idx < len(total_row) else None
    if nm_flights is None:
        return None

    regions = []

    # 1) Türkiye airspace daily flights
    tr_row = by_country.get("Türkiye") or by_country.get("Turkey")
    if tr_row:
        tr_flights = _to_float(tr_row[4])
        tr_yoy = _to_float(tr_row[ct_yoy_idx]) if ct_yoy_idx >= 0 and ct_yoy_idx < len(tr_row) else None
        if tr_flights is not None:
            regions.append({
                "name": "Türkiye Airspace (Daily)",
                "name_en": "Türkiye Airspace (Daily)",
                "name_tr": "Türkiye Airspace (Daily)",
                "flights": int(round(tr_flights)),
                "flights_str": _fmt_int(tr_flights),
                "trend": _fmt_pct(tr_yoy),
            })

    # 2) iGA Istanbul Airport & Sabiha Gökçen from Top 100 Airports
    if apt_table:
        apt_header, apt_day, apt_rows = _extract_latest_rows(apt_table)
        apt_yoy_idx = _yoy_col_index(apt_header)
        ranked_apts = sorted(
            [r for r in apt_rows if not str(r[0]).startswith("-") and _to_float(r[4]) is not None],
            key=lambda r: _to_float(r[4]) or 0,
            reverse=True,
        )
        for rank, r in enumerate(ranked_apts, start=1):
            name = str(r[0]).strip()
            if name.lower() == "istanbul":
                fl = _to_float(r[4])
                yoy = _to_float(r[apt_yoy_idx]) if 0 <= apt_yoy_idx < len(r) else None
                regions.append({
                    "name": f"iGA Istanbul (Europe #{rank})",
                    "name_en": f"iGA Istanbul (Europe #{rank})",
                    "name_tr": f"iGA Istanbul (Europe #{rank})",
                    "flights": int(round(fl)),
                    "flights_str": _fmt_int(fl),
                    "trend": _fmt_pct(yoy),
                })
                break

        # Bottom strip items: Top operators + Sabiha Gökçen + Top European hubs
        if ao_table:
            ao_header, _, ao_rows = _extract_latest_rows(ao_table)
            ao_yoy_idx = _yoy_col_index(ao_header)
            ranked_aos = sorted(
                [r for r in ao_rows if not str(r[0]).startswith("-") and _to_float(r[4]) is not None],
                key=lambda r: _to_float(r[4]) or 0,
                reverse=True,
            )
            for rank, r in enumerate(ranked_aos, start=1):
                if "turkish airlines" in str(r[0]).lower():
                    fl = _to_float(r[4])
                    yoy = _to_float(r[ao_yoy_idx]) if 0 <= ao_yoy_idx < len(r) else None
                    regions.append({
                        "name": f"Turkish Airlines Group (Europe #{rank})",
                        "name_en": f"Turkish Airlines Group (Europe #{rank})",
                        "name_tr": f"Turkish Airlines Group (Europe #{rank})",
                        "flights": int(round(fl)),
                        "flights_str": _fmt_int(fl),
                        "trend": _fmt_pct(yoy),
                    })
                    break
            if ranked_aos:
                leader = ranked_aos[0]
                if "turkish airlines" not in str(leader[0]).lower():
                    fl = _to_float(leader[4])
                    yoy = _to_float(leader[ao_yoy_idx]) if 0 <= ao_yoy_idx < len(leader) else None
                    regions.append({
                        "name": f"{leader[0]} (#1)",
                        "name_en": f"{leader[0]} (#1)",
                        "name_tr": f"{leader[0]} (#1)",
                        "flights": int(round(fl)),
                        "flights_str": _fmt_int(fl),
                        "trend": _fmt_pct(yoy),
                    })

        for r in ranked_apts:
            if "sabiha" in str(r[0]).lower():
                fl = _to_float(r[4])
                yoy = _to_float(r[apt_yoy_idx]) if 0 <= apt_yoy_idx < len(r) else None
                regions.append({
                    "name": "Sabiha Gökçen (SAW)",
                    "name_en": "Sabiha Gökçen (SAW)",
                    "name_tr": "Sabiha Gökçen (SAW)",
                    "flights": int(round(fl)),
                    "flights_str": _fmt_int(fl),
                    "trend": _fmt_pct(yoy),
                })
                break

    ref_now = now if isinstance(now, datetime) else datetime.now(timezone.utc)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=timezone.utc)
    age_days = max(0, (ref_now.date() - date.fromisoformat(latest_day)).days)

    return {
        "status": "ok",
        "data_type": "measured_official",
        "is_estimate": False,
        "as_of": latest_day,
        "age_days": age_days,
        "is_stale": age_days > STALE_AFTER_DAYS,
        "updated_at": ref_now.isoformat(timespec="seconds"),
        "source": f"EUROCONTROL Network Manager · Official Measured ({latest_day})",
        "source_en": f"EUROCONTROL Network Manager · Official Measured ({latest_day})",
        "source_tr": f"EUROCONTROL Network Manager · Official Measured ({latest_day})",
        "daily_commercial_flights": int(round(nm_flights)),
        "daily_commercial_flights_str": _fmt_int(nm_flights),
        "trend_yoy_pct": _fmt_pct(nm_yoy),
        "active_airborne_now": int(round(nm_avg_7d)) if nm_avg_7d is not None else None,
        "active_airborne_now_str": _fmt_int(nm_avg_7d) if nm_avg_7d is not None else "—",
        "secondary_metric_type": "rolling_7d_avg",
        "regions": regions,
    }


def fetch_eurocontrol_traffic(now=None, fetcher=None, timeout=12):
    """Fetch official EUROCONTROL daily traffic JSONs; return None on network/parse error."""
    get_json = fetcher or (lambda url: _fetch_json(url, timeout=timeout))
    try:
        ct_table = get_json(CT_URL)
    except Exception:
        return None
    apt_table = None
    ao_table = None
    try:
        apt_table = get_json(APT_URL)
    except Exception:
        pass
    try:
        ao_table = get_json(AO_URL)
    except Exception:
        pass
    try:
        return parse_eurocontrol_tables(ct_table, apt_table=apt_table, ao_table=ao_table, now=now)
    except Exception:
        return None
