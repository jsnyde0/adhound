"""adhound report: cards in, one Markdown report out: each card's verdict (when judged) and full text."""

import re
from collections.abc import Iterable


def _fenced(text: str) -> list[str]:
    """The text in a fenced block, so its own '#' lines stay text, not report headings."""
    fence = "`" * max(3, 1 + max((len(m) for m in re.findall(r"`+", text)), default=0))
    return [fence + "text", text, fence]


NOT_JUDGED = "NOT JUDGED: the model's reply did not fit the verdict schema; the card is not stored as seen and is judged again on the next run."

NOT_READ = "NOT READ: the ad's detail page could not be read (error shown); the card is not judged, not stored as seen, and is read again on the next run."

_MARK = {"met": "yes", "unmet": "NO", "unknown": "?"}


def _verdict(answer: dict) -> list[str]:
    out = [f"**{answer.get('verdict', '?')}**: {answer.get('summary', '')}", ""]
    for m in answer.get("musts") or []:
        out.append(f"- [{_MARK.get(m.get('status'), m.get('status'))}] {m.get('must')}: {m.get('evidence')}")
    for label, key in (("Red flags", "red_flags"), ("Questions", "questions")):
        items = answer.get(key) or []
        if items:
            out += ["", f"{label}:", *(f"- {i}" for i in items)]
    if answer.get("price_view"):
        out += ["", f"Price: {answer['price_view']}"]
    return out + [""]


def report(cards: Iterable[dict], title: str = "adhound report") -> str:
    cards = list(cards)
    new = sum(1 for c in cards if c.get("change") == "new")
    changed = sum(1 for c in cards if c.get("change") == "changed")
    out = [f"# {title}", "", f"{len(cards)} listings ({new} new, {changed} changed)"]
    verdicts = [c["answer"].get("verdict") for c in cards if isinstance(c.get("answer"), dict) and not c.get("not_read")]
    missed = sum(1 for c in cards if c.get("not_judged"))
    unread = sum(1 for c in cards if c.get("not_read"))
    if verdicts or missed or unread:
        counts = [f"{verdicts.count(v)} {v}" for v in ("match", "maybe", "reject")]
        counts += [f"{n} {what}" for n, what in ((missed, "not judged"), (unread, "not read")) if n]
        out.append(", ".join(counts))
    if missed:
        out.append(NOT_JUDGED)
    if unread:
        out.append(NOT_READ)
    out.append("")
    for card in cards:
        answer = card.get("answer") if isinstance(card.get("answer"), dict) and not card.get("not_read") else None
        tag = f"[{answer.get('verdict')}] " if answer else ""
        if card.get("not_judged"):
            tag = f"[NOT JUDGED: {card['not_judged'].split(':')[0]}] "
        if card.get("not_read"):
            tag = f"[NOT READ: {card['not_read'].split(':')[0]}] "
        out.append(f"## {tag}{card.get('title') or card.get('url')}")
        out.append("")
        line = [card["change"]] if card.get("change") else []
        line += [str(card[f]) for f in ("price", "place") if card.get(f) not in (None, "")]
        if line:
            out.append(" · ".join(line))
        for field, old in (card.get("prev") or {}).items():
            out.append(f"{field} was {old}")
        out.append(card["url"])
        if answer:
            out += ["", *_verdict(answer)]
        elif card.get("not_judged"):
            out += ["", f"Not judged: {card['not_judged']}"]
        elif card.get("not_read"):
            out += ["", f"Not read: {card['not_read']}"]
        out += ["", *_fenced(card.get("text") or "(no text)"), ""]
    return "\n".join(out)
