"""A route card names the airline the headline is about and only city pairs the story really writes. Cases come from the archive."""
import pytest

from api import _route_intel


def card(headline, source_title=None, carriers=(), lead="", data_points=(), airports=(), **changes):
    story = {
        "story_id": "story-1", "headline": headline, "lead": lead, "data_points": list(data_points), "event_type": "route_network_change",
        "original_source": {"title": source_title or headline, "source_name": "AeroRoutes"},
        "entities": {"carriers": [{"name": name, "iata": iata, "slug": name.lower().replace(" ", "-")} for name, iata in carriers],
                     "airports": [{"name": name, "iata": iata} for name, iata in airports]}, **changes}
    return _route_intel.extract_route_move(story)


@pytest.mark.parametrize("title, pair", [
    ("flynas to Resume Abha – Addis Ababa in 1Q27", "Abha – Addis Ababa"),
    ("S7 Airlines Adds Irkutsk – Tashkent in NS27", "Irkutsk – Tashkent"),
    ("Starlux Increases Taipei – Phoenix Flights in NS27", "Taipei – Phoenix"),
    ("Air Arabia Resumes Sharjah–Kabul Airbus A320 Flights from Mid-January 2027", "Sharjah – Kabul"),
    ("Thai VietJet Air Adds Bangkok – Da Lat in 1Q27", "Bangkok – Da Lat"),
    ("Air Canada to Resume Nonstop Vancouver–Guangzhou Service in May 2027", "Vancouver – Guangzhou"),
    ("Royal Air Maroc Resumes Casablanca – Essaouira Route in NW26", "Casablanca – Essaouira"),
    ("United Airlines Extends Suspension of Newark–Dubai Nonstop Route", "Newark – Dubai"),
    ("Sunrise Airways to Resume Cap-Haitien – Boston Service", "Cap-Haitien – Boston"),
    ("Hainan Airlines Adds One-Way Beijing – Philadelphia in mid-Nov 2026", "Beijing – Philadelphia"),
    ("American Adds Miami – Barcelona (Venezuela) in 1Q27", "Miami – Barcelona (Venezuela)"),
    ("Chalair Adds Seo De Urgel – Palma de Mallorca Service in 1Q27", "Seo De Urgel – Palma de Mallorca"),
    ("Delta Resumes Boston – Reykjavík Service in NS27", "Boston – Reykjavík"),
    ("Syrian Airlines to Resume Damascus-Berlin Service in November 2026", "Damascus – Berlin"),
    ("Shandong Airlines Launches Daily Jinan–Xiamen–Hanoi Route in January 2027", "Jinan – Xiamen – Hanoi"),
    ("Kam Air to Launch Weekly Mazar-I-Sharif to Dubai Service in 1Q27", "Mazar-I-Sharif – Dubai"),
    ("Etihad Airways Launches First Nonstop Abu Dhabi to Calgary Route", "Abu Dhabi – Calgary"),
    ("avianca Resumes Barranquilla – New York From Feb 2027", "Barranquilla – New York"),
    ("Etihad Airways Launches Historic Abu Dhabi to Calgary Nonstop Flights", "Abu Dhabi – Calgary"),
    ("Hainan Airlines Resumes Beijing – Dar es Salaam in NS27", "Beijing – Dar es Salaam"),
    ("Air Tanzania Expands DAR–VKO–ZNZ–DAR Flights", "DAR – VKO – ZNZ"),
    ("Singapore Airlines Resumes SIN-DXB Service in NS27", "Singapore – Dubai (SIN–DXB)"),
    ("Delta Air Lines Restores Seasonal Nine-Hour Nonstop Route Linking Salt Lake City and Lima", "Salt Lake City – Lima"),
])
def test_city_pair_holds_only_the_cities(title, pair):
    assert card(title)["route_pair"] == pair


@pytest.mark.parametrize("title", [
    "Royal Brunei Resumes Shanghai Pu Dong Flights in April 2027 After Seven-Year Hiatus",
    "Alaska Airlines Adds 2 New Long-Haul Nonstop Routes",
    "Delta Air Lines Launches New Route from Hartsfield-Jackson Atlanta International",
    "Sunrise Airways Resumes Cap-Haitien Service",
    "Porter Airlines Adds Flights at Montréal–Trudeau International",
])
def test_hyphenated_words_are_not_routes(title):
    assert card(title)["route_pair"] == ""


def test_two_destinations_are_not_a_route_between_them():
    move = card("Turkish Airlines Expands EGYPTAIR Codeshare", lead="Turkish Airlines adds links to Hurghada and Sharm El-Sheikh.")
    assert move["route_pair"] == ""


def test_short_airline_name_in_the_source_title_is_the_same_airline():
    move = card("MIAT Mongolian Airlines Resumes Ulaanbaatar to Busan Service for Summer 2027", "MIAT Resumes Ulaanbaatar – Busan in NS27")
    assert (move["carrier"], move["route_pair"]) == ("MIAT Mongolian Airlines", "Ulaanbaatar – Busan")


def test_airports_that_are_only_mentioned_do_not_become_a_route():
    move = card("Aegean Airlines and Icelandair Launch Reciprocal Codeshare Partnership", airports=[("London Heathrow", "LHR"), ("Paris Charles de Gaulle", "CDG")])
    assert move["route_pair"] == "" and move["headline"].startswith("Aegean Airlines and Icelandair")


@pytest.mark.parametrize("headline, source_title, carriers, expected", [
    ("TransNusa Doubles Denpasar–Melbourne Frequency as Vueling Adds Seasonal Ibiza Routes", "TransNusa Expands Denpasar – Melbourne Flights in NS27", [("Vueling", "VY")], ("TransNusa", "")),
    ("Singapore Airlines Expands Strategic Codeshare Partnerships with Air China and Air India", "Air China / SIA Expands Codeshare Service From Dec 2026", [("Air China", "CA"), ("Singapore Airlines", "SQ")], ("Singapore Airlines", "SQ")),
    ("TAROM Expands KLM Codeshare to Four UK Destinations for NW26", "TAROM Adds KLM UK Codeshare in NW26", [("KLM", "KL")], ("TAROM", "")),
    ("United Adds New Routes", None, [], ("United Airlines", "UA")),
    ("Southwest Adds 11 Nonstop Routes as Alaska Cuts 7 LAX Routes", "Breeze Airways Launches 31 New Nonstop Routes: See Full List", [("Breeze Airways", "MX")], ("Southwest Airlines", "WN")),
])
def test_airline_is_the_subject_of_the_headline(headline, source_title, carriers, expected):
    move = card(headline, source_title, carriers)
    assert (move["carrier"], move["carrier_iata"]) == expected


def test_city_pair_of_another_airline_is_not_used():
    move = card("LATAM Airlines Launches First Embraer E195-E2 Commercial Operations", "Air China 2Q27 Beijing Daxing – Milan Service Reductions",
                [("Air China", "CA"), ("LATAM Airlines", "LA")], lead="LATAM Airlines added the jet. Air China will reduce Beijing Daxing – Milan flights.")
    assert move["carrier"] == "LATAM Airlines" and move["route_pair"] == ""


@pytest.mark.parametrize("headline", [
    "India to Gain New Nonstop Links to Taiwan and Philippines in December 2026",
    "Mexico Says Airlines Can Launch New Routes",
    "Sixty-Five Nations Sign Deals, Launch New Routes",
    "German Regional Start-up to Launch Six New Routes",
])
def test_countries_and_groups_are_not_airlines(headline):
    assert card(headline) is None


def test_possessive_country_is_not_part_of_the_airline():
    assert card("Moldova’s Polaris Airlines Expands New Routes to Germany")["carrier"] == "Polaris Airlines"


def test_route_named_after_another_airline_in_the_same_sentence_is_not_used():
    move = card("TAP Air Portugal and Air Transat Expand Long-Haul Networks",
                lead="TAP Air Portugal has launched new routes to the US, while Air Transat initiates Montreal–Istanbul flights.")
    assert (move["carrier"], move["route_pair"]) == ("TAP Air Portugal", "")


def test_continents_are_not_route_ends():
    assert card("Austrian Airlines Launches New Routes", lead="Austrian Airlines will launch services connecting Europe and Australia.")["route_pair"] == ""


def test_story_without_a_named_airline_gets_no_card():
    assert card("Airlines Launch 50 New International Routes in November 2026", "50 New Routes Launching In November 2026", [("Qatar Airways", "QR")]) is None


def test_airport_codes_are_added_only_when_they_belong_to_the_pair():
    title = "Air China Adds Beijing – Vientiane in 1Q27"
    assert card(title, data_points=["A321neo on PEK-VTE"])["route_pair"] == "Beijing – Vientiane (PEK–VTE)"
    assert card(title, data_points=["A350 on LHR-SIN"])["route_pair"] == "Beijing – Vientiane"


def test_card_without_a_route_shows_the_story_headline(launch_chromium):
    from pathlib import Path
    from urllib.parse import urlsplit
    playwright = pytest.importorskip("playwright.sync_api")
    public = Path(__file__).resolve().parent.parent / "public"

    def serve(route):
        asset = public / (urlsplit(route.request.url).path.lstrip("/") or "index.html")
        route.fulfill(path=asset) if asset.is_file() else route.abort()

    moves = [card("Breeze Airways Launches Nine New Nonstop Routes – <b>List</b>"), card("Airlink Adds Durban – Cape Town From late-1Q27")]
    with playwright.sync_playwright() as driver:
        page = launch_chromium(driver).new_page(service_workers="block")
        page.route("**/*", serve)
        page.goto("https://reader.test/")
        titles = page.evaluate("""moves => { state.data = { route_radar: { total_moves: 2, counts: {}, moves } }; state.page = "routes"; renderRoutesPage();
            return [...document.querySelectorAll(".route-pair-title")].map(t => [t.textContent, t.classList.contains("is-leg")]); }""", moves)
        assert titles == [["Breeze Airways Launches Nine New Nonstop Routes – <b>List</b>", False], ["Durban – Cape Town", True]]
