"""adhound diff: pass on only new or changed cards, against one state file per watch.

State: {"version": 1, "seen": {site:id: {price, title, first_seen, last_seen}}}. A card is
changed when its price or title differs from the state's; it then carries change="changed"
and prev={field: old value}. A new card carries change="new".
"""

import json
import os
import tempfile
from collections.abc import Iterable
from pathlib import Path

from adhound.records import key

FIELDS = ("price", "title")
VERSION = 1


def diff(cards: Iterable[dict], state: dict, today: str) -> tuple[list[dict], dict]:
    """The new or changed cards (each once), and the state after seeing all `cards`."""
    state = {k: dict(v) for k, v in state.items()}
    out, done = [], set()
    for card in cards:
        k = key(card)
        if k in done:
            continue
        done.add(k)
        seen = state.get(k)
        now = {f: card.get(f) for f in FIELDS}
        if seen is None:
            out.append(dict(card, change="new"))
            state[k] = dict(now, first_seen=today, last_seen=today)
            continue
        prev = {f: seen.get(f) for f in FIELDS if seen.get(f) != now[f]}
        if prev:
            out.append(dict(card, change="changed", prev=prev))
        state[k] = dict(seen, **now, last_seen=today)
    return out, state


def load_state(path: Path) -> dict:
    """The seen listings in the state file at `path`; {} when it does not exist yet."""
    try:
        data = json.loads(Path(path).read_text())
    except FileNotFoundError:
        return {}
    if data.get("version") != VERSION:
        raise ValueError(f"{path}: unknown state version {data.get('version')!r}")
    return data["seen"]


def save_state(path: Path, state: dict) -> None:
    """Write the state file atomically."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".state-", suffix=".json")
    with os.fdopen(fd, "w") as f:
        json.dump({"version": VERSION, "seen": state}, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)
