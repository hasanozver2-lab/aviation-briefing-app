"""FIR Detour, Block-Time & Fuel Burn Impact Matrix (_fir_detour.py).

Models the operational block-time, routing distance, fuel-burn, and direct
operating cost (DOC) penalties across major intercontinental air corridors
affected by active EASA CZIB / NOTAM airspace closures, dynamically anchored to
the briefing's verified Jet A-1 / Brent fuel benchmark.
"""

GALLONS_PER_BARREL = 42.0
BARRELS_PER_METRIC_TON_JET = 7.88
GALLONS_PER_METRIC_TON_JET = GALLONS_PER_BARREL * BARRELS_PER_METRIC_TON_JET
IMPLICIT_JET_PREMIUM_FACTOR = 1.28
FALLBACK_JET_USD_PER_MT = 850.0

WIDEBODY_BURN_KG_PER_MIN = 110.0
NARROWBODY_BURN_KG_PER_MIN = 42.0
WIDEBODY_NON_FUEL_DOC_USD_PER_MIN = 38.0
NARROWBODY_NON_FUEL_DOC_USD_PER_MIN = 18.0

CORRIDOR_TEMPLATES = (
    {
        "id": "eu-east-asia-north",
        "corridor": "Europe ↔ East Asia (Japan / Korea / China)",
        "trigger_zones": ("ukraine", "russia-south"),
        "severity": "CRITICAL",
        "aircraft_gauge": "Widebody (A350-900 / B777-300ER)",
        "gauge_code": "widebody",
        "detour_nm_range": "+680 to +1,150 nm",
        "block_time_range": "+95 to +155 min",
        "avg_extra_minutes": 125,
        "reroute_path": "Diverted south via Türkiye–Caucasus–Caspian–Kazakhstan ('Middle Corridor') or north via Polar Alaska.",
        "carrier_dynamics": "European flag carriers (Lufthansa, Air France-KLM, British Airways, Finnair) absorb severe block-hour and crew-relief costs; Chinese carriers and Istanbul/Gulf hubs retain shorter elapsed schedules.",
        "exposed_carriers": ["Lufthansa", "Finnair", "Air France", "British Airways"],
        "advantaged_hubs": ["Turkish Airlines (IST)", "Emirates (DXB)", "Qatar Airways (DOH)"],
    },
    {
        "id": "eu-south-asia-iran",
        "corridor": "Europe ↔ India / SE Asia / Australia",
        "trigger_zones": ("iran", "iraq"),
        "severity": "CRITICAL",
        "aircraft_gauge": "Widebody (B787-9 / A350 / B777)",
        "gauge_code": "widebody",
        "detour_nm_range": "+260 to +440 nm",
        "block_time_range": "+35 to +55 min",
        "avg_extra_minutes": 45,
        "reroute_path": "Bypassing Tehran (OIIX) & low-level Baghdad (ORBB) via Egypt–Saudi Arabia (HECC/OEJD) or Baku–Caspian–Turkmenistan.",
        "carrier_dynamics": "Concentrates Europe–Asia waves into narrow Sinai and Baku–Turkmenbashi ATC choke points, increasing en-route slot delays and connection-bank missed-baggage risk.",
        "exposed_carriers": ["Lufthansa", "British Airways", "Singapore Airlines", "Qantas"],
        "advantaged_hubs": [],
    },
    {
        "id": "red-sea-horn-africa",
        "corridor": "Europe & Gulf ↔ East / Southern Africa",
        "trigger_zones": ("yemen", "sudan", "south-sudan", "somalia"),
        "severity": "HIGH",
        "aircraft_gauge": "Widebody (B787 / A330 / A350)",
        "gauge_code": "widebody",
        "detour_nm_range": "+220 to +380 nm",
        "block_time_range": "+30 to +50 min",
        "avg_extra_minutes": 40,
        "reroute_path": "Avoiding Khartoum (HSSS) & Sana'a (OYSC) FIRs via central Saudi Arabia (OEJD) overland airways or western Chad/Cameroon doglegs.",
        "carrier_dynamics": "Adds overflight permit complexity and payload restrictions on hot-and-high African departures (ADD/NBO/JNB) due to higher trip-fuel uplift.",
        "exposed_carriers": ["Kenya Airways", "Ethiopian Airlines", "British Airways", "KLM"],
        "advantaged_hubs": [],
    },
    {
        "id": "levant-east-med",
        "corridor": "Europe & Türkiye ↔ Levant / Eastern Med",
        "trigger_zones": ("lebanon", "israel", "syria", "jordan"),
        "severity": "HIGH",
        "aircraft_gauge": "Narrowbody (A321neo / B737-8)",
        "gauge_code": "narrowbody",
        "detour_nm_range": "+110 to +210 nm",
        "block_time_range": "+18 to +32 min",
        "avg_extra_minutes": 25,
        "reroute_path": "Cyprus (LCCC) offshore routing & Amman/Red Sea metering fixes; mandatory inertial/IRS procedures due to severe GNSS spoofing.",
        "carrier_dynamics": "Requires extra alternate-airport contingency fuel uplift (+1.5–2.0 mt tankered), daytime-only crew turnarounds, and rapid tactical cancellation buffers.",
        "exposed_carriers": ["Middle East Airlines", "El Al", "Ryanair", "Wizz Air"],
        "advantaged_hubs": [],
    },
    {
        "id": "hormuz-gulf-trunk",
        "corridor": "Persian Gulf Hubs ↔ Europe & Asia Trunk",
        "trigger_zones": ("persian-gulf", "iran"),
        "severity": "WATCH",
        "aircraft_gauge": "Widebody (A380 / B777-300ER / A350)",
        "gauge_code": "widebody",
        "detour_nm_range": "+85 to +160 nm",
        "block_time_range": "+15 to +25 min",
        "avg_extra_minutes": 20,
        "reroute_path": "Funneling DXB/DOH/AUH departure banks south through Muscat (OOMM) & Bahrain (OBBB) airways clear of Iranian coastal ADIZ.",
        "carrier_dynamics": "Compresses midnight/morning Gulf mega-hub departure banks onto fewer southern exit fixes, adding taxi/holding burn and GNSS spoofing workload.",
        "exposed_carriers": ["Emirates", "Qatar Airways", "Etihad Airways", "flydubai"],
        "advantaged_hubs": [],
    },
)


def _series_map(market):
    items = (market or {}).get("items") if isinstance(market, dict) else None
    if not isinstance(items, list):
        return {}
    out = {}
    for item in items:
        if isinstance(item, dict) and item.get("series_id") and item.get("value") is not None:
            try:
                out[item["series_id"]] = (float(item["value"]), str(item.get("as_of") or ""), str(item.get("source") or ""))
            except (TypeError, ValueError):
                continue
    return out


def resolve_jet_fuel_benchmark(market=None):
    """Derive Jet A-1 price in USD/metric ton from the briefing's verified market series."""
    series = _series_map(market)
    brent_tuple = series.get("brent_spot") or series.get("brent_futures")
    brent_val = round(brent_tuple[0], 2) if brent_tuple else None

    if "us_gulf_coast_jet_fuel" in series:
        gal_val, as_of, src = series["us_gulf_coast_jet_fuel"]
        if gal_val > 0:
            usd_bbl = gal_val * GALLONS_PER_BARREL
            usd_mt = gal_val * GALLONS_PER_METRIC_TON_JET
            return {
                "jet_usd_per_mt": round(usd_mt),
                "jet_usd_per_bbl": round(usd_bbl, 2),
                "brent_usd_per_bbl": brent_val,
                "as_of": as_of,
                "basis": "verified_eia_jet_fuel",
                "source_label": src or "EIA U.S. Gulf Coast Kerosene-Type Jet Fuel",
            }

    if brent_tuple and "jet_fuel_brent_crack_spread" in series:
        crack_val, crack_date, crack_src = series["jet_fuel_brent_crack_spread"]
        usd_bbl = brent_tuple[0] + crack_val
        if usd_bbl > 0:
            return {
                "jet_usd_per_mt": round(usd_bbl * BARRELS_PER_METRIC_TON_JET),
                "jet_usd_per_bbl": round(usd_bbl, 2),
                "brent_usd_per_bbl": brent_val,
                "as_of": crack_date or brent_tuple[1],
                "basis": "verified_brent_plus_crack",
                "source_label": crack_src or "EIA Brent Spot + USGC Crack Spread",
            }

    if brent_tuple and brent_tuple[0] > 0:
        usd_bbl = brent_tuple[0] * IMPLICIT_JET_PREMIUM_FACTOR
        return {
            "jet_usd_per_mt": round(usd_bbl * BARRELS_PER_METRIC_TON_JET),
            "jet_usd_per_bbl": round(usd_bbl, 2),
            "brent_usd_per_bbl": brent_val,
            "as_of": brent_tuple[1],
            "basis": "brent_implied_jet",
            "source_label": f"{brent_tuple[2] or 'Brent'} (1.28x Jet A-1 refine factor)",
        }

    return {
        "jet_usd_per_mt": round(FALLBACK_JET_USD_PER_MT),
        "jet_usd_per_bbl": round(FALLBACK_JET_USD_PER_MT / BARRELS_PER_METRIC_TON_JET, 2),
        "brent_usd_per_bbl": None,
        "as_of": "",
        "basis": "reference_baseline",
        "source_label": "Standard industry Jet A-1 reference ($850/mt)",
    }


def _compute_corridor_row(template, active_zones_by_id, jet_usd_per_mt):
    matched_zones = [active_zones_by_id[zid] for zid in template["trigger_zones"] if zid in active_zones_by_id]
    if not matched_zones:
        return None

    is_widebody = template["gauge_code"] == "widebody"
    burn_kg_min = WIDEBODY_BURN_KG_PER_MIN if is_widebody else NARROWBODY_BURN_KG_PER_MIN
    non_fuel_min = WIDEBODY_NON_FUEL_DOC_USD_PER_MIN if is_widebody else NARROWBODY_NON_FUEL_DOC_USD_PER_MIN

    avg_min = template["avg_extra_minutes"]
    extra_fuel_mt = round((avg_min * burn_kg_min) / 1000.0, 2)
    extra_fuel_usd = round(extra_fuel_mt * jet_usd_per_mt)
    extra_doc_usd = round(extra_fuel_usd + (avg_min * non_fuel_min))

    firs = []
    for z in matched_zones:
        fir_label = str(z.get("fir") or "").split("/")[0].strip()
        if fir_label and fir_label not in firs:
            firs.append(fir_label)

    return {
        "id": template["id"],
        "corridor": template["corridor"],
        "severity": template["severity"],
        "active_firs": firs,
        "aircraft_gauge": template["aircraft_gauge"],
        "detour_nm_range": template["detour_nm_range"],
        "block_time_range": template["block_time_range"],
        "avg_extra_minutes": avg_min,
        "extra_fuel_mt": extra_fuel_mt,
        "extra_fuel_usd": extra_fuel_usd,
        "extra_doc_usd": extra_doc_usd,
        "roundtrip_doc_usd": extra_doc_usd * 2,
        "reroute_path": template["reroute_path"],
        "carrier_dynamics": template["carrier_dynamics"],
        "exposed_carriers": list(template["exposed_carriers"]),
        "advantaged_hubs": list(template["advantaged_hubs"]),
    }


def build_corridor_impacts(zones, market=None):
    """Build the FIR Detour & Fuel Burn Impact summary for active conflict zones."""
    active_by_id = {
        str(z.get("id")): z
        for z in (zones or [])
        if isinstance(z, dict) and z.get("id")
    }
    fuel_bench = resolve_jet_fuel_benchmark(market)
    jet_usd_mt = fuel_bench["jet_usd_per_mt"]

    corridors = []
    for template in CORRIDOR_TEMPLATES:
        row = _compute_corridor_row(template, active_by_id, jet_usd_mt)
        if row:
            corridors.append(row)

    return {
        "status": "ok" if corridors else "empty",
        "corridor_count": len(corridors),
        "fuel_benchmark": fuel_bench,
        "methodology_note": (
            "Engineering corridor estimates based on standard fleet fuel burn "
            "(6.6 mt/hr widebody, 2.5 mt/hr narrowbody) plus variable crew/maintenance/ATC DOC, "
            "priced at the briefing's Jet A-1 benchmark."
        ),
        "corridors": corridors,
    }
