"""apple_refurb: list only, from the REFURB_GRID_BOOTSTRAP JSON of the refurbished store
page. Replayed on a synthetic fixture."""

import json
from pathlib import Path

import pytest

from adhound import listing, siteload
from adhound.sites import apple_refurb

FIX = Path(__file__).parent / "fixtures"
URL = "https://www.apple.com/de/shop/refurbished/mac"


def fixed(name):
    return lambda url, form=None: (FIX / name).read_text()


def test_listings_one_card_per_tile():
    cards = list(apple_refurb.listings({"url": URL}, fixed("apple_refurb_grid.html")))
    assert cards == [
        {
            "id": "TOY1D/A",
            "url": "https://www.apple.com/de/shop/product/toy1/a/refurbished-toy-laptop-13",
            "title": "Refurbished Toy Laptop 13 Zoll - Grau (16gb memory, 512gb storage, 13inch, 2024)",
            "price": 899,
        },
        {
            "id": "TOY2D/A",
            "url": "https://www.apple.com/de/shop/product/toy2/a/refurbished-toy-desktop",
            "title": "Refurbished Toy Desktop - Silber (1tb storage)",
            "price": 1249.5,
        },
    ]


def test_card_urls_follow_the_store_host_of_the_source():
    cards = list(apple_refurb.listings({"url": "https://store.toy.test/shop/refurbished/mac"}, fixed("apple_refurb_grid.html")))
    assert cards[0]["url"] == "https://store.toy.test/de/shop/product/toy1/a/refurbished-toy-laptop-13"


def test_page_without_bootstrap_fails_loud():
    with pytest.raises(ValueError, match="apple_refurb: no REFURB_GRID_BOOTSTRAP"):
        list(apple_refurb.listings({"url": URL}, lambda url, form=None: "<html><body>busy</body></html>"))


def test_bootstrap_without_tiles_fails_loud():
    page = '<script>window.REFURB_GRID_BOOTSTRAP = {"tiles": []};</script>'
    with pytest.raises(ValueError, match="apple_refurb: no tiles"):
        list(apple_refurb.listings({"url": URL}, lambda url, form=None: page))


def test_list_only_site_file():
    module = siteload.load("apple_refurb")
    assert not hasattr(module, "detail") and not hasattr(module, "detail_scope")


def test_list_part_names_the_site():
    (card, _) = listing.list_cards("apple_refurb", {"url": URL}, fixed("apple_refurb_grid.html"))
    assert card["site"] == "apple_refurb"


def test_screen_size_reads_with_a_decimal_point():
    tile = {"filters": {"dimensions": {"dimensionScreensize": "10_9inch"}}, "productDetailsUrl": "/p", "omnitureModel": {"partNumber": "T3"},
            "price": {"currentPrice": {"raw_amount": "1.00"}}, "title": "Toy tablet"}  # fmt: skip
    page = "<script>window.REFURB_GRID_BOOTSTRAP = " + json.dumps({"tiles": [tile]}) + ";</script>"
    (card,) = apple_refurb.listings({"url": URL}, lambda url, form=None: page)
    assert card["title"] == "Toy tablet (10.9inch)"


def test_empty_category_yields_no_cards_and_one_note(capsys):
    url = "https://www.apple.com/ie/shop/refurbished/toybox"
    assert list(apple_refurb.listings({"url": url}, fixed("apple_refurb_grid_empty.html"))) == []
    assert capsys.readouterr().err == f"apple_refurb: no results for this search: {url}\n"


@pytest.mark.parametrize(
    "grid",
    [{"tiles": None}, {"products": None}, {"tiles": None, "products": []}, {"tiles": [], "products": None}],
    ids=["no-products-key", "no-tiles-key", "products-empty-list", "tiles-empty-list"],
)
def test_bootstrap_without_tiles_or_empty_marker_fails_loud(grid):
    page = "<script>window.REFURB_GRID_BOOTSTRAP = " + json.dumps(grid) + ";</script>"
    with pytest.raises(ValueError, match="apple_refurb: no tiles"):
        list(apple_refurb.listings({"url": URL}, lambda url, form=None: page))
