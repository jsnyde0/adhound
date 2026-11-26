"""Kleinanzeigen (kleinanzeigen.de): classifieds. Paste a search URL from the browser.

Search cards are article[data-adid] elements (link in data-href), each in an li of
ul#srchrslt-adtable, the main result list. A thin search gets an appended section
("Weitere Ergebnisse in anderen Orten") whose cards sit in ul#srchrslt-adtable-altads, outside
the search area; those are dropped. A search with no results shows section
#saved-search-empty-result ("Es wurden leider keine Ergebnisse ..."), often above that appended
section and with no main list at all; it yields no cards. A page with neither cards nor that
section is of unknown shape (a captcha, a new layout) and raises. An ad's fields sit under
#viewad-title, #viewad-price, #viewad-locality, #viewad-details, #viewad-description-text
and #viewad-contact; its photos are the gallery's [data-ix] images. The seller facts sit
under #viewad-profile-box: the seller type, "Aktiv seit", the rating badges and
"N Anzeigen online" ("1 Anzeige online" for one). An unrated seller's box has no badges. The
page script also names the seller type as posterType.

The site serves two layouts with the same ids. The older one writes a badge as
a.userbadge-tag and a detail as "Art <span>value</span>"; the newer (utility classes) writes
a badge as span.truncate inside an inline-flex span and a detail as two adjacent spans.
In the newer one the profile box stacks rows beside the avatar: the name row (name, plus a
status pill such as SUPER), an optional star score with review count "4.8 (12)", the
badge row (div.flex-wrap.gap-xsmall), then seller type and "Aktiv seit". The older one marks
SUPER with #viewad-super-user-badge, which the page script fills (empty in fetched HTML).
"""

import copy
import re
import sys

from bs4 import BeautifulSoup

from adhound.pages import text

BASE = "https://www.kleinanzeigen.de"
_PRICE = re.compile(r"(?:[\d.]+ €(?: VB)?|VB|Zu verschenken)")
_PLACE = re.compile(r"\d{5} .+")
_SINCE = re.compile(r"Aktiv seit (\d{2}\.\d{2}\.\d{4})")
_ADS = re.compile(r"(\d+) Anzeigen? online")
# The seller's name row: old layout .userprofile-vip, new layout the first row beside the avatar.
_NAME_ROWS = ".userprofile-vip, #viewad-contact div.flex-1 > div:first-child"
_TEASER = '[id^="viewad-bizteaser"]'  # a commercial seller's company name and logo
_STATUS = ".userprofile-vip-superuser-badge, span.inline-flex > span.truncate"
_BADGES = ".profile-userbadges .userbadge-tag, div.flex-wrap.gap-xsmall span.inline-flex > span.truncate"
_REVIEWS = re.compile(r"(\d[.,]\d) \( ?(\d+) ?\)")
_BADGE_WORD = re.compile(r"zufriedenheit|freundlich|zuverlässig", re.IGNORECASE)
_POSTER = re.compile(r'posterType(?::\s*|&quot;:\[0,)(?:"|&quot;)(\w+)')
_MAIN_LIST, _OTHER_PLACES = "srchrslt-adtable", "srchrslt-adtable-altads"
_NO_RESULTS = "saved-search-empty-result"  # the section a search with no results shows
_FIELDS = ("viewad-title", "viewad-price", "viewad-locality", "viewad-details", "viewad-description-text", "viewad-contact")


def listings(source: dict, fetch):
    """The cards on the first page of the pasted search; none, with one note on stderr, when the
    page says the search has no results."""
    soup = BeautifulSoup(fetch(source["url"]), "html.parser")
    articles = []
    for article in soup.select("article[data-adid]"):
        item = article.parent
        where = item.parent.get("id") if item.name == "li" and item.parent else None
        if where not in (_MAIN_LIST, _OTHER_PLACES):
            raise ValueError(f"kleinanzeigen: ad card {article['data-adid']} outside the result list on {source['url']}")
        if where == _MAIN_LIST:
            articles.append(article)
    if soup.find(id=_NO_RESULTS) is not None:
        if articles:
            raise ValueError(f"kleinanzeigen: page says no results but its result list has {len(articles)} ad cards: {source['url']}")
        print(f"kleinanzeigen: no results for this search: {source['url']}", file=sys.stderr)
        return
    if not articles:
        raise ValueError(f"kleinanzeigen: no ad cards on {source['url']}")
    for article in articles:
        for node in article.find_all("script"):
            node.decompose()
        strings = list(article.stripped_strings)
        heading = article.find(["h2", "h3"])
        yield {
            "id": article["data-adid"],
            "url": BASE + article["data-href"],
            "title": heading.get_text(" ", strip=True) if heading else "",
            "price": next((s for s in strings if _PRICE.fullmatch(s)), ""),
            "place": next((s for s in strings if _PLACE.fullmatch(s)), ""),
        }


def seller_lines(soup: BeautifulSoup, page: str, url: str) -> list[str]:
    """The seller facts the ad page shows, one text line each: commercial or not, seller
    status (a pill such as SUPER beside the name, when shown), account age, rating badges
    ("none" for a seller box without badges), star score with review count (when shown), ads
    online. [] when the page has no seller box. Raises ValueError for a seller box in a shape
    this file does not know: one without "Aktiv seit", one whose status pill holds a badge
    word (the badge row sits where the name row should), or one whose badge zone (the box
    minus the seller's name row and company teaser) holds more badge words than the badges read
    from it. So an unread badge never prints as "none", and a name never trips the check."""
    box = soup.find(id="viewad-profile-box") or soup.find(id="viewad-contact")
    if box is None:
        return []
    words = " ".join(box.get_text(" ").split())
    zone = copy.copy(box)
    names = zone.select(_NAME_ROWS)
    status = [s for row in names for tag in row.select(_STATUS) if (s := " ".join(tag.get_text(" ").split()))]
    if any(_BADGE_WORD.search(s) for s in status):
        raise ValueError(f"kleinanzeigen: seller box has a rating badge in its status pill: {url}")
    for node in names + zone.select(_TEASER):
        node.decompose()
    zone_words = " ".join(zone.get_text(" ").split())
    lines = []
    if "Gewerblicher Nutzer" in words or "Privater Nutzer" in words:
        lines.append("Commercial seller: " + ("yes" if "Gewerblicher Nutzer" in words else "no"))
    elif poster := _POSTER.search(page):
        lines.append("Commercial seller: " + ("no" if poster[1] == "PRIVATE" else "yes"))
    if status:
        lines.append("Seller status: " + ", ".join(status))
    since = _SINCE.search(words)
    if since is None:
        raise ValueError(f"kleinanzeigen: seller box lacks 'Aktiv seit <date>': {url}")
    lines.append(f"Account active since: {since[1]}")
    badges = [b for tag in zone.select(_BADGES) if (b := " ".join(tag.get_text(" ").split()))]
    if len(_BADGE_WORD.findall(zone_words)) > len(_BADGE_WORD.findall(" ".join(badges))):
        raise ValueError(f"kleinanzeigen: seller box names a rating badge outside the known badge markup: {url}")
    lines.append("Rating: " + (", ".join(badges) or "none"))
    if reviews := _REVIEWS.search(zone_words):
        lines.append(f"Reviews: {reviews[1]} ({reviews[2]})")
    if ads := _ADS.search(words):
        lines.append(f"Ads online: {ads[1]}")
    return [f"- {line}" for line in lines]


def detail(card: dict, fetch) -> dict:
    """The card with the ad's text (title, price, place, details, description, seller box,
    then a "## Seller" block of the seller facts the page shows) and its gallery photos."""
    page = fetch(card["url"])
    soup = BeautifulSoup(page, "html.parser")
    if soup.find(id="viewad-title") is None:
        raise ValueError(f"kleinanzeigen: ad page lacks #viewad-title: {card['url']}")
    ad = soup.new_tag("div")
    for field in _FIELDS:
        node = soup.find(id=field)
        if node is not None:
            ad.append(copy.copy(node))
    for label in ad.select("#viewad-details li > span:first-child:not(:last-child)"):
        label.append(" ")  # the newer layout puts label and value in adjacent spans
    images = []
    for img in soup.select("[data-ix] img") or soup.select("#viewad-image"):
        src = img.get("src") or img.get("data-imgsrc") or ""
        if src and not src.startswith("data:") and src not in images:
            images.append(src)
    seller = seller_lines(soup, page, card["url"])
    body = text(ad, card["url"])
    return dict(card, text="\n".join([body, "## Seller", *seller]) if seller else body, images=images)
