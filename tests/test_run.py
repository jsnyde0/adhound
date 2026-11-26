import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import VERDICT, FakeModel

from adhound import records, run, siteload, watch

REPO = Path(__file__).resolve().parents[1]


def write_watch(folder: Path, body: str, goal: str | None = "# Goal: a toy road bike\n\n## Musts\n- A road bike\n") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "watch.toml").write_text(body)
    if goal is not None:
        (folder / "goal.md").write_text(goal)
    return folder


TOY_WATCH = 'site = "toy"\nurls = ["https://toy.test/search"]\nmax_price = 500\ndrop_words = ["defekt"]\n'


def test_watch_loads_known_keys_and_fails_on_unknown(tmp_path):
    w = watch.load(write_watch(tmp_path / "a", TOY_WATCH))
    assert (w.site, w.urls, w.max_price, w.drop_words, w.photos) == ("toy", ["https://toy.test/search"], 500, ["defekt"], 0)
    with pytest.raises(ValueError, match="unknown key.*colour"):
        watch.load(write_watch(tmp_path / "b", TOY_WATCH + 'colour = "red"\n'))
    with pytest.raises(ValueError, match="urls"):
        watch.load(write_watch(tmp_path / "c", 'site = "toy"\nurls = []\n'))
    with pytest.raises(ValueError, match="site"):
        watch.load(write_watch(tmp_path / "d", 'urls = ["u"]\n'))


def test_run_twice_reports_then_zero_new(tmp_path, sites_dir, fetch, model):
    w = write_watch(tmp_path / "watch", TOY_WATCH)
    first = run.run(w, work=tmp_path / "work", fetch=fetch, folders=[sites_dir], backend=model.backend())
    assert [c["id"] for c in first.cards] == ["1"]
    assert first.cards[0]["text"].startswith("# Ad 1")
    assert first.report_path.parent == tmp_path / "work" / "reports"
    assert "1 listings (1 new, 0 changed)" in first.report_path.read_text()
    assert (tmp_path / "work" / "state.json").exists()
    second = run.run(w, work=tmp_path / "work", fetch=fetch, folders=[sites_dir], backend=model.backend())
    assert second.cards == [] and "0 listings (0 new" in second.report


def test_run_dry_run_writes_nothing(tmp_path, sites_dir, fetch, model):
    w = write_watch(tmp_path / "watch", TOY_WATCH)
    result = run.run(w, work=tmp_path / "work", fetch=fetch, folders=[sites_dir], backend=model.backend(), dry_run=True)
    assert result.report_path is None and "1 new" in result.report
    assert not (tmp_path / "work").exists()


def test_run_from_saved_cards_skips_list(tmp_path, sites_dir, fetch, model):
    w = write_watch(tmp_path / "watch", TOY_WATCH)
    saved = tmp_path / "cards.jsonl"
    saved.write_text(json.dumps({"site": "toy", "id": "2", "url": "https://toy.test/ad/2", "title": "T", "price": "100 €"}) + "\n")
    result = run.run(w, work=tmp_path / "work", cards_file=saved, fetch=fetch, folders=[sites_dir], backend=model.backend())
    assert [c["id"] for c in result.cards] == ["2"]
    assert "https://toy.test/search" not in fetch.calls


def test_run_refuses_to_write_inside_the_toolkit_repo(tmp_path, sites_dir, fetch, model):
    w = write_watch(tmp_path / "watch", TOY_WATCH)
    with pytest.raises(ValueError, match="inside the adhound repo"):
        run.run(w, work=REPO / "examples", fetch=fetch, folders=[sites_dir], backend=model.backend())
    assert not any((REPO / "examples").glob("*/state.json"))


def test_run_refuses_inside_a_copy_of_the_repo_outside_the_checkout(tmp_path, sites_dir, fetch, model):
    copy = tmp_path / "clone"
    (copy / "examples").mkdir(parents=True)
    (copy / "pyproject.toml").write_text('[project]\nname = "adhound"\n')
    w = write_watch(copy / "examples" / "toy", TOY_WATCH)
    with pytest.raises(ValueError, match="inside the adhound repo"):
        run.run(w, fetch=fetch, folders=[sites_dir], backend=model.backend())
    with pytest.raises(ValueError, match="inside the adhound repo"):
        run.run(w, work=copy / "work", fetch=fetch, folders=[sites_dir], backend=model.backend())
    assert sorted(p.name for p in w.iterdir()) == ["goal.md", "watch.toml"] and not (copy / "work").exists()


def test_run_ignores_other_projects_pyproject(tmp_path, sites_dir, fetch, model):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "other"\n')
    w = write_watch(tmp_path / "watch", TOY_WATCH)
    assert run.run(w, fetch=fetch, folders=[sites_dir], backend=model.backend()).report_path is not None


def test_two_runs_in_one_second_keep_both_reports(tmp_path, sites_dir, fetch, model):
    import datetime as dt

    w = write_watch(tmp_path / "watch", TOY_WATCH)
    now = dt.datetime(2026, 1, 2, 3, 4, 5, tzinfo=dt.UTC)
    first = run.run(w, work=tmp_path / "work", fetch=fetch, folders=[sites_dir], backend=model.backend(), now=now)
    second = run.run(w, work=tmp_path / "work", fetch=fetch, folders=[sites_dir], backend=model.backend(), now=now)
    assert first.report_path != second.report_path
    assert "1 listings (1 new" in first.report_path.read_text()
    assert "0 listings (0 new" in second.report_path.read_text()
    assert len(list((tmp_path / "work" / "reports").glob("*.md"))) == 2


def test_example_watches_load_and_need_a_work_dir():
    for example in sorted((REPO / "examples").iterdir()):
        w = watch.load(example)
        assert w.urls and siteload.load(w.site)
        assert sorted(p.name for p in example.iterdir()) == ["goal.md", "watch.toml"]
        assert w.goal().startswith("# Goal")
        assert w.model.backend == "command" and w.model.model and w.model.base_url_env and w.model.api_key_env
        with pytest.raises(ValueError, match="inside the adhound repo"):
            run.run(example, fetch=lambda url, form=None: "")


def cli(*args, stdin=""):
    return subprocess.run([sys.executable, "-m", "adhound.cli", *args], input=stdin, capture_output=True, text=True)


def test_cli_pipe_filter_diff_report(tmp_path):
    cards = "".join(
        json.dumps(c) + "\n"
        for c in [
            {"site": "toy", "id": "1", "url": "https://toy.test/ad/1", "title": "Cheap", "price": "100 €"},
            {"site": "toy", "id": "2", "url": "https://toy.test/ad/2", "title": "Dear", "price": "900 €"},
        ]
    )
    filtered = cli("filter", "--max-price", "500", stdin=cards)
    assert filtered.returncode == 0, filtered.stderr
    state = tmp_path / "s.json"
    diffed = cli("diff", "--state", str(state), stdin=filtered.stdout)
    assert [c["id"] for c in records.read(diffed.stdout.splitlines())] == ["1"]
    again = cli("diff", "--state", str(state), stdin=filtered.stdout)
    assert again.stdout == ""
    md = cli("report", "--title", "Toy", stdin=diffed.stdout)
    assert md.stdout.startswith("# Toy") and "Cheap" in md.stdout


def test_cli_diff_dry_run_writes_no_state(tmp_path):
    state = tmp_path / "s.json"
    out = cli("diff", "--state", str(state), "--dry-run", stdin='{"site": "toy", "id": "1", "url": "u"}\n')
    assert out.returncode == 0 and '"change": "new"' in out.stdout and not state.exists()


def test_cli_text_reads_html_on_stdin():
    out = cli("text", "--base-url", "https://toy.test/", stdin="<body><nav>x</nav><h2>Hi</h2><a href='/a'>A</a></body>")
    assert out.stdout == "## Hi\nA (https://toy.test/a)\n"


def test_cli_error_is_one_line_and_exit_1(tmp_path):
    out = cli("diff", "--state", str(tmp_path / "s.json"), stdin='{"site": "toy", "url": "u"}\n')
    assert out.returncode == 1 and out.stderr.startswith("adhound diff: ") and "Traceback" not in out.stderr


def test_cli_malformed_card_is_one_line_and_exit_1():
    for part in ("report", "detail"):
        out = cli(part, stdin='{"site": "toy"}\n')
        assert out.returncode == 1 and out.stderr.startswith(f"adhound {part}: ") and "Traceback" not in out.stderr


def test_photos_with_the_command_backend_fails_before_any_fetch(tmp_path, sites_dir, fetch):
    w = write_watch(tmp_path / "watch", TOY_WATCH + "photos = 1\n")
    with pytest.raises(ValueError, match="photos.*endpoint"):
        run.run(w, work=tmp_path / "work", fetch=fetch, folders=[sites_dir])
    assert fetch.calls == []
    with pytest.raises(ValueError, match="photos.*endpoint"):  # a backend named on the command line counts too
        run.run(w, work=tmp_path / "work", fetch=fetch, folders=[sites_dir], backend="command")
    assert fetch.calls == []


def test_photos_with_the_endpoint_backend_still_runs(tmp_path, sites_dir, fetch, model):
    w = write_watch(tmp_path / "watch", TOY_WATCH + "photos = 1\n")
    run.run(w, work=tmp_path / "work", fetch=fetch, folders=[sites_dir], backend=model.backend())
    assert fetch.calls


def test_cli_photos_with_the_command_backend_is_one_line_and_exit_1(tmp_path):
    folder = write_watch(tmp_path / "w", TOY_WATCH + "photos = 1\n")
    done = cli("run", str(folder), "--work", str(tmp_path / "work"))
    assert done.returncode == 1 and len(done.stderr.strip().splitlines()) == 1 and "photos" in done.stderr


def test_run_help_and_watch_docs_say_photos_is_endpoint_only():
    assert "photos" in watch.__doc__ and "endpoint only" in watch.__doc__
    help_ = cli("run", "--help").stdout.replace("\n", " ")
    assert "photos" in help_ and "endpoint" in help_


class MisfitOnceFor(object):
    """Wraps a FakeModel: the first prompt about `ad` gets a reply that is not JSON; every other call is answered."""

    def __init__(self, model, ad: str):
        self.model, self.ad, self.sent = model, ad, False

    def __call__(self, request):
        import httpx

        response = self.model(request)
        if self.ad in self.model.prompts[-1] and not self.sent:
            self.sent = True
            return httpx.Response(200, json={"model": "fake-1", "choices": [{"message": {"content": "Sorry, I can't judge this."}}]})
        return response


def test_a_misfit_reply_leaves_that_card_not_judged_and_unseen(tmp_path, sites_dir, fetch, model):
    import httpx

    from adhound import Endpoint

    w = write_watch(tmp_path / "watch", TOY_WATCH)
    saved = tmp_path / "cards.jsonl"
    saved.write_text(
        "".join(json.dumps({"site": "toy", "id": n, "url": f"https://toy.test/ad/{n}", "title": f"Toy bike {n}", "price": "100 €"}) + "\n" for n in ("1", "2"))
    )
    fake = MisfitOnceFor(model, "Ad 2")
    backend = Endpoint(base_url="https://model.test/v1", model="fake-1", api_key="k", transport=httpx.MockTransport(fake))
    first = run.run(w, work=tmp_path / "work", cards_file=saved, fetch=fetch, folders=[sites_dir], backend=backend)
    assert first.report_path is not None and first.report_path.exists()
    text = first.report_path.read_text()
    assert "1 not judged" in text and "## [NOT JUDGED: misfit] Toy bike 2" in text and "## [maybe] Toy bike 1" in text
    by_id = {c["id"]: c for c in first.cards}
    assert "answer" in by_id["1"] and by_id["2"]["not_judged"].startswith("misfit: ")
    seen = json.loads((tmp_path / "work" / "state.json").read_text())["seen"]
    assert sorted(seen) == ["toy:1"]
    second = run.run(w, work=tmp_path / "work", cards_file=saved, fetch=fetch, folders=[sites_dir], backend=backend)
    assert [c["id"] for c in second.cards] == ["2"] and second.cards[0]["answer"]["verdict"] == "maybe"
    assert sorted(json.loads((tmp_path / "work" / "state.json").read_text())["seen"]) == ["toy:1", "toy:2"]


def test_a_changed_card_left_not_judged_keeps_its_old_state(tmp_path, sites_dir, fetch, model):
    import httpx

    from adhound import Endpoint

    w = write_watch(tmp_path / "watch", TOY_WATCH)
    saved = tmp_path / "cards.jsonl"
    card = {"site": "toy", "id": "1", "url": "https://toy.test/ad/1", "title": "Toy bike 1", "price": "200 €"}
    saved.write_text(json.dumps(card) + "\n")
    run.run(w, work=tmp_path / "work", cards_file=saved, fetch=fetch, folders=[sites_dir], backend=model.backend())
    saved.write_text(json.dumps(dict(card, price="150 €")) + "\n")
    backend = Endpoint(base_url="https://model.test/v1", model="fake-1", api_key="k", transport=httpx.MockTransport(MisfitOnceFor(model, "Ad 1")))
    run.run(w, work=tmp_path / "work", cards_file=saved, fetch=fetch, folders=[sites_dir], backend=backend)
    assert json.loads((tmp_path / "work" / "state.json").read_text())["seen"]["toy:1"]["price"] == "200 €"
    again = run.run(w, work=tmp_path / "work", cards_file=saved, fetch=fetch, folders=[sites_dir], backend=backend)
    assert [(c["change"], c["prev"]) for c in again.cards] == [("changed", {"price": "200 €"})] and "answer" in again.cards[0]


def test_run_help_says_what_not_judged_means():
    out = subprocess.run([sys.executable, "-m", "adhound.cli", "run", "--help"], capture_output=True, text=True, check=True).stdout
    assert "NOT JUDGED" in " ".join(out.split())


class FailFor(object):
    """Wraps a FakeModel: every prompt about `ad` gets `fail(request)` (a response, or raises); every other call is answered."""

    def __init__(self, model, ad: str, fail):
        self.model, self.ad, self.fail = model, ad, fail

    def __call__(self, request):
        if self.ad in request.content.decode():
            return self.fail(request)
        return self.model(request)


def _boom_transport(request):
    import httpx

    raise httpx.ConnectError("connection refused", request=request)


def _boom_bad_reply(request):
    import httpx

    raise httpx.DecodingError("bad gzip body", request=request)


def _status(code):
    def fail(request):
        import httpx

        return httpx.Response(code, text="synthetic failure")

    return fail


@pytest.mark.parametrize(
    "fail, error",
    [(_status(500), "StatusError"), (_boom_transport, "TransportError"), (_status(429), "RateLimited"), (_boom_bad_reply, "BadReply")],
    ids=["status", "transport", "rate_limited", "bad_reply"],
)
def test_any_other_failed_judge_call_aborts_the_run_and_writes_nothing(tmp_path, sites_dir, fetch, model, monkeypatch, fail, error):
    import httpx

    from adhound import Endpoint, asking

    monkeypatch.setattr(asking, "_sleep", lambda s: None)  # the retries would otherwise really wait
    w = write_watch(tmp_path / "watch", TOY_WATCH)
    saved = tmp_path / "cards.jsonl"
    saved.write_text(
        "".join(json.dumps({"site": "toy", "id": n, "url": f"https://toy.test/ad/{n}", "title": f"Toy bike {n}", "price": "100 €"}) + "\n" for n in ("1", "2"))
    )
    backend = Endpoint(base_url="https://model.test/v1", model="fake-1", api_key="k", transport=httpx.MockTransport(FailFor(model, "Ad 2", fail)))
    with pytest.raises(getattr(asking, error)):
        run.run(w, work=tmp_path / "work", cards_file=saved, fetch=fetch, folders=[sites_dir], backend=backend)
    assert not (tmp_path / "work").exists()  # no state.json, no reports/


def test_cli_run_line_states_the_not_judged_count_only_above_zero(tmp_path, monkeypatch, capsys):
    from adhound import cli

    def fake_run(cards):
        return lambda *a, **k: run.Result(cards=cards, report="", report_path=tmp_path / "r.md")

    ok, bad = {"answer": {"verdict": "maybe"}}, {"not_judged": "misfit: x"}
    monkeypatch.setattr(run, "run", fake_run([ok, ok]))
    assert cli.main(["run", str(tmp_path)]) == 0
    assert capsys.readouterr().out == f"2 new or changed; report: {tmp_path / 'r.md'}\n"
    monkeypatch.setattr(run, "run", fake_run([ok, bad, bad]))
    assert cli.main(["run", str(tmp_path)]) == 0
    assert capsys.readouterr().out == f"3 new or changed; report: {tmp_path / 'r.md'}; 2 not judged\n"


LOUD_SITE = '''
def listings(source, fetch):
    return []


def detail(card, fetch):
    if card["id"] in fetch("https://toy.test/broken"):
        raise LookupError("unknown seller box")
    return dict(card, text="Ad " + card["id"], images=[])
'''


class BreakOnce(object):
    """Wraps a FakeFetch: the first fetch of each URL in `broken` raises `error`; later fetches answer."""

    def __init__(self, fetch, broken, error):
        self.fetch, self.broken, self.error = fetch, set(broken), error
        self.calls = fetch.calls

    def __call__(self, url, form=None):
        if url in self.broken:
            self.broken.discard(url)
            raise self.error
        return self.fetch(url, form)


def two_cards(tmp_path, site="toy"):
    saved = tmp_path / "cards.jsonl"
    saved.write_text(
        "".join(json.dumps({"site": site, "id": n, "url": f"https://toy.test/ad/{n}", "title": f"Toy bike {n}", "price": "100 €"}) + "\n" for n in ("1", "2"))
    )
    return saved


def test_a_card_whose_fetch_fails_is_not_read_not_judged_unseen_and_tried_again(tmp_path, sites_dir, fetch, model):
    w = write_watch(tmp_path / "watch", TOY_WATCH)
    saved = two_cards(tmp_path)
    flaky = BreakOnce(fetch, ["https://toy.test/ad/2"], RuntimeError("synthetic fetch failure"))
    first = run.run(w, work=tmp_path / "work", cards_file=saved, fetch=flaky, folders=[sites_dir], backend=model.backend())
    text = first.report_path.read_text()
    assert "## [NOT READ: RuntimeError] Toy bike 2" in text and "Not read: RuntimeError: synthetic fetch failure" in text
    assert "1 maybe" in text and "1 not read" in text and "## [maybe] Toy bike 1" in text
    assert not any("ad/2" in p for p in model.prompts) and len(model.prompts) == 1  # never sent to the judge
    by_id = {c["id"]: c for c in first.cards}
    assert by_id["2"]["not_read"] == "RuntimeError: synthetic fetch failure" and "answer" not in by_id["2"]
    assert sorted(json.loads((tmp_path / "work" / "state.json").read_text())["seen"]) == ["toy:1"]
    second = run.run(w, work=tmp_path / "work", cards_file=saved, fetch=flaky, folders=[sites_dir], backend=model.backend())
    assert [c["id"] for c in second.cards] == ["2"] and second.cards[0]["answer"]["verdict"] == "maybe"
    assert sorted(json.loads((tmp_path / "work" / "state.json").read_text())["seen"]) == ["toy:1", "toy:2"]


def test_a_site_detail_failing_loud_leaves_only_its_card_not_read(tmp_path, fetch, model):
    sites = tmp_path / "sites"
    sites.mkdir()
    (sites / "loud.py").write_text(LOUD_SITE)
    fetch.pages["https://toy.test/broken"] = "2"
    w = write_watch(tmp_path / "watch", TOY_WATCH.replace('"toy"', '"loud"'))
    result = run.run(w, work=tmp_path / "work", cards_file=two_cards(tmp_path, "loud"), fetch=fetch, folders=[sites], backend=model.backend())
    assert "## [NOT READ: LookupError] Toy bike 2" in result.report_path.read_text()
    assert sorted(json.loads((tmp_path / "work" / "state.json").read_text())["seen"]) == ["loud:1"]


def test_a_changed_card_left_not_read_keeps_its_old_state(tmp_path, sites_dir, fetch, model):
    w = write_watch(tmp_path / "watch", TOY_WATCH)
    saved = tmp_path / "cards.jsonl"
    card = {"site": "toy", "id": "1", "url": "https://toy.test/ad/1", "title": "Toy bike 1", "price": "200 €"}
    saved.write_text(json.dumps(card) + "\n")
    run.run(w, work=tmp_path / "work", cards_file=saved, fetch=fetch, folders=[sites_dir], backend=model.backend())
    saved.write_text(json.dumps(dict(card, price="150 €")) + "\n")
    flaky = BreakOnce(fetch, ["https://toy.test/ad/1"], RuntimeError("synthetic"))
    run.run(w, work=tmp_path / "work", cards_file=saved, fetch=flaky, folders=[sites_dir], backend=model.backend())
    assert json.loads((tmp_path / "work" / "state.json").read_text())["seen"]["toy:1"]["price"] == "200 €"
    again = run.run(w, work=tmp_path / "work", cards_file=saved, fetch=flaky, folders=[sites_dir], backend=model.backend())
    assert [(c["change"], c["prev"]) for c in again.cards] == [("changed", {"price": "200 €"})] and "answer" in again.cards[0]


@pytest.mark.parametrize("error", [KeyboardInterrupt(), SystemExit(3)], ids=["interrupt", "exit"])
def test_an_interrupt_during_detail_still_aborts_and_writes_nothing(tmp_path, sites_dir, fetch, model, error):
    w = write_watch(tmp_path / "watch", TOY_WATCH)
    flaky = BreakOnce(fetch, ["https://toy.test/ad/2"], error)
    with pytest.raises(type(error)):
        run.run(w, work=tmp_path / "work", cards_file=two_cards(tmp_path), fetch=flaky, folders=[sites_dir], backend=model.backend())
    assert not (tmp_path / "work").exists()


def test_a_failed_search_page_still_aborts_the_run_and_writes_nothing(tmp_path, sites_dir, fetch, model):
    w = write_watch(tmp_path / "watch", TOY_WATCH)
    flaky = BreakOnce(fetch, ["https://toy.test/search"], RuntimeError("synthetic search failure"))
    with pytest.raises(RuntimeError, match="synthetic search failure"):
        run.run(w, work=tmp_path / "work", fetch=flaky, folders=[sites_dir], backend=model.backend())
    assert not (tmp_path / "work").exists() and model.prompts == []


def test_cli_run_line_states_the_not_read_count_only_above_zero(tmp_path, monkeypatch, capsys):
    from adhound import cli

    ok, unread, bad = {"answer": {"verdict": "maybe"}}, {"not_read": "RuntimeError: x"}, {"not_judged": "misfit: x"}
    monkeypatch.setattr(run, "run", lambda *a, **k: run.Result(cards=[ok, unread, bad], report="", report_path=tmp_path / "r.md"))
    assert cli.main(["run", str(tmp_path)]) == 0
    assert capsys.readouterr().out == f"3 new or changed; report: {tmp_path / 'r.md'}; 1 not judged; 1 not read\n"


def _all_broken(tmp_path):
    sites = tmp_path / "sites"
    sites.mkdir()
    (sites / "loud.py").write_text(LOUD_SITE.replace('fetch("https://toy.test/broken")', '"12"'))
    folder = write_watch(tmp_path / "watch", TOY_WATCH.replace('"toy"', '"loud"'))
    return folder, sites, two_cards(tmp_path, "loud")


def test_cli_run_with_every_card_not_read_writes_the_report_then_exits_non_zero(tmp_path):
    folder, sites, saved = _all_broken(tmp_path)
    done = cli("run", str(folder), "--work", str(tmp_path / "work"), "--cards", str(saved), "--sites", str(sites))
    assert done.returncode == 1, done.stderr
    (report,) = (tmp_path / "work" / "reports").glob("*.md")  # written before the non-zero exit
    assert "2 not read" in report.read_text() and "2 not read" in done.stdout
    assert len(done.stderr.strip().splitlines()) == 1 and "every card" in done.stderr and "Traceback" not in done.stderr
    assert json.loads((tmp_path / "work" / "state.json").read_text())["seen"] == {}  # nothing stored as seen


def test_cli_dry_run_with_every_card_not_read_prints_the_report_then_exits_non_zero(tmp_path):
    folder, sites, saved = _all_broken(tmp_path)
    done = cli("run", str(folder), "--dry-run", "--cards", str(saved), "--sites", str(sites))
    assert done.returncode == 1 and "## [NOT READ: LookupError] Toy bike 1" in done.stdout


def test_cli_detail_writes_a_not_read_card_and_exits_non_zero_at_the_end(tmp_path):
    sites = tmp_path / "sites"
    sites.mkdir()
    (sites / "loud.py").write_text(LOUD_SITE.replace('fetch("https://toy.test/broken")', '"2"'))
    cards = "".join(json.dumps({"site": "loud", "id": n, "url": f"https://toy.test/ad/{n}"}) + "\n" for n in ("1", "2", "3"))
    done = cli("detail", "--sites", str(sites), stdin=cards)
    out = list(records.read(done.stdout.splitlines()))
    assert [c["id"] for c in out] == ["1", "2", "3"]
    assert out[1]["not_read"] == "LookupError: unknown seller box" and "text" not in out[1] and out[2]["text"] == "Ad 3"
    assert done.returncode == 1 and done.stderr.strip() == "adhound detail: 1 card not read"


def test_help_says_what_not_read_means():
    assert "not_read" in " ".join(cli("detail", "--help").stdout.split())
    assert "NOT READ" in " ".join(cli("run", "--help").stdout.split())


def test_detail_help_says_the_default_detail_counts():
    assert "default detail counts as the card's detail" in " ".join(cli("detail", "--help").stdout.split())


def test_cli_detail_a_card_without_url_is_one_missing_line(tmp_path):
    sites = tmp_path / "sites"
    sites.mkdir()
    (sites / "plain.py").write_text("def listings(s, f):\n    return []\n")
    done = cli("detail", "--sites", str(sites), stdin=json.dumps({"site": "plain", "id": "1"}) + "\n")
    assert done.returncode == 1 and done.stderr.strip() == "adhound detail: missing 'url'"


def test_the_pipe_detail_judge_report_calls_the_model_only_for_readable_cards(tmp_path):
    sites = tmp_path / "sites"
    sites.mkdir()
    (sites / "loud.py").write_text(LOUD_SITE.replace('fetch("https://toy.test/broken")', '"2"'))
    log = tmp_path / "prompts.log"
    script = tmp_path / "fake_model.py"
    script.write_text(
        "import json, sys\nfrom pathlib import Path\nprompt = sys.stdin.read()\n"
        f"Path({str(log)!r}).open('a').write(prompt + '\\n=====\\n')\n"
        "answer = " + repr(VERDICT) + "\n"
        "print(json.dumps({'type': 'result', 'is_error': False, 'result': '', 'structured_output': answer}))\n"
    )
    goal = tmp_path / "goal.md"
    goal.write_text("# Goal\n\n## Musts\n- A road bike\n")
    cards = "".join(json.dumps({"site": "loud", "id": n, "url": f"https://toy.test/ad/{n}", "title": f"Toy bike {n}"}) + "\n" for n in ("1", "2", "3"))
    detailed = cli("detail", "--sites", str(sites), stdin=cards)
    assert detailed.returncode == 1  # the not-read card is counted by detail
    judged = cli("judge", "--goal", str(goal), "--command", f"{sys.executable} {script}", stdin=detailed.stdout)
    assert judged.returncode == 0, judged.stderr
    out = list(records.read(judged.stdout.splitlines()))
    assert [("answer" in c, "not_read" in c) for c in out] == [(True, False), (False, True), (True, False)]
    prompts = log.read_text().split("=====\n")[:-1]
    assert len(prompts) == 2 and not any("Toy bike 2" in p for p in prompts)
    md = cli("report", stdin=judged.stdout).stdout
    assert "3 listings" in md and "0 match, 2 maybe, 0 reject, 1 not read" in md and "## [NOT READ: LookupError] Toy bike 2" in md


@pytest.mark.parametrize(
    "fail, error",
    [(_status(500), "StatusError"), (_boom_transport, "TransportError"), (_status(429), "RateLimited"), (_boom_bad_reply, "BadReply")],
    ids=["status", "transport", "rate_limited", "bad_reply"],
)
def test_a_run_with_a_not_read_card_still_aborts_on_another_cards_failed_judge_call(tmp_path, sites_dir, fetch, model, monkeypatch, fail, error):
    import httpx

    from adhound import Endpoint, asking

    monkeypatch.setattr(asking, "_sleep", lambda s: None)
    w = write_watch(tmp_path / "watch", TOY_WATCH)
    saved = tmp_path / "cards.jsonl"
    saved.write_text(
        "".join(json.dumps({"site": "toy", "id": n, "url": f"https://toy.test/ad/{n}", "title": f"Toy bike {n}", "price": "100 €"}) + "\n" for n in ("1", "2", "3"))
    )
    flaky = BreakOnce(fetch, ["https://toy.test/ad/1"], RuntimeError("synthetic fetch failure"))
    backend = Endpoint(base_url="https://model.test/v1", model="fake-1", api_key="k", transport=httpx.MockTransport(FailFor(model, "Ad 2", fail)))
    with pytest.raises(getattr(asking, error)):
        run.run(w, work=tmp_path / "work", cards_file=saved, fetch=flaky, folders=[sites_dir], backend=backend)
    assert not (tmp_path / "work").exists()


def test_a_mixed_run_lists_both_a_not_read_and_a_misfit_card_and_stores_neither(tmp_path, sites_dir, fetch, monkeypatch, capsys):
    from adhound import cli as cli_module

    bad = FakeModel(answer={"verdict": "nonsense"})
    w = write_watch(tmp_path / "watch", TOY_WATCH)
    saved = tmp_path / "cards.jsonl"
    saved.write_text(
        "".join(json.dumps({"site": "toy", "id": n, "url": f"https://toy.test/ad/{n}", "title": f"Toy bike {n}", "price": "100 €"}) + "\n" for n in ("1", "2"))
    )
    flaky = BreakOnce(fetch, ["https://toy.test/ad/1"], RuntimeError("synthetic fetch failure"))
    result = run.run(w, work=tmp_path / "work", cards_file=saved, fetch=flaky, folders=[sites_dir], backend=bad.backend())
    text = result.report_path.read_text()
    assert "## [NOT READ: RuntimeError] Toy bike 1" in text and "## [NOT JUDGED: misfit] Toy bike 2" in text
    assert "0 match, 0 maybe, 0 reject, 1 not judged, 1 not read" in text
    assert json.loads((tmp_path / "work" / "state.json").read_text())["seen"] == {}
    monkeypatch.setattr(run, "run", lambda *a, **k: result)
    assert cli_module.main(["run", str(tmp_path)]) == 0
    assert capsys.readouterr().out == f"2 new or changed; report: {result.report_path}; 1 not judged; 1 not read\n"


def test_run_with_an_empty_search_among_several_runs_the_others(tmp_path, model, capsys):
    fix = REPO / "tests" / "fixtures"
    empty, full = "https://www.kleinanzeigen.de/s-empty/k0", "https://www.kleinanzeigen.de/s-full/k0"
    pages = {empty: (fix / "kleinanzeigen_search_empty.html").read_text(), full: (fix / "kleinanzeigen_search.html").read_text()}

    def fetch(url, form=None):
        return pages.get(url) or (fix / "kleinanzeigen_ad.html").read_text()

    w = write_watch(tmp_path / "watch", f'site = "kleinanzeigen"\nurls = ["{empty}", "{full}"]\n')
    result = run.run(w, work=tmp_path / "work", fetch=fetch, backend=model.backend())
    assert [c["id"] for c in result.cards] == ["1001", "1002", "1003"]
    assert "3 listings (3 new, 0 changed)" in result.report_path.read_text()
    assert capsys.readouterr().err == f"kleinanzeigen: no results for this search: {empty}\n"


ENDPOINT_WATCH = TOY_WATCH + 'photos = 2\n[model]\nbackend = "endpoint"\nbase_url = "https://router.toy.test/v1"\nmodel = "toy-model"\napi_key_env = "TOY_KEY"\ntimeout = 33\ncommand = ["toy-llm", "-p"]\n'
COMMAND_WATCH = TOY_WATCH + '[model]\ncommand = ["toy-llm", "--fast"]\ntimeout = 7\n'


@pytest.mark.parametrize(
    "body, backend",
    [(ENDPOINT_WATCH, None), (COMMAND_WATCH, None), (COMMAND_WATCH.replace("[model]\n", "[model]\nbase_url = \"https://r.toy.test\"\nmodel = \"m\"\napi_key_env = \"K\"\n"), "endpoint")],
    ids=["endpoint-with-photos", "command", "backend-override"],
)
def test_cli_judge_with_watch_uses_the_same_settings_as_run(tmp_path, sites_dir, fetch, monkeypatch, capsys, body, backend):
    import io

    from adhound import cli, judging

    w = write_watch(tmp_path / "watch", body)
    saved = tmp_path / "cards.jsonl"
    saved.write_text(json.dumps({"site": "toy", "id": "2", "url": "https://toy.test/ad/2", "title": "T", "price": "100 €"}) + "\n")
    calls = []

    def spy(card, goal, backend, **kw):
        calls.append((goal, backend, kw.get("photos"), kw.get("timeout"), kw.get("retry")))
        return {**card, "answer": VERDICT}

    monkeypatch.setattr(judging, "judge_card", spy)
    run.run(w, cards_file=saved, fetch=fetch, folders=[sites_dir], backend=backend, dry_run=True)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"site": "toy", "id": "2", "url": "https://toy.test/ad/2", "text": "x"}) + "\n"))
    assert cli.main(["judge", "--watch", str(w), *(["--backend", backend] if backend else [])]) == 0
    assert len(calls) == 2 and calls[0] == calls[1]
    assert calls[1][0] == (w / "goal.md").read_text()


def test_cli_judge_watch_refuses_photos_with_the_command_backend(tmp_path):
    w = write_watch(tmp_path / "watch", TOY_WATCH + "photos = 1\n")
    r = cli("judge", "--watch", str(w))
    assert r.returncode == 1 and "photos = 1 needs the endpoint backend" in r.stderr


@pytest.mark.parametrize("extra", [["--goal", "g.md"], ["--command", "x"], ["--timeout", "5"], ["--photos", "1"], ["--model", "m"]])
def test_cli_judge_watch_takes_no_goal_or_model_flags(tmp_path, extra):
    w = write_watch(tmp_path / "watch", TOY_WATCH)
    r = cli("judge", "--watch", str(w), *extra)
    assert r.returncode != 0 and "--watch" in r.stderr


def test_cli_judge_needs_goal_or_watch():
    r = cli("judge")
    assert r.returncode != 0 and "--goal" in r.stderr and "--watch" in r.stderr
