"""Record helpers: one JSON object per line, keyed site:id; unknown fields pass through.

Record fields (the line format may still change, see the README): site, id, url, title,
price, place, change, prev, text, facts, images, answer. site and url are required; id is
required for diff.
"""

import json
import re
import sys
from collections.abc import Iterable, Iterator
from typing import IO


def read(stream: IO[str] | None = None) -> Iterator[dict]:
    """The records on `stream` (default stdin), one JSON object per non-blank line."""
    for number, line in enumerate(stream if stream is not None else sys.stdin, 1):
        if not line.strip():
            continue
        record = json.loads(line)
        if not isinstance(record, dict):
            raise ValueError(f"line {number}: a record is a JSON object, got {type(record).__name__}")
        yield record


def write(records: Iterable[dict], stream: IO[str] | None = None) -> None:
    """Write `records` to `stream` (default stdout), one JSON object per line."""
    out = stream if stream is not None else sys.stdout
    for record in records:
        out.write(json.dumps(record, ensure_ascii=False) + "\n")
        out.flush()


def key(record: dict) -> str:
    """The record's identity across runs: site:id."""
    missing = [f for f in ("site", "id") if not record.get(f)]
    if missing:
        raise ValueError(f"record lacks {' and '.join(missing)}: {record.get('url', record)}")
    return f"{record['site']}:{record['id']}"


_NUMBER = re.compile(r"\d[\d.,]*")


def price_value(price) -> float | None:
    """The price as a number, or None when it holds none ("VB", "on request", missing).
    Numbers pass as they are; in text the first number counts, read the German/Belgian way
    when it is ambiguous: '1.200 €' and '1,200' are both 1200, '12,50' is 12.5."""
    if price is None or isinstance(price, bool):
        return None
    if isinstance(price, (int, float)):
        return float(price)
    match = _NUMBER.search(str(price))
    if not match:
        return None
    digits = match.group().rstrip(".,")
    # a separator followed by exactly three digits groups thousands; any other decimal
    parts = re.split(r"[.,]", digits)
    if len(parts) > 1 and all(len(p) == 3 for p in parts[1:]):
        return float("".join(parts))
    head, _, tail = digits.replace(",", ".").rpartition(".")
    return float(f"{head.replace('.', '')}.{tail}") if head else float(tail)
