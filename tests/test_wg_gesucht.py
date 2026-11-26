from pathlib import Path

import pytest

from adhound import listing
from adhound.sites import wg_gesucht

FIX = Path(__file__).parent / "fixtures"


def fixed(name):
    return lambda url, form=None: (FIX / name).read_text()


def test_wg_gesucht_listings():
    cards = list(wg_gesucht.listings({"url": "https://www.wg-gesucht.de/wg-zimmer-in-Toytown.99.0.1.0.html"}, fixed("wg_gesucht_search.html")))
    assert cards == [
        {"id": "2001", "url": "https://www.wg-gesucht.de/wg-zimmer-in-Toytown-Mitte.2001.html", "title": "Toy room near the park", "price": "450 €", "place": "2er WG Toytown Mitte Toystraße 1"},
        {"id": "2002", "url": "https://www.wg-gesucht.de/wg-zimmer-in-Toytown-Nord.2002.html", "title": "Bright room, 3er WG", "price": "1.050 €", "place": "3er WG Toytown Nord"},
        {"id": "2003", "url": "https://www.wg-gesucht.de/wg-zimmer-in-Toytown-Sued.2003.html", "title": "Partner room", "price": "500 €", "place": "Toytown Süd"},
    ]


def test_wg_gesucht_search_without_cards_fails_loud():
    with pytest.raises(ValueError, match="no listing cards"):
        list(wg_gesucht.listings({"url": "u"}, lambda url, form=None: "<html><body>Bitte bestätigen Sie, dass Sie kein Roboter sind</body></html>"))


def test_wg_gesucht_detail():
    card = {"site": "wg_gesucht", "id": "2001", "url": "https://www.wg-gesucht.de/wg-zimmer-in-Toytown-Mitte.2001.html"}
    got = wg_gesucht.detail(card, fixed("wg_gesucht_ad.html"))
    assert got["text"] == "\n".join(
        [
            "# Toy room near the park",
            "Zimmergröße: 14m²",
            "Gesamtmiete: 450€",
            "## Kosten",
            "Miete: 400€",
            "Nebenkosten: 50€",
            "Kaution: 900€",
            "## Adresse",
            "Toystraße 1",
            "12345 Toytown Mitte",
            "## Verfügbarkeit",
            "frei ab: 01.01.2027",
            "## Zimmer",
            "A toy room.",
            "Furnished.",
            "## Lage",
            "Close to the toy station.",
            "## WG-Details",
            "### Die WG:",
            "- 14m² Zimmer in 2er WG",
            "- Sprache/n: Deutsch, Englisch",
            "## Angaben zum Objekt",
            "WLAN",
            "Balkon",
        ]
    )
    assert got["images"] == ["https://img.toy.test/1.large.jpg", "https://img.toy.test/2.large.jpg"]
    assert got["id"] == "2001" and "facts" not in got


def test_wg_gesucht_detail_without_title_fails_loud():
    with pytest.raises(ValueError, match="wg_gesucht"):
        wg_gesucht.detail({"url": "u"}, lambda url, form=None: "<html><body>captcha</body></html>")


def test_list_part_sets_site_on_wg_gesucht_cards():
    (card, *_) = listing.list_cards("wg_gesucht", {"url": "x"}, fixed("wg_gesucht_search.html"))
    assert card["site"] == "wg_gesucht"


def page(*parts):
    return '<html><body><h1 class="detailed-view-title">Toy</h1>' + "".join(parts) + "</body></html>"


def row(label, value=""):
    return f'<div class="row"><div><span class="section_panel_detail">{label}</span></div><div><span class="section_panel_value">{value}</span></div></div>'


def panel(name, body):
    return f'<div class="section_panel"><h2 class="section_panel_title">{name}</h2>{body}</div>'


def toy_text(html):
    return wg_gesucht.detail({"url": "https://www.wg-gesucht.de/x.1.html"}, lambda url, form=None: html)["text"]


def test_wg_gesucht_heading_with_icon_span_still_matches():
    html = (FIX / "wg_gesucht_ad.html").read_text().replace(
        '<h2 class="section_panel_title">Kosten</h2>', '<h2 class="section_panel_title"><span class="mdi">euro</span> Kosten</h2>'
    )
    assert "## Kosten\nMiete: 400€" in wg_gesucht.detail({"url": "u"}, lambda url, form=None: html)["text"]


def test_wg_gesucht_without_a_known_fact_panel_fails_loud():
    with pytest.raises(ValueError, match="wg_gesucht"):
        toy_text(page(panel("Preise", row("Miete:", "400€"))))


def test_wg_gesucht_empty_value_does_not_swallow_next_label():
    got = toy_text(page(panel("Kosten", row("Kaution:") + row("Ablösevereinbarung:", "n.a."))))
    assert got.split("\n")[-2:] == ["Kaution:", "Ablösevereinbarung: n.a."]


def test_wg_gesucht_description_lines_ending_in_colon_stay_separate():
    desc = '<div class="section_panel"><div id="ad_description_text"><div class="section_freetext" id="freitext_0"><p>Wir suchen:<br/>Eine Person.</p></div></div></div>'
    got = toy_text(page(panel("Kosten", row("Miete:", "400€")), desc))
    assert got.split("\n")[-2:] == ["Wir suchen:", "Eine Person."]


def test_wg_gesucht_fewer_tabs_than_blocks_pairs_by_target_not_position():
    desc = (
        '<div class="section_panel_tabs"><div class="section_panel_tab" data-text="#freitext_1"><h2>Lage</h2></div></div>'
        '<div class="section_panel"><div id="ad_description_text">'
        '<div class="section_freetext" id="freitext_0"><p>The room.</p></div>'
        '<div class="section_freetext" id="freitext_1"><p>The area.</p></div></div></div>'
    )
    got = toy_text(page(panel("Kosten", row("Miete:", "400€")), desc))
    assert got.split("\n")[-3:] == ["The room.", "## Lage", "The area."]


def test_wg_gesucht_empty_search_yields_no_cards_and_one_note(capsys):
    url = "https://www.wg-gesucht.de/wg-zimmer-in-Toytown.99.0.1.0.html?sMin=300"
    assert list(wg_gesucht.listings({"url": url}, fixed("wg_gesucht_search_empty.html"))) == []
    assert capsys.readouterr().err == f"wg_gesucht: no results for this search: {url}\n"


@pytest.mark.parametrize(
    "chip",
    ['<a class="wgg-chip">WG-Zimmer (0)</a>', '<a class="wgg-chip wgg-chip-active">WG-Zimmer (3)</a>', '<a class="wgg-chip wgg-chip-active">WG-Zimmer</a>'],
    ids=["zero-on-inactive-chip", "nonzero-active-chip", "active-chip-without-count"],
)
def test_wg_gesucht_search_without_cards_or_empty_marker_fails_loud(chip):
    html = f'<html><body><div class="wgg-chip-group">{chip}</div></body></html>'
    with pytest.raises(ValueError, match="no listing cards"):
        list(wg_gesucht.listings({"url": "u"}, lambda url, form=None: html))


def test_wg_gesucht_empty_marker_beside_cards_fails_loud():
    html = (FIX / "wg_gesucht_search.html").read_text().replace("<body>", '<body><a class="wgg-chip wgg-chip-active">WG-Zimmer (0)</a>', 1)
    with pytest.raises(ValueError, match="says no results but"):
        list(wg_gesucht.listings({"url": "u"}, lambda url, form=None: html))
