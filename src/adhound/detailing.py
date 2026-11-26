"""adhound detail: add full ad text and image URLs (and, from a site's own detail, facts).

A card whose detail raises (its fetch failed, or its site file failed loud on a page it does not
know) comes back with `not_read` ("<error class>: <message>") instead; the other cards go on.
KeyboardInterrupt, SystemExit and ImportError still stop everything, a card with no url is an error, and so does a site file that cannot be loaded.
"""

import re
from collections.abc import Iterable, Iterator
from pathlib import Path

from adhound import siteload
from adhound.fetching import Fetch

_IMAGE_LINE = re.compile(r"\[image: (.+)\]")


def default_detail(card: dict, fetch: Fetch) -> dict:
    """Fetch card["url"], take adhound.pages.generic_scope, set text, and set
    images to the URLs of the text's image lines, in order, without repeats."""
    from bs4 import BeautifulSoup

    from adhound import pages

    soup = BeautifulSoup(fetch(card["url"]), "html.parser")
    body = pages.text(pages.generic_scope(soup), card["url"])
    images = []
    for line in body.split("\n"):
        m = _IMAGE_LINE.fullmatch(line)
        if m and m[1] not in images:
            images.append(m[1])
    return dict(card, text=body, images=images)


def _detail(module, card: dict, fetch: Fetch) -> dict:
    if hasattr(module, "detail"):
        return module.detail(card, fetch)
    return default_detail(card, fetch)


def detail_card(card: dict, fetch: Fetch, folders: Iterable[Path] = ()) -> dict:
    """The card with its detail added by its site's detail, else the default detail; raises what they raise."""
    return _detail(siteload.load(card["site"], folders), card, fetch)


def detail_cards(cards: Iterable[dict], fetch: Fetch, folders: Iterable[Path] = ()) -> Iterator[dict]:
    """Every card detailed, in input order; a card whose detail raises gets `not_read` instead."""
    folders = list(folders)
    for card in cards:
        module = siteload.load(card["site"], folders)
        if "url" not in card:  # malformed input, not an unreadable ad: the CLI says "missing 'url'"
            raise KeyError("url")
        card = {k: v for k, v in card.items() if k != "not_read"}  # a card read again is judged on this read
        try:
            yield _detail(module, card, fetch)
        except ImportError:  # a missing extra is not one bad ad: the CLI's hint is reached
            raise
        except Exception as e:  # one unreadable ad fails only its card; interrupts propagate
            yield {**card, "not_read": f"{type(e).__name__}: {e}"}
