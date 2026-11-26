"""Immoweb (immoweb.be): real estate. Paste a search URL from the browser.

Search cards are JSON in the :results attribute of the page's <iw-search> element. A search
with no results has :results '[]' and :result-count '0'; it yields no cards. A
listing's data is the JSON object after `window.classified =` on its page.
"""

import json
import sys

from bs4 import BeautifulSoup

BASE = "https://www.immoweb.be/en/classified/"
_MARK = "window.classified ="


def listings(source: dict, fetch):
    """The cards on the first page of the pasted search; none, with one note on stderr, when the
    page says the search has no results."""
    search = BeautifulSoup(fetch(source["url"]), "html.parser").find("iw-search")
    rows = json.loads(search[":results"]) if search is not None and search.get(":results") else []
    if not rows:
        if search is not None and search.get(":results") is not None and search.get(":result-count") == "0":
            print(f"immoweb: no results for this search: {source['url']}", file=sys.stderr)
            return
        raise ValueError(f"immoweb: no <iw-search> results on {source['url']}")
    for row in rows:
        prop = row.get("property") or {}
        loc = prop.get("location") or {}
        yield {
            "id": str(row["id"]),
            "url": f"{BASE}{row['id']}",
            "title": prop.get("title") or _kind(prop),
            "price": (row.get("price") or {}).get("mainValue"),
            "place": " ".join(str(loc[k]) for k in ("postalCode", "locality") if loc.get(k)),
        }


def _kind(prop: dict) -> str:
    words = [str(prop[k]).replace("_", " ").lower() for k in ("type", "subtype") if prop.get(k)]
    return " ".join(dict.fromkeys(words)).capitalize()


def _classified(page: str, url: str) -> dict:
    start = page.find(_MARK)
    if start < 0:
        raise ValueError(f"immoweb: listing page lacks {_MARK!r}: {url}")
    data, _ = json.JSONDecoder().raw_decode(page[start + len(_MARK) :].lstrip())
    return data


def _description(prop: dict) -> str:
    own = (prop.get("description") or "").strip()
    if own and own != "/":
        return own
    for alt in (prop.get("alternativeDescriptions") or {}).values():
        if alt and alt.strip() and alt.strip() != "/":
            return alt.strip()
    return ""


def detail(card: dict, fetch) -> dict:
    """The card with the listing's text, photos and facts."""
    data = _classified(fetch(card["url"]), card["url"])
    prop = data.get("property") or {}
    loc = prop.get("location") or {}
    price = data.get("price") or {}
    transaction = data.get("transaction") or {}
    street = " ".join(str(loc[k]) for k in ("street", "number") if loc.get(k))
    town = " ".join(str(loc[k]) for k in ("postalCode", "locality") if loc.get(k))
    summary = [_kind({"type": prop.get("type")})]
    if prop.get("bedroomCount") is not None:
        summary.append(f"{prop['bedroomCount']} bedrooms")
    if prop.get("netHabitableSurface") is not None:
        summary.append(f"{prop['netHabitableSurface']} m²")
    if transaction.get("certificate"):
        summary.append(f"EPC {transaction['certificate']}")
    lines = [
        f"# {prop.get('title') or _kind(prop)}",
        price.get("mainDisplayPrice") or "",
        ", ".join(p for p in (street, town) if p),
        " · ".join(s for s in summary if s),
        *_description(prop).splitlines(),
    ]
    images = []
    for picture in (data.get("media") or {}).get("pictures") or []:
        url = picture.get("largeUrl")
        if url and url not in images:
            images.append(url)
    facts = {
        "type": prop.get("type"),
        "subtype": prop.get("subtype"),
        "bedrooms": prop.get("bedroomCount"),
        "surface_m2": prop.get("netHabitableSurface"),
        "price": price.get("mainValue"),
        "costs": price.get("additionalValue"),
        "epc": transaction.get("certificate"),
        "postal_code": loc.get("postalCode"),
        "locality": loc.get("locality"),
    }
    body = "\n".join(" ".join(line.split()) for line in lines if line.strip())
    return dict(card, text=body, images=images, facts=facts)
