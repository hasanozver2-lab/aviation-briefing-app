"""The label on a route card says what the airline in the headline does. Headlines come from the archive."""
import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from api import _route_intel

PUBLIC = Path(__file__).resolve().parent.parent / "public"


def card(headline, source_title=None, lead=""):
    return _route_intel.extract_route_move({
        "story_id": headline, "headline": headline, "lead": lead, "event_type": "route_network_change",
        "original_source": {"title": source_title or headline, "source_name": "AeroRoutes"}})


@pytest.mark.parametrize("headline, source_title, action", [
    # What the other airline does is not the news of this card
    ("TransNusa Doubles Denpasar–Melbourne Frequency as Vueling Adds Seasonal Ibiza Routes", "TransNusa Expands Denpasar – Melbourne Flights in NS27", "FREQ_BOOST"),
    ("Southwest Adds 11 Nonstop Routes as Alaska Cuts 7 LAX Routes", "Breeze Airways Launches 31 New Nonstop Routes: See Full List", "NEW_ROUTE"),
    ("Riyadh Air Outlines Regional Expansion as Saudia Shifts Departure Capacity to Secondary Saudi Hubs", "Riyadh Air Dec 2026 Gassim Operations", "FREQ_BOOST"),
    # Delays
    ("Singapore Airlines Postpones Dubai Service Resumption to May 2027", "SIA Moves Dubai Service Resumption to early-May 2027", "DELAY"),
    ("Sun d’Or Delays Tel Aviv – Marrakech Route Resumption to December 2026", None, "DELAY"),
    # Reductions are not growth
    ("Hainan Airlines Extends Europe Reductions into Dec 2026", None, "REDUCTION"),
    ("Rwandair Extends Brussels / Paris Service Reductions into Jan 2027", None, "REDUCTION"),
    ("Hainan Airlines Extends Shenzhen – Cairo Cancellations to Dec 2026", None, "SUSPENSION"),
    ("Turkish Airlines Extends Havana Flight Suspension Through October 2027", None, "SUSPENSION"),
    # The same service for longer, or on another path, is a schedule change
    ("IndiGo Extends Daily Amsterdam Service to late-Jan 2027", None, "SCHEDULE_CHANGE"),
    ("Air Tanzania Modifies 2Q27 Moscow Route Structure via Zanzibar", "Air Tanzania 2Q27 Moscow Routing Changes", "SCHEDULE_CHANGE"),
    ("Air Canada Shifts Vancouver–Bangkok to Winter Seasonal Service for 2027", "Air Canada Suspends Vancouver – Bangkok Route in NS27", "SCHEDULE_CHANGE"),
    ("Alaska Airlines Realigns Hawaii Network With New Long-Haul Routes and Strategic Cuts", None, "SCHEDULE_CHANGE"),
    ("China Eastern Extends Amsterdam Service Increase to late-March 2027", None, "FREQ_BOOST"),
    # Another aircraft on a route that exists
    ("Emirates Adds A350 Durban Flights From Mar 2027", None, "GAUGE_CHANGE"),
    ("American Airlines Removes Boeing 787 From 8 Long-Haul Routes", "American Airlines Cancels 8 Long-Haul Nonstop Boeing 787 Routes", "GAUGE_CHANGE"),
    ("Air France Plans to Conclude A330-200 Service in early-March 2027", None, "GAUGE_CHANGE"),
    ("Air India Extends A350-1000 Schedule to early-Jan 2027", None, "GAUGE_CHANGE"),
    ("LATAM Airlines Launches First Embraer E195-E2 Commercial Operations", "Air China 2Q27 Beijing Daxing – Milan Service Reductions", "GAUGE_CHANGE"),
    # A new route sold with a codeshare is still a new route
    ("Condor Launches Daily Berlin-Abu Dhabi Flights with Etihad Codeshare", None, "NEW_ROUTE"),
    ("Eurowings Adds Four New Routes for Summer 2027 and Expands SunExpress Codeshare", None, "NEW_ROUTE"),
    ("WestJet to Launch Codeshare Partnership with Qatar Airways in November 2026", None, "CODESHARE"),
    ("Alaska Airlines and Icelandair Upgrade Six European Routes to Two-Way Codeshare", None, "CODESHARE"),
    # The first verb decides
    ("American Adds New Routes, Drops Others in Reshuffle at LAX", None, "NEW_ROUTE"),
    ("Smartwings Expands Prague Network With Four New Routes and Resumes Dubai", None, "NEW_ROUTE"),
    ("Qantas Trims Network with Cancellation of Five Routes Including Melbourne to Honolulu", None, "SUSPENSION"),
    # Already right, must stay right
    ("Air Canada to Resume Nonstop Vancouver–Guangzhou Service in May 2027", "Air Canada Launches This New 13-Hour Nonstop Route", "RESUMPTION"),
    ("Air Algerie Schedules Algiers-Bamako Route Resumption for Northern Summer 2027", None, "RESUMPTION"),
    ("Etihad Airways Expands North American Network", "Etihad Launches New Route to North America", "NEW_ROUTE"),
    ("Cathay Pacific NS27 Toronto Service Increases", None, "FREQ_BOOST"),
    ("Turkish Airlines NW27 Tokyo Preliminary Aircraft Changes", None, "GAUGE_CHANGE"),
    ("Delta Air Lines Trims 19 Winter Nonstop Routes While Maintaining Global Scale", None, "SUSPENSION"),
])
def test_label_follows_the_headline(headline, source_title, action):
    assert card(headline, source_title)["action"] == action


@pytest.mark.parametrize("headline", [
    "Air France and KLM Fined $425,000 for Overflying Iraq on Delta Codeshares",
    "British Airways Evaluates Expansion to Secondary US Cities",
    "American Discontinues 102-seater A321 First Class Booking in NS27",
    "London to Sydney Nonstop: When Qantas Flights Will Finally Start",
])
def test_fines_ideas_and_explainers_are_not_route_moves(headline):
    assert card(headline) is None


def test_ending_verb_is_not_part_of_the_city():
    move = card("IndiGo Discontinues Kolkata – Guangzhou in mid-Nov 2026")
    assert (move["action"], move["route_pair"]) == ("SUSPENSION", "Kolkata – Guangzhou")


def test_every_card_is_counted_under_the_filter_that_shows_it(launch_chromium):
    playwright = pytest.importorskip("playwright.sync_api")
    headlines = ["Hainan Airlines Extends Europe Reductions into Dec 2026", "Singapore Airlines Postpones Dubai Service Resumption to May 2027",
                 "Air Transat Cancels Toronto – Berlin Service in NS27", "IndiGo Extends Daily Amsterdam Service to late-Jan 2027",
                 "Cathay Pacific NS27 Toronto Service Increases", "JSX Adds New Route From NY", "Qatar Airways Expands Air Serbia Codeshare in NW26"]
    radar = _route_intel.build_route_radar([{"story_id": str(n), "headline": h, "original_source": {"title": h, "source_name": "AeroRoutes"}} for n, h in enumerate(headlines)])
    assert radar["total_moves"] == len(headlines)

    def serve(route):
        path = urlsplit(route.request.url).path
        if path == "/api/briefing":
            return route.fulfill(body=json.dumps({"date": "2027-01-01", "stories": [], "route_radar": radar}), content_type="application/json")
        asset = PUBLIC / ("index.html" if path == "/" else path.lstrip("/"))
        return route.fulfill(path=asset) if asset.is_file() else route.abort()

    with playwright.sync_playwright() as driver:
        page = launch_chromium(driver).new_page(service_workers="block")
        page.set_default_timeout(6000)
        page.route("**/*", serve)
        page.goto("https://reader.test/")
        page.click('.page-nav [data-page="routes"]')
        shown = {}
        for name in page.eval_on_selector_all("[data-route-filter]", "list => list.map(b => b.dataset.routeFilter)"):
            chip = page.locator(f'[data-route-filter="{name}"]')
            count = int(chip.locator("span").text_content())
            chip.click()
            assert page.locator(".route-card").count() == count, name
            shown[name] = page.eval_on_selector_all(".route-act-pill", "list => list.map(p => p.textContent)")
        assert shown["SUSPENSION"] == ["Capacity down", "Delayed", "Suspended"]
        assert shown["CAPACITY"] == ["Schedule change", "Capacity up"]
        by_group = shown["NEW"] + shown["CAPACITY"] + shown["SUSPENSION"] + shown["CODESHARE"]
        assert sorted(by_group) == sorted(shown["All"])
