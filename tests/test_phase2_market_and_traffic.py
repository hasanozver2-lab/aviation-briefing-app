"""Tests for Phase 2: EUR/USD & USD/TRY market display and official EUROCONTROL measured traffic."""

from datetime import datetime, timezone

from api import _eurocontrol_traffic, airspace_radar

NOW = datetime(2026, 11, 30, 11, 0, tzinfo=timezone.utc)

MOCK_CT = [
    ["Entity", "Week", "Day", "Flights 2019 (Reference)", "Flights", "% vs 2019 (Daily)", "Flights (7-day moving average)", "% vs 2019 (7-day Moving Average)", "Day 2019", "Day Previous Year", "Flights 2025 (Reference)", "% vs 2025 (Daily)", "% vs 2025 (7-day Moving Average)"],
    ["string", "number", "date", "number", "number", "number", "number", "number", "date", "date", "number", "number", "number"],
    ["-Total Network Manager Area", "48", "2026-11-29", "25482", "26445", "0.0378", "25857.86", "-0.0163", "2019-12-01", "2025-11-30", "26609", "-0.00616", "-0.0153"],
    ["Türkiye", "48", "2026-11-29", "2410", "3120", "0.2946", "3095.0", "0.28", "2019-12-01", "2025-11-30", "2960", "0.05405", "0.048"],
]

MOCK_APT = [
    ["Entity", "Week", "Day", "Flights 2019 (Reference)", "Flights", "% vs 2019 (Daily)", "Flights (7-day moving average)", "% vs 2019 (7-day Moving Average)", "Day 2019", "State", "Day Previous Year", "Flights 2025 (Reference)", "% vs 2025 (Daily)", "% vs 2025 (7-day Moving Average)"],
    ["string", "number", "date", "number", "number", "number", "number", "number", "date", "string", "date", "number", "number", "number"],
    ["Istanbul", "48", "2026-11-29", "1210", "1403", "0.159", "1390.0", "0.14", "2019-12-01", "Türkiye", "2025-11-30", "1501", "-0.06528", "-0.02"],
    ["Madrid Barajas", "48", "2026-11-29", "1150", "1309", "0.138", "1280.0", "0.11", "2019-12-01", "Spain", "2025-11-30", "1225", "0.06857", "0.05"],
    ["Istanbul Sabiha Gokcen", "48", "2026-11-29", "610", "725", "0.188", "715.0", "0.17", "2019-12-01", "Türkiye", "2025-11-30", "680", "0.06617", "0.06"],
]

MOCK_AO = [
    ["Entity", "Week", "Day", "Flights 2019 (Reference)", "Flights", "% vs 2019 (Daily)", "Flights (7-day moving average)", "% vs 2019 (7-day Moving Average)", "Day 2019", "Day Previous Year", "Flights 2025 (Reference)", "% vs 2025 (Daily)", "% vs 2025 (7-day Moving Average)"],
    ["string", "number", "date", "number", "number", "number", "number", "number", "date", "date", "number", "number", "number"],
    ["Ryanair Group", "48", "2026-11-29", "2300", "3176", "0.38", "3050.0", "0.35", "2019-12-01", "2025-11-30", "3138", "0.0121", "0.015"],
    ["easyJet Group", "48", "2026-11-29", "1450", "1507", "0.039", "1480.0", "0.03", "2019-12-01", "2025-11-30", "1462", "0.03077", "0.025"],
    ["Turkish Airlines Group", "48", "2026-11-29", "1320", "1475", "0.117", "1460.0", "0.10", "2019-12-01", "2025-11-30", "1537", "-0.04033", "-0.02"],
]


def test_eurocontrol_parser_extracts_network_turkiye_iga_and_thy():
    traffic = _eurocontrol_traffic.parse_eurocontrol_tables(MOCK_CT, apt_table=MOCK_APT, ao_table=MOCK_AO, now=NOW)
    assert traffic is not None
    assert traffic["status"] == "ok"
    assert traffic["data_type"] == "measured_official"
    assert traffic["is_estimate"] is False
    assert traffic["as_of"] == "2026-11-29"
    assert traffic["daily_commercial_flights"] == 26445
    assert traffic["daily_commercial_flights_str"] == "26,445"
    assert traffic["active_airborne_now"] == 25858
    assert traffic["trend_yoy_pct"] == "−0.6%"

    labels_en = [r["name_en"] for r in traffic["regions"]]
    assert any("Türkiye Airspace" in lbl for lbl in labels_en)
    assert any("iGA Istanbul (Europe #1)" in lbl for lbl in labels_en)
    assert any("Turkish Airlines Group (Europe #3)" in lbl for lbl in labels_en)
    assert any("Sabiha Gökçen" in lbl for lbl in labels_en)


def test_present_radar_preserves_measured_eurocontrol_and_drops_old_estimates():
    measured = _eurocontrol_traffic.parse_eurocontrol_tables(MOCK_CT, apt_table=MOCK_APT, ao_table=MOCK_AO, now=NOW)
    radar = {"zones": [], "global_traffic": measured}
    presented = airspace_radar.present_radar(radar, now=NOW)
    assert presented["global_traffic"]["status"] == "ok"
    assert presented["global_traffic"]["daily_commercial_flights"] == 26445
    assert presented["global_traffic"]["is_stale"] is False

    # Old synthetic estimate is still sanitized to unavailable
    legacy = {"zones": [], "global_traffic": {"is_estimate": True, "daily_commercial_flights": 111200}}
    sanitized = airspace_radar.present_radar(legacy, now=NOW)
    assert sanitized["global_traffic"]["status"] == "unavailable"
    assert sanitized["global_traffic"]["daily_commercial_flights"] is None
