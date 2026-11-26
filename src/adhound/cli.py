"""adhound: one command, small parts chained by JSON lines (one listing per line)."""

import argparse
import datetime as dt
import json
import os
import shlex
import sys
from pathlib import Path

from adhound import records
from adhound.asking import AskError, Attempt


def _list(a):
    from adhound import listing, siteload
    from adhound.fetching import session_fetch

    records.write(listing.list_cards(a.site, {"url": a.url}, session_fetch(), siteload.default_folders(a.sites)))


def _filter(a):
    from adhound import filtering

    records.write(filtering.filter_cards(records.read(), a.max_price, a.drop_word))


def _diff(a):
    from adhound import diffing

    out, state = diffing.diff(records.read(), diffing.load_state(a.state), today=dt.datetime.now(dt.UTC).date().isoformat())
    records.write(out)
    if not a.dry_run:
        diffing.save_state(a.state, state)


def _detail(a):
    from adhound import detailing, siteload
    from adhound.fetching import session_fetch

    unread = 0
    for card in detailing.detail_cards(records.read(), session_fetch(), siteload.default_folders(a.sites)):
        records.write([card])
        unread += "not_read" in card
    if unread:
        print(f"adhound detail: {unread} card{'s' * (unread != 1)} not read", file=sys.stderr)
        return 1


def _text(a):
    from bs4 import BeautifulSoup

    from adhound import pages

    print(pages.text(pages.generic_scope(BeautifulSoup(sys.stdin.read(), "html.parser")), a.base_url))


_MODEL_FLAGS = ("command", "base_url", "base_url_env", "model", "api_key_env", "timeout")


def _model(a):
    """The backend the model flags name, through the same checks as a watch's [model] table."""
    from adhound import watch

    table = {k: getattr(a, k) for k in ("base_url", "base_url_env", "model", "api_key_env", "timeout") if getattr(a, k) is not None}
    if a.command is not None:
        table["command"] = shlex.split(a.command)
    table["backend"] = a.backend or "command"
    model = watch.load_model(table, "model flags")
    return model, model.make()


def _log_retry(attempt: Attempt) -> None:
    if attempt.wait is not None:
        print(f"adhound: attempt {attempt.number} {attempt.outcome} ({attempt.error}); retrying in {attempt.wait:g} s", file=sys.stderr)


def _ask(a):
    from adhound import run
    from adhound.asking import ask

    model, backend = _model(a)
    schema = json.loads(a.schema.read_text())
    result = ask(sys.stdin.read(), schema, backend=backend, images=a.image, retry=run.RETRY, timeout=model.timeout, on_attempt=_log_retry)
    print(json.dumps(result, ensure_ascii=False))


def _judge(a):
    from adhound import judging, run

    if a.watch is not None:
        given = [f for f, v in (("--goal", a.goal), ("--photos", a.photos), *((f"--{k.replace('_', '-')}", getattr(a, k)) for k in _MODEL_FLAGS)) if v is not None]
        if given:
            raise ValueError(f"judge --watch takes the goal and model settings from the watch folder; drop {', '.join(given)} (only --backend may change)")
        from adhound import watch

        w = watch.load(a.watch)
        goal = w.goal()
        backend, settings = run.judge_settings(w, a.backend)
    elif a.goal is None:
        raise ValueError("judge needs --goal <file> or --watch <watch folder>")
    else:
        model, backend = _model(a)
        goal = a.goal.read_text()
        settings = {"photos": a.photos or 0, "timeout": model.timeout, "retry": run.RETRY}
    for card in records.read():
        if "not_read" not in card:
            card = judging.judge_card(card, goal, backend, **settings, on_attempt=_log_retry)
        records.write([card])


def _report(a):
    from adhound import reporting

    sys.stdout.write(reporting.report(records.read(), title=a.title))


def _run(a):
    from adhound import run, siteload

    result = run.run(
        a.watch_dir, work=a.work, cards_file=a.cards, dry_run=a.dry_run, folders=siteload.default_folders(a.sites),
        backend=a.backend, on_attempt=_log_retry,
    )  # fmt: skip
    unread = sum(1 for c in result.cards if "not_read" in c)
    if result.report_path is None:
        sys.stdout.write(result.report)
    else:
        missed = sum(1 for c in result.cards if "not_judged" in c)
        counts = "".join(f"; {n} {what}" for n, what in ((missed, "not judged"), (unread, "not read")) if n)
        print(f"{len(result.cards)} new or changed; report: {result.report_path}{counts}")
    if result.cards and unread == len(result.cards):  # after the report: a site-wide layout change is loud
        print(f"adhound run: every card ({unread}) was not read; see the report", file=sys.stderr)
        return 1


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="adhound",
        description=__doc__,
        epilog="Agents: the skills for setting up a watch, adding a site and reviewing a report live in the adhound repo (AGENTS.md, .claude/skills/); open your session in a checkout of it to use them.",
    )
    sub = p.add_subparsers(dest="part", required=True)
    sites_help = "folder of your own site files (default: ./sites when it exists)"

    s = sub.add_parser("list", help="search URL in, listing cards out")
    s.add_argument("site", help="site file name, e.g. kleinanzeigen")
    s.add_argument("url", help="search URL pasted from the browser")
    s.add_argument("--sites", type=Path, help=sites_help)
    s.set_defaults(fn=_list)

    s = sub.add_parser("filter", help="drop cards by cheap rules")
    s.add_argument("--max-price", type=float)
    s.add_argument("--drop-word", action="append", default=[], help="repeatable; case-insensitive")
    s.set_defaults(fn=_filter)

    s = sub.add_parser("diff", help="pass on only new or changed cards")
    s.add_argument("--state", type=Path, required=True, help="the watch's state file")
    s.add_argument("--dry-run", action="store_true", help="write no state")
    s.set_defaults(fn=_diff)

    s = sub.add_parser("detail", help="add full ad text and image URLs",
        description="Add full ad text and image URLs. A card whose detail cannot be read (its fetch failed, or its site file "
        "failed loud) is still written, with a not_read field holding the error class and message and no text; the part then "
        "exits 1 at the end. The default detail counts as the card's detail. A card with no url is an error, not a not_read card.")
    s.add_argument("--sites", type=Path, help=sites_help)
    s.set_defaults(fn=_detail)

    s = sub.add_parser("text", help="HTML on stdin, clean text out")
    s.add_argument("--base-url", default="", help="URL the page came from, to make links absolute")
    s.set_defaults(fn=_text)

    def model_flags(s, backend_help="where the model call goes"):
        s.add_argument("--backend", choices=("command", "endpoint"), default="command", help=backend_help)
        s.add_argument("--command", help="command backend: the command line (default: claude -p with haiku)")
        s.add_argument("--base-url", help="endpoint backend: base URL, e.g. https://router.example/v1")
        s.add_argument("--base-url-env", help="endpoint backend: environment variable holding the base URL")
        s.add_argument("--model", help="endpoint backend: model name")
        s.add_argument("--api-key-env", help="endpoint backend: environment variable holding the key")
        s.add_argument("--timeout", type=float, help="seconds per attempt (default 120)")

    s = sub.add_parser("ask", help="prompt on stdin, answer fitting a JSON schema out")
    s.add_argument("--schema", type=Path, required=True, help="JSON Schema file of the answer (root: an object)")
    s.add_argument("--image", action="append", default=[], help="image URL to send; repeatable (endpoint only)")
    model_flags(s)
    s.set_defaults(fn=_ask)

    s = sub.add_parser("judge", help="cards in, cards with a verdict against a goal file out",
        description="Judge each card against the goal file. Not-read cards pass through unjudged (the model is not called for them). "
        "Give --goal and the model flags, or --watch: then the watch's goal.md, [model] table and photos are used exactly as "
        "adhound run uses them (only --backend may pick the table's other backend), so a re-judge matches the run.")
    s.add_argument("--goal", type=Path, help="the goal file (Markdown)")
    s.add_argument("--watch", type=Path, help="a watch folder: judge with its goal.md, [model] table and photos, as adhound run does")
    s.add_argument("--photos", type=int, help="image URLs per card sent to the model (endpoint only; default 0)")
    model_flags(s, "where the model call goes; with --watch, picks that backend of the watch's [model] table")
    s.set_defaults(backend=None)
    s.set_defaults(fn=_judge)

    s = sub.add_parser("report", help="cards in, Markdown report out")
    s.add_argument("--title", default="adhound report")
    s.set_defaults(fn=_report)

    s = sub.add_parser("run", help="run a watch folder: list | filter | diff | detail | judge | report",
        description="Run a watch folder. photos > 0 in watch.toml is endpoint only: the command backend takes no images, so that run fails before any fetch. "
        "A card listed NOT JUDGED in the report got a model reply that did not fit the verdict schema; it is not stored as seen and is judged again on the next run. "
        "A card listed NOT READ had a detail page that could not be read (error shown); it is not judged, not stored as seen, and is read again on the next run. "
        "When every card of a run is not read, the report is written and the run then exits 1.")
    s.add_argument("watch_dir", type=Path)
    s.add_argument("--work", type=Path, help="where state and reports go (default: the watch folder)")
    s.add_argument("--cards", type=Path, help="read saved cards from this file instead of listing")
    s.add_argument("--dry-run", action="store_true", help="judge, but write no state; print the report")
    s.add_argument("--backend", choices=("command", "endpoint"), help="use this backend of the watch's [model] table")
    s.add_argument("--sites", type=Path, help=sites_help)
    s.set_defaults(fn=_run)
    return p


def main(argv=None) -> int:
    a = parser().parse_args(argv)
    try:
        code = a.fn(a)
    except BrokenPipeError:  # the reader (`| head -1`) left early: not an error
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())  # so the exit flush stays quiet
        return 0
    except ModuleNotFoundError as e:
        if e.name in ("bs4", "fetch_ladder"):
            print(f"adhound {a.part}: needs the scrape extra: pip install 'adhound[scrape]'", file=sys.stderr)
            return 1
        raise
    except Exception as e:
        name = type(e).__name__
        if isinstance(e, KeyError):  # a malformed card: a missing key
            print(f"adhound {a.part}: missing {e}", file=sys.stderr)
            return 1
        if isinstance(e, (LookupError, AskError)):  # its own sentence, e.g. siteload's "no site file ..."
            print(f"adhound {a.part}: {e}", file=sys.stderr)
            return 1
        if name in ("ValueError", "FileNotFoundError", "JSONDecodeError", "FetchFailed", "TOMLDecodeError"):
            print(f"adhound {a.part}: {e}", file=sys.stderr)
            return 1
        raise
    return code or 0


if __name__ == "__main__":
    sys.exit(main())
