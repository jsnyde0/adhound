"""adhound judge: ask with the judge prompt, a goal file and the verdict schema; one card at a time.

Each judged card gains `answer` (the verdict) and `judged_by` (the model that gave it). A card's
change and prev go in the prompt, so a price drop on a seen listing is judged as one.
"""

import datetime as dt
import json
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor

from adhound.asking import Attempt, Command, Endpoint, Misfit, Retry, ask

VERDICT_SCHEMA = {
    "title": "Verdict",
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["match", "maybe", "reject"]},
        "summary": {"type": "string"},
        "musts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "must": {"type": "string"},
                    "status": {"type": "string", "enum": ["met", "unmet", "unknown"]},
                    "evidence": {"type": "string"},
                },
                "required": ["must", "status", "evidence"],
                "additionalProperties": False,
            },
        },
        "red_flags": {"type": "array", "items": {"type": "string"}},
        "price_view": {"type": "string"},
        "questions": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["verdict", "summary", "musts", "red_flags", "price_view", "questions"],
    "additionalProperties": False,
}

PROMPT = """You judge one listing against a buyer's goal file. Today is {today}.
Use only what the listing says. A must the listing does not settle is "unknown", never "met".
Compare numbers and versions as the goal means them: "X or newer", "at least", "at most".
"musts" holds one entry per must of the goal file, never none.
Quote the listing words you rely on as evidence. Verdict: "reject" if any must is unmet,
"match" if every must is met and no red flag fires, otherwise "maybe".
"red_flags" are the goal's red flags that the listing shows, in your words.
"price_view" says how the price compares with the goal's fair price, in one sentence.
"questions" are what the buyer should ask the seller to settle the unknowns.

# Goal file
{goal}

# Listing
{listing}
"""

TEXT_LIMIT = 12000  # characters of ad text sent; the spike's packets fit well inside this
WORKERS = 4  # cards judged at once; the model call is the slow part, not the site


def listing_text(card: dict) -> str:
    """The card as the judge reads it: card fields, what changed, then the ad's facts and text."""
    lines = [f"Title: {card.get('title') or '(none)'}", f"URL: {card.get('url')}"]
    for field in ("price", "place"):
        if card.get(field) not in (None, ""):
            lines.append(f"{field.capitalize()}: {card[field]}")
    change = card.get("change")
    if change == "new":
        lines.append("Change: new listing")
    elif change:
        was = "; ".join(f"{k} was {v}" for k, v in (card.get("prev") or {}).items())
        lines.append(f"Change: seen before and changed ({change}){': ' + was if was else ''}")
    facts = card.get("facts")
    if facts:
        lines += ["", "## Facts", json.dumps(facts, ensure_ascii=False, indent=1)]
    text = card.get("text") or "(no ad text)"
    lines += ["", "## Ad text", text[:TEXT_LIMIT] + (" [cut]" if len(text) > TEXT_LIMIT else "")]
    return "\n".join(lines)


def prompt(card: dict, goal: str, today: dt.date | None = None) -> str:
    today = today or dt.datetime.now(dt.UTC).date()
    return PROMPT.format(goal=goal.strip(), listing=listing_text(card), today=today.isoformat())


def judge_card(
    card: dict,
    goal: str,
    backend: Endpoint | Command,
    photos: int = 0,
    retry: Retry = Retry(),
    timeout: float = 60.0,
    on_attempt: Callable[[Attempt], None] | None = None,
    today: dt.date | None = None,
) -> dict:
    """The card with `answer` and `judged_by` added; raises the AskError of a failed call.
    An answer that fits the schema but has an empty musts list carries no judgment and is a Misfit.
    `today` (default: the UTC date) goes in the prompt, so goals like "within three months" can be judged."""
    images = list(card.get("images") or [])[:photos]
    result = ask(prompt(card, goal, today), VERDICT_SCHEMA, backend=backend, images=images, retry=retry, timeout=timeout, on_attempt=on_attempt)
    if not result["answer"]["musts"]:  # the schema does not carry this rule (a strict provider may refuse array bounds), so it is checked here
        reason = "musts: the list is empty, so the answer judges nothing"
        raise Misfit(f"the model's reply did not fit Verdict: {reason}", reason=reason, raw=json.dumps(result["answer"], ensure_ascii=False))
    return {**card, "answer": result["answer"], "judged_by": result["model"]}


def judge_cards(cards: Iterable[dict], goal: str, backend: Endpoint | Command, **kw) -> Iterator[dict]:
    """Every card judged, in input order, up to WORKERS at once. The first failed call raises."""
    with ThreadPoolExecutor(WORKERS) as pool:
        yield from pool.map(lambda c: judge_card(c, goal, backend, **kw), cards)
