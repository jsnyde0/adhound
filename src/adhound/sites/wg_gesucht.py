"""WG-Gesucht (wg-gesucht.de): rooms and flats to rent. Paste a search URL from the browser.

Search cards are a[data-id] links; a paid partner card links through a tracking URL and
keeps the ad's own link in data-new_tab_url. An ad page shows its title in
h1.detailed-view-title, its facts in .section_panel panels named by their h2, its
description under #ad_description_text and its photos as [data-large] slider images.
Ad pages load without logging in. An empty search shows the active category chip
(a.wgg-chip-active) with a count of (0) and only partner sample ads, which carry no data-id.
"""

import copy
import re
import sys
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from adhound.pages import text

BASE = "https://www.wg-gesucht.de/"
_PANELS = ("Kosten", "Adresse", "WG-Details", "Angaben zum Objekt")
# Hidden tooltips, screen-only extras (online status, ad slots) and icon glyphs.
_DROP = ".hidden, .noprint, .mdi, .material-symbols-outlined, script"


def listings(source: dict, fetch):
    """The cards on the first page of the pasted search; none, with one note on stderr, when the
    active category chip counts (0)."""
    soup = BeautifulSoup(fetch(source["url"]), "html.parser")
    links = soup.select("a[data-id]")
    chip = soup.select_one("a.wgg-chip.wgg-chip-active")
    if chip is not None and re.search(r"\(0\)$", chip.get_text(" ", strip=True)):
        if links:
            raise ValueError(f"wg_gesucht: page says no results but has {len(links)} listing cards: {source['url']}")
        print(f"wg_gesucht: no results for this search: {source['url']}", file=sys.stderr)
        return
    if not links:
        raise ValueError(f"wg_gesucht: no listing cards on {source['url']}")
    for link in links:
        for icon in link.select(".material-symbols-outlined"):
            icon.decompose()
        title = link.select_one(".card-offer-title")
        price = link.select_one(".price-row .card-main-text")
        place = link.select_one(".card-offer-details-text")
        yield {
            "id": link["data-id"],
            "url": urljoin(BASE, link.get("data-new_tab_url") or link["href"]),
            "title": title.get_text(" ", strip=True) if title else link.get("aria-label", ""),
            "price": price.get_text(" ", strip=True) if price else "",
            "place": " ".join(place.stripped_strings) if place else "",
        }


def detail(card: dict, fetch) -> dict:
    """The card with the ad's text (title, key facts, costs, address, availability,
    description, flat details) and its photos."""
    soup = BeautifulSoup(fetch(card["url"]), "html.parser")
    title = soup.select_one("h1.detailed-view-title")
    if title is None:
        raise ValueError(f"wg_gesucht: ad page lacks its title: {card['url']}")
    images = []
    for img in soup.select("img[data-large]"):
        if img["data-large"] not in images:
            images.append(img["data-large"])
    blocks = [([title, soup.select_one(".section_footer_dark")], True), *_panels(soup)]
    if not any(pair for parts, pair in blocks[1:]):
        raise ValueError(f"wg_gesucht: ad page has none of the fact panels {_PANELS}: {card['url']}")
    # Label pairing applies to the facts only; description lines are prose.
    texts = []
    for parts, pair in blocks:
        ad = soup.new_tag("div")
        for part in parts:
            if part is not None:
                ad.append(copy.copy(part))
        for node in ad.select(_DROP):
            node.decompose()
        for node in ad.select("img"):
            node.decompose()
        for link in ad.select("a.campaign_click"):
            row = link.find_parent(class_="row")
            if row is not None:
                row.decompose()
        body = text(ad, card["url"])
        texts.append(_pair_labels(body) if pair else body)
    return dict(card, text="\n".join(t for t in texts if t), images=images)


def _heading(tag) -> str:
    """A heading's own text, without icon spans or other child elements."""
    return " ".join("".join(tag.find_all(string=True, recursive=False)).split())


def _panels(soup):
    """Page-ordered (parts, pair) blocks: pair is True for a kept fact panel, False for
    the description, whose texts are each preceded by the heading of the tab that targets
    them (div.section_panel_tab[data-text="#freitext_N"], outside the panels); a text
    without a tab gets no heading."""
    tabs = {}
    for tab in soup.select(".section_panel_tab[data-text]"):
        h2 = tab.find("h2")
        if h2 is not None:
            tabs[tab["data-text"].lstrip("#")] = h2.get_text(" ", strip=True)
    for panel in soup.select(".section_panel"):
        heading = panel.find("h2")
        if heading is not None and _heading(heading) in _PANELS:
            yield [panel], True
        elif panel.select_one("#ad_description_text"):
            parts = []
            for block in panel.select("#ad_description_text .section_freetext"):
                if block.get("id") in tabs:
                    tab = soup.new_tag("h2")
                    tab.string = tabs[block["id"]]
                    parts.append(tab)
                parts.append(block)
            yield parts, False


def _pair_labels(body: str) -> str:
    """Join each 'Label:' line with the value line after it: 'Miete: 400€'; a label
    followed by another label has no value and stays alone."""
    out = []
    for line in body.split("\n"):
        if out and out[-1].endswith(":") and not out[-1].startswith("#") and not line.endswith(":"):
            out[-1] = f"{out[-1].removesuffix(':').rstrip()}: {line}"
        else:
            out.append(line)
    return "\n".join(out)
