"""adhound filter: drop cards by cheap rules before any ad page is fetched."""

from collections.abc import Iterable, Iterator

from adhound.records import price_value


def keep(card: dict, max_price: float | None = None, drop_words: Iterable[str] = ()) -> bool:
    """False when the card's price is above max_price, or its title or text holds one of
    drop_words (case-insensitive). A card whose price holds no number is kept."""
    price = price_value(card.get("price"))
    if max_price is not None and price is not None and price > max_price:
        return False
    haystack = f"{card.get('title') or ''}\n{card.get('text') or ''}".casefold()
    return not any(word.casefold() in haystack for word in drop_words)


def filter_cards(cards: Iterable[dict], max_price: float | None = None, drop_words: Iterable[str] = ()) -> Iterator[dict]:
    words = list(drop_words)
    return (card for card in cards if keep(card, max_price, words))
