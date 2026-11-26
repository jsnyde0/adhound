"""adhound run <watch-dir>: read watch.toml and chain list | filter | diff | detail | judge | report.

State and reports go to the work directory (default: the watch folder): state.json,
reports/<UTC time>.md, and beside it reports/<UTC time>.jsonl with the judged cards. They are written only after every step succeeded, so a failed run
leaves the state as it was and the next run sees the same listings again; a model call that
fails after its retries, or with an error that is never retried, fails the run that way too. One exception: a judge reply that does not
fit the verdict schema (a Misfit, never re-asked) fails only its card. That card is listed in
the report as NOT JUDGED with the error class, keeps its old state (or none, when new), and is
judged again on the next run. Likewise a card whose detail raises (its fetch failed, or its site
file failed loud) is listed as NOT READ with the error, is not judged, keeps its old state, and is
read again on the next run; when every card of a run is not read, `adhound run` writes the report
and then exits non-zero. Nothing is ever
written inside an adhound checkout (any directory under its pyproject.toml); a report never
overwrites an earlier one.
"""

import datetime as dt
import tomllib
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from adhound import detailing, diffing, filtering, judging, listing, records, reporting, watch
from adhound.asking import Attempt, Command, Endpoint, Misfit, Retry
from adhound.fetching import Fetch, session_fetch

STATE = "state.json"
REPORTS = "reports"
RETRY = Retry(retries=2, transport_waits=(5, 15), rate_limit_pause=10, rate_limit_max_wait=60)


@dataclass
class Result:
    cards: list[dict]
    report: str
    report_path: Path | None


def _refuse_inside_repo(target: Path) -> None:
    """Refuse a write target that is, or sits under, a directory whose pyproject.toml names adhound."""
    target = target.resolve()
    for parent in (target, *target.parents):
        project = parent / "pyproject.toml"
        if project.is_file():
            try:
                name = tomllib.loads(project.read_text()).get("project", {}).get("name")
            except (tomllib.TOMLDecodeError, OSError):
                continue
            if name == "adhound":
                raise ValueError(f"{target} is inside the adhound repo; pass --work <dir outside it>")


def _free_name(folder: Path, stem: str) -> Path:
    """folder/stem.md, or stem-1.md, stem-2.md ... the first that does not exist."""
    path, n = folder / f"{stem}.md", 0
    while path.exists():
        n += 1
        path = folder / f"{stem}-{n}.md"
    return path


def cards_for(w: watch.Watch, fetch: Fetch, folders: Iterable[Path]) -> list[dict]:
    """The listing cards of every search URL of the watch."""
    folders = list(folders)
    return [card for url in w.urls for card in listing.list_cards(w.site, {"url": url}, fetch, folders)]


def judge_or_mark(cards: Iterable[dict], goal: str, backend: Endpoint | Command, **kw) -> list[dict]:
    """Every card judged, in input order, as judging.judge_cards does; a card whose reply is a
    Misfit comes back with `not_judged` ("misfit: <reason>") instead of `answer`. A card marked
    `not_read` by detail is passed on unjudged. Other errors raise."""

    def one(card: dict) -> dict:
        if "not_read" in card:
            return card
        try:
            return judging.judge_card(card, goal, backend, **kw)
        except Misfit as e:
            return {**card, "not_judged": f"misfit: {e.reason or e}"}

    with ThreadPoolExecutor(judging.WORKERS) as pool:
        return list(pool.map(one, cards))


def judge_settings(w: watch.Watch, backend: str | Endpoint | Command | None = None) -> tuple[Endpoint | Command, dict]:
    """The backend and judge_card keywords (photos, timeout, retry) a run of `w` judges with.
    `backend`: the [model] table's backend (None), the other one by name, or a backend itself.
    `adhound judge --watch` uses this too, so a re-judge matches the run."""
    if not isinstance(backend, (Endpoint, Command)):
        backend = w.model.make(backend)
    if w.photos > 0 and isinstance(backend, Command):
        raise ValueError(f"{w.folder / watch.FILE}: photos = {w.photos} needs the endpoint backend (endpoint only; the command backend takes no images); set photos = 0")
    return backend, {"photos": w.photos, "timeout": w.model.timeout, "retry": RETRY}


def run(
    watch_dir: Path,
    work: Path | None = None,
    cards_file: Path | None = None,
    dry_run: bool = False,
    fetch: Fetch | None = None,
    folders: Iterable[Path] = (),
    now: dt.datetime | None = None,
    backend: str | Endpoint | Command | None = None,
    on_attempt: Callable[[Attempt], None] | None = None,
) -> Result:
    """`backend`: the [model] table's backend (None), the other one by name, or a backend itself."""
    w = watch.load(watch_dir)
    work = Path(work) if work is not None else w.folder
    if not dry_run:
        _refuse_inside_repo(work)
    goal = w.goal()
    backend, settings = judge_settings(w, backend)
    now = now or dt.datetime.now(dt.UTC)
    folders = [w.folder / "sites", *folders]
    fetch = fetch or session_fetch()

    if cards_file is not None:
        with open(cards_file) as f:
            cards = list(records.read(f))
    else:
        cards = cards_for(w, fetch, folders)
    kept = filtering.filter_cards(cards, w.max_price, w.drop_words)
    before = diffing.load_state(work / STATE)
    fresh, state = diffing.diff(kept, before, today=now.date().isoformat())
    detailed = list(detailing.detail_cards(fresh, fetch, folders))
    judged = judge_or_mark(
        detailed, goal, backend, **settings, on_attempt=on_attempt, today=now.date()
    )
    for card in judged:  # a card not read or not judged is not seen: the next run diffs it as this one did
        if "not_judged" in card or "not_read" in card:
            k = records.key(card)
            if k in before:
                state[k] = before[k]
            else:
                state.pop(k, None)
    report = reporting.report(judged, title=f"{w.folder.name} — {now:%Y-%m-%d %H:%M} UTC")

    if dry_run:
        return Result(judged, report, None)
    (work / REPORTS).mkdir(parents=True, exist_ok=True)
    path = _free_name(work / REPORTS, f"{now:%Y%m%dT%H%M%SZ}")
    path.write_text(report)
    with open(path.with_suffix(".jsonl"), "w") as f:
        records.write(judged, f)
    diffing.save_state(work / STATE, state)
    return Result(judged, report, path)
