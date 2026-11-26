"""Apple refurbished store: paste a refurbished category page (e.g. .../shop/refurbished/mac).

List only. The page carries its whole grid as JSON in `window.REFURB_GRID_BOOTSTRAP`; each
tile is one product. The tile's dimensions (memory, storage, screen, year) go into the card
title, since the store shows no ad text of its own. With no detail here, `adhound detail`
fetches the product page and takes the default detail.

The page carries the whole category; filters in the URL apply in the browser only. A category
with nothing in stock carries the bootstrap with "tiles" and "products" both null.
"""

import json
import sys
from urllib.parse import urljoin

_MARK = "window.REFURB_GRID_BOOTSTRAP"
# (dimension key, how the title names it); a tile shows only the dimensions it has.
# Values read like "16gb", "13inch", "10_9inch" (shown as 10.9inch).
_DIMENSIONS = (
    ("tsMemorySize", "{} memory"),
    ("dimensionCapacity", "{} storage"),
    ("dimensionScreensize", "{}"),
    ("dimensionRelYear", "{}"),
)


def listings(source: dict, fetch):
    """One card per tile of the pasted refurbished page; none, with one note on stderr, when the
    category has nothing in stock."""
    page = fetch(source["url"])
    at = page.find(_MARK)
    if at < 0:
        raise ValueError(f"apple_refurb: no REFURB_GRID_BOOTSTRAP on {source['url']}")
    data, _ = json.JSONDecoder().raw_decode(page[page.index("{", at) :])
    if "tiles" in data and "products" in data and data["tiles"] is None and data["products"] is None:
        print(f"apple_refurb: no results for this search: {source['url']}", file=sys.stderr)
        return
    tiles = data.get("tiles") or []
    if not tiles:
        raise ValueError(f"apple_refurb: no tiles in REFURB_GRID_BOOTSTRAP on {source['url']}")
    for tile in tiles:
        dims = tile.get("filters", {}).get("dimensions", {})
        shown = [label.format(dims[k].replace("_", ".")) for k, label in _DIMENSIONS if dims.get(k)]
        price = float(tile["price"]["currentPrice"]["raw_amount"])
        yield {
            "id": tile["omnitureModel"]["partNumber"],
            "url": urljoin(source["url"], tile["productDetailsUrl"].split("?")[0]),
            "title": f"{tile['title']} ({', '.join(shown)})" if shown else tile["title"],
            "price": int(price) if price.is_integer() else price,
        }
