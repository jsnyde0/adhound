from pathlib import Path

import pytest

from adhound import listing
from adhound.sites import immoweb, kleinanzeigen

FIX = Path(__file__).parent / "fixtures"


def fixed(name):
    return lambda url, form=None: (FIX / name).read_text()


def test_kleinanzeigen_listings():
    cards = list(kleinanzeigen.listings({"url": "https://www.kleinanzeigen.de/s-x/k0"}, fixed("kleinanzeigen_search.html")))
    assert cards == [
        {"id": "1001", "url": "https://www.kleinanzeigen.de/s-anzeige/toy-steel-road-bike/1001-217-1", "title": "Toy steel road bike", "price": "350 € VB", "place": "12345 Toytown"},
        {"id": "1002", "url": "https://www.kleinanzeigen.de/s-anzeige/toy-wheel-set/1002-217-2", "title": "Toy wheel set", "price": "1.250 €", "place": "54321 Example City, Centre"},
        {"id": "1003", "url": "https://www.kleinanzeigen.de/s-anzeige/toy-frame/1003-217-3", "title": "Toy frame", "price": "VB", "place": "11111 Nowhere"},
    ]


def test_kleinanzeigen_search_without_cards_fails_loud():
    with pytest.raises(ValueError, match="no ad cards"):
        list(kleinanzeigen.listings({"url": "u"}, lambda url, form=None: "<html><body>captcha</body></html>"))


def test_kleinanzeigen_listings_drop_the_other_places_section():
    cards = list(kleinanzeigen.listings({"url": "u"}, fixed("kleinanzeigen_search_other_places.html")))
    assert [(c["id"], c["place"]) for c in cards] == [("1101", "12345 Toytown"), ("1102", "12346 Toytown, East")]


def test_kleinanzeigen_only_other_places_cards_fails_loud():
    html = (FIX / "kleinanzeigen_search_other_places.html").read_text()
    html = html[: html.index("<li>")] + html[html.index("</ul>") :]
    with pytest.raises(ValueError, match="kleinanzeigen: no ad cards"):
        list(kleinanzeigen.listings({"url": "u"}, lambda url, form=None: html))


def _empty_with_main_list():
    html = (FIX / "kleinanzeigen_search_empty_other_places.html").read_text()
    return html.replace('<div class="alternative', '<ul id="srchrslt-adtable"></ul>\n<div class="alternative', 1)


@pytest.mark.parametrize(
    "html",
    [
        (FIX / "kleinanzeigen_search_empty.html").read_text(),
        (FIX / "kleinanzeigen_search_empty_other_places.html").read_text(),
        _empty_with_main_list(),
    ],
    ids=["empty", "empty-other-places", "empty-main-list-other-places"],
)
def test_kleinanzeigen_empty_search_yields_no_cards_and_one_note(html, capsys):
    url = "https://www.kleinanzeigen.de/s-x/k0"
    assert list(kleinanzeigen.listings({"url": url}, lambda u, form=None: html)) == []
    assert capsys.readouterr().err == f"kleinanzeigen: no results for this search: {url}\n"


def test_kleinanzeigen_empty_marker_beside_main_list_cards_fails_loud():
    html = (FIX / "kleinanzeigen_search.html").read_text().replace("<body>", '<body><section id="saved-search-empty-result"></section>', 1)
    with pytest.raises(ValueError, match="kleinanzeigen: page says no results but its result list has 3 ad cards"):
        list(kleinanzeigen.listings({"url": "u"}, lambda url, form=None: html))


@pytest.mark.parametrize("name", ["kleinanzeigen_search.html", "kleinanzeigen_search_other_places.html"])
def test_kleinanzeigen_card_outside_a_known_list_fails_loud(name):
    html = (FIX / name).read_text().replace('<li><article', '<li><div id="srchrslt-topads"><article', 1)
    with pytest.raises(ValueError, match="kleinanzeigen: ad card 1[01]01 outside the result list"):
        list(kleinanzeigen.listings({"url": "u"}, lambda url, form=None: html))


def test_kleinanzeigen_detail():
    card = {"site": "kleinanzeigen", "id": "1001", "url": "https://www.kleinanzeigen.de/s-anzeige/x/1001"}
    got = kleinanzeigen.detail(card, fixed("kleinanzeigen_ad.html"))
    assert got["text"] == "# Toy steel road bike\n## 350 € VB\n12345 Toyland - Toytown\n- Art Herren\n- Zustand Gut\nSize 56.\nRidden twice.\nToy Seller Privater Nutzer Aktiv seit 01.02.2020\n## Seller\n- Commercial seller: no\n- Account active since: 01.02.2020\n- Rating: none"
    assert got["images"] == ["https://img.toy.test/a.jpg?rule=$_59.AUTO", "https://img.toy.test/b.jpg?rule=$_59.AUTO"]
    assert got["id"] == "1001" and "facts" not in got


def test_kleinanzeigen_detail_without_title_fails_loud():
    with pytest.raises(ValueError, match="kleinanzeigen"):
        kleinanzeigen.detail({"url": "u"}, lambda url, form=None: "<html><body>gone</body></html>")


def test_immoweb_listings():
    cards = list(immoweb.listings({"url": "https://www.immoweb.be/en/search/apartment/for-rent/x"}, fixed("immoweb_search.html")))
    assert cards == [
        {"id": "501", "url": "https://www.immoweb.be/en/classified/501", "title": "Toy flat near the park", "price": 850, "place": "9000 TOYCITY"},
        {"id": "502", "url": "https://www.immoweb.be/en/classified/502", "title": "Apartment duplex", "price": None, "place": "9050 TOYBURG"},
    ]


def test_immoweb_empty_search_yields_no_cards_and_one_note(capsys):
    url = "https://www.immoweb.be/en/search/apartment/for-rent/x"
    assert list(immoweb.listings({"url": url}, fixed("immoweb_search_empty.html"))) == []
    assert capsys.readouterr().err == f"immoweb: no results for this search: {url}\n"


@pytest.mark.parametrize(
    "html",
    ["<html><body>captcha</body></html>", "<iw-search :results='[]'></iw-search>", "<iw-search :results='[]' :result-count='4'></iw-search>"],
    ids=["no-iw-search", "empty-without-count", "empty-with-nonzero-count"],
)
def test_immoweb_search_without_cards_or_empty_marker_fails_loud(html):
    with pytest.raises(ValueError, match="immoweb: no <iw-search> results"):
        list(immoweb.listings({"url": "u"}, lambda url, form=None: html))


def test_immoweb_detail_takes_first_nonempty_alternative_description():
    got = immoweb.detail({"site": "immoweb", "id": "501", "url": "https://www.immoweb.be/en/classified/501"}, fixed("immoweb_ad.html"))
    assert got["text"] == "\n".join(
        [
            "# Toy flat near the park",
            "€850 (+ €50)",
            "Toystraat 1, 9000 TOYCITY",
            "Apartment · 2 bedrooms · 70 m² · EPC B",
            "Licht appartement.",
            "Twee kamers.",
        ]
    )
    assert got["images"] == ["https://img.toy.test/1.jpg", "https://img.toy.test/2.jpg"]
    assert got["facts"] == {"type": "APARTMENT", "subtype": "APARTMENT", "bedrooms": 2, "surface_m2": 70, "price": 850, "costs": 50, "epc": "B", "postal_code": "9000", "locality": "TOYCITY"}


def test_immoweb_detail_without_data_fails_loud():
    with pytest.raises(ValueError, match="immoweb"):
        immoweb.detail({"url": "u"}, lambda url, form=None: "<html></html>")


def test_list_part_sets_site_on_shipped_site_cards():
    (card, _) = listing.list_cards("immoweb", {"url": "x"}, fixed("immoweb_search.html"))
    assert card["site"] == "immoweb"
