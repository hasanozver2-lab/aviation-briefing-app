from datetime import date, datetime, timezone

from api import _engine, airspace_radar, earnings_calendar, fleet_watch


def test_calendar_never_runs_out_of_upcoming_events_in_any_month_or_year():
    for check_date in (date(2026, 11, 30), date(2026, 12, 20), date(2027, 2, 15), date(2027, 6, 10)):
        cal = earnings_calendar.load_calendar(now=check_date)
        assert cal["upcoming_count"] >= 8, check_date
        assert cal["financial_count"] >= 2, check_date
        assert cal["traffic_count"] >= 5, check_date
        assert "En yakın açıklama:" in cal["highlight_tr"]


def test_calendar_auto_verifies_past_release_when_matching_briefing_story_exists():
    stories = [{
        "headline": "Turkish Airlines October 2026 Passenger Traffic Rises 6%",
        "lead": "THY carried 7.4 million passengers with an 83% load factor.",
        "original_source": {"title": "THY October Traffic", "source_name": "THY IR", "url": "https://investor.turkishairlines.com/oct26"},
    }]
    cal = earnings_calendar.load_calendar(now=date(2026, 11, 25), stories=stories)
    thy_oct = next(e for e in cal["events"] if e["id"] == "thy-traffic-2026-11")
    assert thy_oct["publication_status"] == "CONFIRMED_REPORTED"
    assert "Doğrulandı" in thy_oct["badge_tr"]
    assert thy_oct["official_url"] == "https://investor.turkishairlines.com/oct26"


def test_fleet_watch_is_fresh_today_and_attaches_live_story_signals():
    now = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
    stories = [{
        "story_id": "s-xlr",
        "headline": "Middle East Airlines Outlines Airbus A321XLR Network in NW26",
        "lead": "MEA deploys 160-seater A321XLR on European routes.",
        "original_source": {"title": "MEA A321XLR", "source_name": "AeroRoutes", "url": "https://aeroroutes.com/mea-xlr"},
    }]
    fw = fleet_watch.load_fleet_watch(now=now, stories=stories)
    assert fw["status"] == "reference" and fw["is_stale"] is False
    xlr = next(p for p in fw["programs"] if p["id"] == "airbus-a321xlr-entry")
    assert len(xlr["live_signals"]) == 1
    assert "Middle East Airlines" in xlr["live_signals"][0]["headline"]


def test_all_live_easa_czib_titles_map_to_real_firs_and_nonzero_coordinates():
    live_titles = [
        "Airspace of Lebanon",
        "Airspace of Iran",
        "Airspace of the Russian Federation",
        "Airspace of South Sudan",
        "Airspace of Sudan",
        "Airspace of Ukraine",
        "Airspace of Yemen – Sana’a Flight Information Region",
        "Airspace of Libya",
        "Airspace of Syria",
        "Airspace of Israel",
        "Airspace of Iraq",
        "Airspace of Somalia",
        "Venezuela and neighbouring airspace",
        "Airspace of Egypt, North Sinai Governorate",
        "Airspace of Ethiopia – Tigray Region",
        "Airspace of Kenya",
        "Airspace of North Korea – Pyongyang Flight Information Region",
        "Airspace of Pakistan – Baluchistan and Khyber Pakhtunkhwa provinces",
        "Airspace of Afghanistan",
        "Airspace of Mali",
        "Airspace of Saudi Arabia",
        "Airspace of Jordan",
        "Airspace of the Persian Gulf and Gulf of Oman",
    ]
    seen_ids = set()
    for title in live_titles:
        rec = airspace_radar.build_zone_record({"title": title, "link": "https://easa.europa.eu/czib-2026-01"})
        assert rec["fir"] != "Regional FIR", title
        assert (rec["lat"], rec["lon"]) != (0.0, 0.0), title
        assert rec["id"] not in seen_ids, f"Duplicate zone id {rec['id']} for {title}"
        seen_ids.add(rec["id"])
