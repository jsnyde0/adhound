"""adhound list: a search URL in, listing cards out (one per listing)."""

from collections.abc import Iterable, Iterator
from pathlib import Path

from adhound import siteload
from adhound.fetching import Fetch


def list_cards(site: str, source: dict, fetch: Fetch, folders: Iterable[Path] = ()) -> Iterator[dict]:
    """The cards the site file `site` lists for `source` (it reads source["url"]). Sets site on
    every card to the name the file was loaded by; a site file never sets it."""
    module = siteload.load(site, folders)
    for card in module.listings(source, fetch):
        if not card.get("url"):
            raise ValueError(f"{site}: a card lacks its url: {card}")
        card = dict(card)
        card["site"] = site
        yield card
