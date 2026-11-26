"""judge, the [model] table, judging inside run, and the ask / judge command lines."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import VERDICT, FakeModel

from adhound import Command, Endpoint, judging, records, run, watch
from adhound.asking import Misfit, _check

CARD = {"site": "toy", "id": "1", "url": "https://toy.test/ad/1", "title": "Steel road bike", "price": "300 €", "text": "Nice bike."}
GOAL = "# Goal: toy\n\n## Musts\n- A road bike\n"


def test_verdict_schema_is_the_parent_shape():
    s = judging.VERDICT_SCHEMA
    assert s["required"] == ["verdict", "summary", "musts", "red_flags", "price_view", "questions"]
    assert s["properties"]["verdict"]["enum"] == ["match", "maybe", "reject"]
    assert s["properties"]["musts"]["items"]["properties"]["status"]["enum"] == ["met", "unmet", "unknown"]
    assert _check(VERDICT, s, s, "") is None


def test_judge_sends_goal_listing_and_schema_and_adds_answer(model):
    out = judging.judge_card(CARD, GOAL, model.backend())
    assert out["answer"] == VERDICT and out["judged_by"] == "fake-1" and out["title"] == CARD["title"]
    p = model.prompts[0]
    assert "- A road bike" in p and "Title: Steel road bike" in p and "Price: 300 €" in p and "Nice bike." in p
    assert model.bodies[0]["response_format"]["json_schema"]["name"] == "Verdict"


def test_a_changed_card_puts_change_and_prev_in_the_prompt(model):
    judging.judge_card({**CARD, "change": "changed", "prev": {"price": "350 €"}}, GOAL, model.backend())
    assert "Change: seen before and changed (changed): price was 350 €" in model.prompts[0]
    judging.judge_card({**CARD, "change": "new"}, GOAL, model.backend())
    assert "Change: new listing" in model.prompts[1]


def test_the_prompt_carries_today(model, tmp_path, sites_dir, fetch):
    import datetime as dt

    judging.judge_card(CARD, GOAL, model.backend(), today=dt.date(2030, 5, 6))
    assert "Today is 2030-05-06." in model.prompts[0]
    w = write(tmp_path / "w", TOY_WATCH)
    run.run(w, work=tmp_path / "work", fetch=fetch, folders=[sites_dir], backend=model.backend(), now=dt.datetime(2031, 1, 2, tzinfo=dt.UTC))
    assert "Today is 2031-01-02." in model.prompts[1]


def test_photos_sends_the_first_n_image_urls(model):
    card = {**CARD, "images": ["https://toy.test/a.jpg", "https://toy.test/b.jpg", "https://toy.test/c.jpg"]}
    judging.judge_card(card, GOAL, model.backend(), photos=2)
    parts = model.bodies[0]["messages"][0]["content"]
    assert [p["image_url"]["url"] for p in parts[1:]] == ["https://toy.test/a.jpg", "https://toy.test/b.jpg"]
    judging.judge_card(card, GOAL, model.backend())
    assert isinstance(model.bodies[1]["messages"][0]["content"], str)


def test_long_ad_text_is_cut(model):
    judging.judge_card({**CARD, "text": "x" * (judging.TEXT_LIMIT + 50)}, GOAL, model.backend())
    assert "x" * judging.TEXT_LIMIT + " [cut]" in model.prompts[0]


def test_judge_cards_keeps_input_order():
    class Echo(FakeModel):
        def __call__(self, request):
            body = json.loads(request.content)
            title = body["messages"][0]["content"].split("Title: ")[1].split("\n")[0]
            self.answer = {**VERDICT, "summary": title}
            return super().__call__(request)

    m = Echo()
    cards = [{**CARD, "id": str(n), "title": f"T{n}"} for n in range(9)]
    assert [c["answer"]["summary"] for c in judging.judge_cards(cards, GOAL, m.backend())] == [f"T{n}" for n in range(9)]


# --- the [model] table ---

WATCH = 'site = "toy"\nurls = ["https://toy.test/search"]\n'


def write(folder: Path, body: str, goal: str | None = GOAL) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "watch.toml").write_text(body)
    if goal is not None:
        (folder / "goal.md").write_text(goal)
    return folder


def test_model_table_defaults_to_the_claude_command(tmp_path):
    w = watch.load(write(tmp_path, WATCH))
    backend = w.model.make()
    assert isinstance(backend, Command) and backend.argv[:2] == ("claude", "-p") and "{schema}" in backend.argv
    assert w.model.timeout == 120


def test_model_table_builds_the_endpoint_and_the_override_picks_the_other(tmp_path, monkeypatch):
    monkeypatch.setenv("TOY_BASE", "https://router.test/v1")
    body = WATCH + '[model]\nbackend = "command"\nbase_url_env = "TOY_BASE"\nmodel = "m"\napi_key_env = "TOY_KEY"\ntimeout = 30\n'
    w = watch.load(write(tmp_path, body))
    assert isinstance(w.model.make(), Command)
    assert w.model.make("endpoint") == Endpoint(base_url="https://router.test/v1", model="m", api_key_env="TOY_KEY")
    assert w.model.timeout == 30


@pytest.mark.parametrize(
    "table, match",
    [
        ('colour = "red"\n', "unknown key.*colour"),
        ('backend = "magic"\n', "backend"),
        ("command = []\n", "command"),
        ("timeout = 0\n", "timeout"),
        ('model = ""\n', "model"),
    ],
)
def test_model_table_fails_loud(tmp_path, table, match):
    with pytest.raises(ValueError, match=match):
        watch.load(write(tmp_path, WATCH + "[model]\n" + table))


@pytest.mark.parametrize(
    "table, match",
    [
        ('model = "m"\napi_key_env = "K"\n', "base_url"),
        ('base_url = "https://x.test"\nbase_url_env = "B"\nmodel = "m"\napi_key_env = "K"\n', "base_url"),
        ('base_url = "https://x.test"\napi_key_env = "K"\n', "model"),
        ('base_url_env = "TOY_UNSET_BASE"\nmodel = "m"\napi_key_env = "K"\n', "TOY_UNSET_BASE"),
    ],
)
def test_endpoint_backend_needs_its_settings(tmp_path, monkeypatch, table, match):
    monkeypatch.delenv("TOY_UNSET_BASE", raising=False)
    w = watch.load(write(tmp_path, WATCH + "[model]\n" + table))
    with pytest.raises(ValueError, match=match):
        w.model.make("endpoint")


def test_a_watch_without_a_goal_file_cannot_run(tmp_path, sites_dir, fetch, model):
    w = write(tmp_path / "w", WATCH, goal=None)
    with pytest.raises(ValueError, match="no goal file"):
        run.run(w, work=tmp_path / "work", fetch=fetch, folders=[sites_dir], backend=model.backend())
    assert not (tmp_path / "work").exists()


# --- judging inside run ---

TOY_WATCH = WATCH + "max_price = 500\ndrop_words = [\"defekt\"]\n"


def test_run_judges_every_fresh_listing_and_the_rerun_judges_nothing(tmp_path, sites_dir, fetch, model):
    w = write(tmp_path / "w", TOY_WATCH)
    first = run.run(w, work=tmp_path / "work", fetch=fetch, folders=[sites_dir], backend=model.backend())
    assert [c["answer"] for c in first.cards] == [VERDICT] and len(model.bodies) == 1
    text = first.report_path.read_text()
    assert "## [maybe] Steel road bike" in text and "**maybe**: Toy verdict." in text and "- [yes] A road bike: road bike" in text
    assert "1 maybe" in text and "Frame size?" in text
    with open(first.report_path.with_suffix(".jsonl")) as f:
        assert [c["answer"] for c in records.read(f)] == [VERDICT]
    second = run.run(w, work=tmp_path / "work", fetch=fetch, folders=[sites_dir], backend=model.backend())
    assert second.cards == [] and len(model.bodies) == 1


def test_run_dry_run_judges_but_writes_no_state(tmp_path, sites_dir, fetch, model):
    w = write(tmp_path / "w", TOY_WATCH)
    result = run.run(w, work=tmp_path / "work", fetch=fetch, folders=[sites_dir], backend=model.backend(), dry_run=True)
    assert result.report_path is None and "[maybe]" in result.report and len(model.bodies) == 1
    assert not (tmp_path / "work").exists()


def test_a_misfit_verdict_fails_only_its_card_and_leaves_it_unseen(tmp_path, sites_dir, fetch):
    bad = FakeModel(answer={"verdict": "great"})
    w = write(tmp_path / "w", TOY_WATCH)
    result = run.run(w, work=tmp_path / "work", fetch=fetch, folders=[sites_dir], backend=bad.backend())
    assert [c["not_judged"].split(":")[0] for c in result.cards] == ["misfit"] and "answer" not in result.cards[0]
    assert "[NOT JUDGED: misfit]" in result.report_path.read_text()
    assert json.loads((tmp_path / "work" / "state.json").read_text())["seen"] == {}


def test_run_backend_by_name_uses_the_watch_table(tmp_path, sites_dir, fetch):
    fake = tmp_path / "fake_model.py"
    fake.write_text("import json, sys\nsys.stdin.read()\nprint(json.dumps(" + repr(VERDICT) + "))\n")
    body = TOY_WATCH + f"[model]\ncommand = [{json.dumps(sys.executable)}, {json.dumps(str(fake))}]\n"
    w = write(tmp_path / "w", body)
    result = run.run(w, work=tmp_path / "work", fetch=fetch, folders=[sites_dir], backend="command")
    assert [c["answer"] for c in result.cards] == [VERDICT]
    with pytest.raises(ValueError, match="endpoint backend"):
        run.run(w, work=tmp_path / "work2", fetch=fetch, folders=[sites_dir], backend="endpoint")


# --- the command lines ---


def cli(*args, stdin=""):
    return subprocess.run([sys.executable, "-m", "adhound.cli", *args], input=stdin, capture_output=True, text=True)


@pytest.fixture
def fake_command(tmp_path):
    script = tmp_path / "fake_model.py"
    script.write_text(
        "import json, sys\nprompt = sys.stdin.read()\n"
        "answer = " + repr(VERDICT) + "\n"
        "answer['summary'] = 'saw goal' if '- A road bike' in prompt else 'no goal'\n"
        "print(json.dumps({'type': 'result', 'is_error': False, 'result': '', 'structured_output': answer}))\n"
    )
    return f"{sys.executable} {script}"


def test_cli_judge_reads_cards_and_writes_judged_cards(tmp_path, fake_command):
    goal = tmp_path / "goal.md"
    goal.write_text(GOAL)
    out = cli("judge", "--goal", str(goal), "--command", fake_command, stdin=json.dumps(CARD) + "\n")
    assert out.returncode == 0, out.stderr
    [card] = list(records.read(out.stdout.splitlines()))
    assert card["answer"]["summary"] == "saw goal" and card["id"] == "1"


def test_cli_ask_prints_the_five_fields(tmp_path, fake_command):
    schema = tmp_path / "schema.json"
    schema.write_text(json.dumps(judging.VERDICT_SCHEMA))
    out = cli("ask", "--schema", str(schema), "--command", fake_command, stdin="Judge - A road bike")
    assert out.returncode == 0, out.stderr
    result = json.loads(out.stdout)
    assert set(result) == {"answer", "raw", "usage", "model", "seconds"} and result["answer"]["summary"] == "saw goal"


def test_cli_misfit_is_one_line_and_exit_1(tmp_path):
    schema = tmp_path / "schema.json"
    schema.write_text(json.dumps(judging.VERDICT_SCHEMA))
    out = cli("ask", "--schema", str(schema), "--command", f"{sys.executable} -c 'print(1)'", stdin="p")
    assert out.returncode == 1 and out.stderr.startswith("adhound ask: the model's reply did not fit Verdict") and "Traceback" not in out.stderr


def test_cli_endpoint_flags_missing_a_setting_is_one_line(tmp_path):
    schema = tmp_path / "schema.json"
    schema.write_text("{}")
    out = cli("ask", "--schema", str(schema), "--backend", "endpoint", "--model", "m", stdin="p")
    assert out.returncode == 1 and "needs" in out.stderr and "Traceback" not in out.stderr


def test_cli_unknown_site_prints_siteloads_sentence_unprefixed(tmp_path):
    out = cli("list", "nosuchsite", "https://toy.test/s", "--sites", str(tmp_path))
    assert out.returncode == 1
    assert out.stderr.startswith("adhound list: no site file 'nosuchsite'") and "missing" not in out.stderr


def test_cli_a_card_missing_a_key_still_reads_missing():
    out = cli("report", stdin='{"site": "toy"}\n')
    assert out.returncode == 1 and out.stderr.strip() == "adhound report: missing 'url'"


def test_ask_and_judge_need_only_the_base_install():
    code = (
        "import sys\n"
        "for m in ('bs4', 'fetch_ladder'): sys.modules[m] = None\n"
        "import adhound, adhound.judging, adhound.watch\n"
        "from adhound import ask, Retry, Endpoint, Command\n"
        "print('ok')\n"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert out.returncode == 0 and out.stdout == "ok\n", out.stderr
    deps = __import__("tomllib").loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())["project"]["dependencies"]
    assert [d.split(">")[0].split("=")[0] for d in deps] == ["httpx"]


def test_cli_judge_passes_a_not_read_card_through_untouched_without_calling_the_model(tmp_path):
    goal = tmp_path / "goal.md"
    goal.write_text(GOAL)
    spent = tmp_path / "spent"
    script = tmp_path / "never.py"
    script.write_text(f"import pathlib, sys\nsys.stdin.read()\npathlib.Path({str(spent)!r}).write_text('called')\nsys.exit(1)\n")
    unread = {**CARD, "id": "2", "not_read": "RuntimeError: synthetic"}
    out = cli("judge", "--goal", str(goal), "--command", f"{sys.executable} {script}", stdin=json.dumps(unread) + "\n")
    assert out.returncode == 0, out.stderr
    assert list(records.read(out.stdout.splitlines())) == [unread] and not spent.exists()


def test_judge_help_says_not_read_cards_pass_through_unjudged():
    assert "not-read cards pass through unjudged" in " ".join(cli("judge", "--help").stdout.split()).lower()


# --- an answer that fits the schema but carries no judgment ---

FILLER = {"verdict": "maybe", "summary": "placeholder", "price_view": "placeholder", "musts": [], "red_flags": [], "questions": []}


def test_the_verdict_schema_carries_no_minitems_and_the_prompt_states_the_rule(model):
    judging.judge_card(CARD, GOAL, model.backend())
    assert "minItems" not in json.dumps(model.bodies[0]["response_format"])
    assert "never none" in model.bodies[0]["messages"][-1]["content"] or "never none" in json.dumps(model.bodies[0]["messages"])


def test_an_answer_with_no_musts_is_a_misfit():
    with pytest.raises(Misfit, match="musts") as e:
        judging.judge_card(CARD, GOAL, FakeModel(answer=FILLER).backend())
    assert json.loads(e.value.raw) == FILLER


def test_a_filler_answer_on_every_try_leaves_the_card_unseen_and_the_next_real_answer_is_kept(tmp_path, sites_dir, fetch):
    w = write(tmp_path / "w", TOY_WATCH)
    first = run.run(w, work=tmp_path / "work", fetch=fetch, folders=[sites_dir], backend=FakeModel(answer=FILLER).backend())
    assert [c["not_judged"].split(":")[0] for c in first.cards] == ["misfit"] and "answer" not in first.cards[0]
    assert "[NOT JUDGED: misfit]" in first.report_path.read_text() and "placeholder" not in first.report_path.read_text()
    assert json.loads((tmp_path / "work" / "state.json").read_text())["seen"] == {}
    good = FakeModel()
    second = run.run(w, work=tmp_path / "work", fetch=fetch, folders=[sites_dir], backend=good.backend())
    assert [c["answer"] for c in second.cards] == [VERDICT] and len(good.bodies) == 1
    assert records.key(second.cards[0]) in json.loads((tmp_path / "work" / "state.json").read_text())["seen"]
