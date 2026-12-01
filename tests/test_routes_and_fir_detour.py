"""Tests for Route & Capacity Changes Matrix (_route_intel) and FIR Detour & Fuel Burn Impact (_fir_detour)."""

from pathlib import Path

from api import _fir_detour, _route_intel, airspace_radar

PROJECT_DIR = Path(__file__).resolve().parents[1]


def test_route_intel_extracts_new_routes_gauge_and_boosts_while_rejecting_non_schedule_noise():
    stories = [
        {
            "story_id": "s-air-china",
            "headline": "Air China and Sun PhuQuoc Airways Expand Regional Networks in First Quarter 2027",
            "lead": "Air China will launch nonstop service between Beijing Capital and Vientiane starting January 16, 2027.",
            "data_points": ["3x weekly Beijing–Vientiane flights", "Airbus A321neo aircraft for PEK-VTE"],
            "region_section": "Asia-Pacific",
            "event_type": "route_network_change",
            "original_source": {"title": "Air China Adds Beijing – Vientiane in 1Q27", "source_name": "AeroRoutes", "url": "https://aeroroutes.com/1"},
            "entities": {"carriers": [{"name": "Air China", "iata": "CA", "slug": "air-china"}]},
        },
        {
            "story_id": "s-mea-xlr",
            "headline": "Middle East Airlines Outlines Airbus A321XLR Network in NW26",
            "lead": "Middle East Airlines has launched scheduled operations with the Airbus A321XLR from Beirut to Geneva.",
            "data_points": ["4 weekly"],
            "region_section": "Middle East & Gulf",
            "event_type": "route_network_change",
            "original_source": {"title": "MEA Outlines A321XLR Network in NW26", "source_name": "AeroRoutes", "url": "https://aeroroutes.com/2"},
            "entities": {
                "carriers": [{"name": "Middle East Airlines", "iata": "ME", "slug": "middle-east-airlines"}],
                "aircraft": [{"slug": "a321xlr", "code": "A321XLR"}],
            },
        },
        {
            "story_id": "s-jetblue-cut",
            "headline": "JetBlue Consolidates Network with Cancellation of Six Nonstop Routes",
            "lead": "JetBlue is cutting six nonstop routes.",
            "data_points": ["6 nonstop routes"],
            "region_section": "Americas",
            "event_type": "route_network_change",
            "original_source": {"title": "JetBlue Cancels 6 Nonstop Routes", "source_name": "Simple Flying", "url": "https://simpleflying.com/jb"},
            "entities": {"carriers": [{"name": "JetBlue", "iata": "B6", "slug": "jetblue"}]},
        },
        # Conditional tax proposal — must NOT be classified as a confirmed schedule filing
        {
            "story_id": "s-ryanair-tax",
            "headline": "Ryanair Proposes $3.6 Billion Investment in Germany Contingent on Tax Repeal",
            "lead": "Ryanair has offered to operate 250 routes if the federal government abolishes the aviation tax.",
            "original_source": {"title": "Ryanair Germany Offer: $3.6bn and 250 Routes if Aviation Tax Goes", "source_name": "The Aviation Hub"},
            "entities": {"carriers": [{"name": "Ryanair", "iata": "FR", "slug": "ryanair"}]},
        },
        # Military/incident noise — must NOT appear in route radar
        {
            "story_id": "s-military",
            "headline": "Australian Military Investigation Cites Spatial Disorientation in Fatal 2023 MRH90 Crash",
            "event_type": "safety_incident",
            "original_source": {"title": "MRH90 crash report", "source_name": "FlightGlobal"},
            "entities": {"carriers": [{"name": "All Nippon Airways", "iata": "NH", "slug": "ana"}]},
        },
    ]

    radar = _route_intel.build_route_radar(stories)
    assert radar["status"] == "ok"
    assert radar["total_moves"] == 3
    by_id = {m["story_id"]: m for m in radar["moves"]}

    ca = by_id["s-air-china"]
    assert ca["action"] == "NEW_ROUTE"
    assert ca["carrier"] == "Air China" and ca["carrier_iata"] == "CA"
    assert "Beijing – Vientiane" in ca["route_pair"] and "PEK–VTE" in ca["route_pair"]
    assert ca["frequency"] == "3x weekly"
    assert ca["aircraft"] == "A321neo"
    assert ca["season"] == "1Q27"

    mea = by_id["s-mea-xlr"]
    assert mea["action"] == "GAUGE_CHANGE"
    assert mea["is_xlr"] is True
    assert mea["aircraft"] == "A321XLR"
    assert mea["season"] == "NW26"

    jb = by_id["s-jetblue-cut"]
    assert jb["action"] == "SUSPENSION"
    assert radar["counts"]["suspensions"] == 1
    assert "s-ryanair-tax" not in by_id
    assert "s-military" not in by_id


def test_fir_detour_anchors_fuel_cost_to_verified_eia_jet_fuel_and_scales_dynamically():
    zones = [
        {"id": "ukraine", "fir": "UKBV / UKDV", "risk_level": "DO_NOT_OPERATE"},
        {"id": "iran", "fir": "OIIX (Tehran)", "risk_level": "DO_NOT_OPERATE"},
        {"id": "lebanon", "fir": "OLBB (Beirut)", "risk_level": "DO_NOT_OPERATE"},
    ]
    low_market = {"items": [{"series_id": "us_gulf_coast_jet_fuel", "value": 2.50, "as_of": "2026-11-30", "source": "EIA"}]}
    high_market = {"items": [{"series_id": "us_gulf_coast_jet_fuel", "value": 3.50, "as_of": "2026-11-30", "source": "EIA"}]}

    low_impact = _fir_detour.build_corridor_impacts(zones, market=low_market)
    high_impact = _fir_detour.build_corridor_impacts(zones, market=high_market)

    assert low_impact["status"] == "ok"
    assert low_impact["fuel_benchmark"]["basis"] == "verified_eia_jet_fuel"
    assert high_impact["fuel_benchmark"]["jet_usd_per_mt"] > low_impact["fuel_benchmark"]["jet_usd_per_mt"]

    eu_asia_low = next(c for c in low_impact["corridors"] if c["id"] == "eu-east-asia-north")
    eu_asia_high = next(c for c in high_impact["corridors"] if c["id"] == "eu-east-asia-north")
    assert eu_asia_low["extra_fuel_mt"] == 13.75
    assert eu_asia_high["extra_fuel_usd"] > eu_asia_low["extra_fuel_usd"]
    assert eu_asia_high["roundtrip_doc_usd"] == eu_asia_high["extra_doc_usd"] * 2

    # Also verify present_radar attaches corridor_impacts cleanly
    presented = airspace_radar.present_radar({"zones": zones}, market=high_market)
    assert "corridor_impacts" in presented
    assert presented["corridor_impacts"]["corridor_count"] >= 3


def test_ui_exposes_routes_matrix_and_fir_detour_panel():
    html = (PROJECT_DIR / "public" / "index.html").read_text(encoding="utf-8")
    for token in (
        'data-page="routes"',
        'data-drawer-page="routes"',
        "function renderRoutesPage",
        "function renderCorridorImpacts",
        "FIR Detour, Block-Time &amp; Fuel Burn Impact Matrix",
        "Route &amp; Capacity Changes Matrix",
        "typeof v === \"object\" ? (v.name || v.slug || v.code || \"\")",
    ):
        assert token in html, token
