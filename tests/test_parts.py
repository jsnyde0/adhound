import json

import pytest

from adhound import detailing, diffing, filtering, listing, reporting, siteload


def test_siteload_prefers_caller_folder_then_toolkit(sites_dir):
    assert siteload.load("toy", [sites_dir]).listings
    assert siteload.load("kleinanzeigen", [sites_dir]).__name__ == "adhound.sites.kleinanzeigen"
    with pytest.raises(LookupError, match="nosuch"):
        siteload.load("nosuch", [sites_dir])
    with pytest.raises(ValueError):
        siteload.load("../evil", [sites_dir])


def test_list_sets_site_on_every_card(sites_dir, fetch):
    cards = list(listing.list_cards("toy", {"url": "https://toy.test/search"}, fetch, [sites_dir]))
    assert [c["id"] for c in cards] == ["1", "2", "3"]
    assert {c["site"] for c in cards} == {"toy"}


def test_list_overrides_a_site_set_by_the_site_file(tmp_path, fetch):
    (tmp_path / "liar.py").write_text("def listings(source, fetch):\n    yield {'site': 'other', 'id': '1', 'url': 'u'}\n")
    (card,) = listing.list_cards("liar", {"url": "x"}, fetch, [tmp_path])
    assert card["site"] == "liar"


def test_list_rejects_card_without_url(tmp_path, fetch):
    (tmp_path / "bad.py").write_text("def listings(source, fetch):\n    yield {'id': '1'}\n")
    with pytest.raises(ValueError, match="url"):
        list(listing.list_cards("bad", {"url": "x"}, fetch, [tmp_path]))


def test_filter_max_price_and_drop_words():
    cards = [
        {"title": "Steel road bike", "price": "300 €"},
        {"title": "Carbon road bike", "price": "900 €"},
        {"title": "Road bike, DEFEKT", "price": "VB"},
        {"title": "No price at all"},
    ]
    kept = list(filtering.filter_cards(cards, max_price=500, drop_words=["defekt"]))
    assert [c["title"] for c in kept] == ["Steel road bike", "No price at all"]


def test_diff_new_then_unchanged_then_changed():
    cards = [{"site": "toy", "id": "1", "url": "u1", "title": "A", "price": "300 €"}]
    out, state = diffing.diff(cards, {}, today="2026-01-01")
    assert [c["change"] for c in out] == ["new"]
    assert state["toy:1"] == {"price": "300 €", "title": "A", "first_seen": "2026-01-01", "last_seen": "2026-01-01"}
    out, state = diffing.diff(cards, state, today="2026-01-02")
    assert out == [] and state["toy:1"]["last_seen"] == "2026-01-02" and state["toy:1"]["first_seen"] == "2026-01-01"
    cheaper = [dict(cards[0], price="250 €")]
    out, state = diffing.diff(cheaper, state, today="2026-01-03")
    assert out[0]["change"] == "changed" and out[0]["prev"] == {"price": "300 €"}
    assert state["toy:1"]["price"] == "250 €"


def test_diff_passes_a_listing_once_per_run():
    card = {"site": "toy", "id": "1", "url": "u1", "title": "A"}
    out, _ = diffing.diff([card, dict(card)], {}, today="2026-01-01")
    assert len(out) == 1


def test_diff_needs_id():
    with pytest.raises(ValueError, match="id"):
        diffing.diff([{"site": "toy", "url": "u"}], {}, today="2026-01-01")


def test_state_file_round_trip(tmp_path):
    path = tmp_path / "w" / "state.json"
    assert diffing.load_state(path) == {}
    diffing.save_state(path, {"toy:1": {"price": 1}})
    assert diffing.load_state(path) == {"toy:1": {"price": 1}}
    assert json.loads(path.read_text())["version"] == 1


def test_default_detail_adds_text_and_images_not_facts(sites_dir, fetch):
    card = {"site": "toy", "id": "1", "url": "https://toy.test/ad/1"}
    (got,) = detailing.detail_cards([card], fetch, [sites_dir])
    assert got["text"].startswith("# Ad 1\nToy text 1.")
    assert got["images"] == ["https://toy.test/img/1a.jpg", "https://toy.test/img/1b.jpg"]
    assert "facts" not in got


def test_detail_uses_site_detail(tmp_path, fetch):
    (tmp_path / "own.py").write_text(
        "def listings(source, fetch):\n    return []\n\ndef detail(card, fetch):\n    return dict(card, text='own', images=[], facts={'k': 1})\n"
    )
    (got,) = detailing.detail_cards([{"site": "own", "id": "1", "url": "x"}], fetch, [tmp_path])
    assert got["facts"] == {"k": 1}


def test_report_lists_every_card_with_its_text():
    cards = [
        {"site": "toy", "id": "1", "url": "https://toy.test/ad/1", "title": "A", "price": "300 €", "place": "Town", "change": "new", "text": "line one\nline two"},
        {"site": "toy", "id": "2", "url": "https://toy.test/ad/2", "title": "B", "price": "250 €", "change": "changed", "prev": {"price": "300 €"}, "text": "t"},
    ]
    md = reporting.report(cards, title="Toy watch")
    assert md.startswith("# Toy watch\n")
    assert "2 listings (1 new, 1 changed)" in md
    assert "## A" in md and "https://toy.test/ad/1" in md and "line one\nline two" in md
    assert "price was 300 €" in md
    assert "```text\nline one\nline two\n```" in md


def test_report_keeps_ad_headings_inside_the_card():
    md = reporting.report([{"url": "u", "title": "A", "text": "# A\n## 5 €\n```code```"}], title="T")
    outside, fence = [], None
    for line in md.splitlines():
        if fence is None and line.startswith("```"):
            fence = line.rstrip("text")
        elif fence is not None and line == fence:
            fence = None
        elif fence is None:
            outside.append(line)
    assert fence is None and "````text" in md
    assert [line for line in outside if line.startswith("#")] == ["# T", "## A"]


def test_report_with_no_cards_says_zero_new():
    assert "0 listings (0 new, 0 changed)" in reporting.report([], title="T")


def test_report_lists_a_not_read_card_with_its_error():
    cards = [
        {"site": "toy", "id": "1", "url": "u1", "title": "A", "change": "new", "answer": {"verdict": "match", "summary": "s"}},
        {"site": "toy", "id": "2", "url": "u2", "title": "B", "change": "new", "not_read": "FetchFailed: blocked"},
    ]
    md = reporting.report(cards, title="T")
    assert "1 match, 0 maybe, 0 reject, 1 not read" in md and reporting.NOT_READ in md
    assert "## [NOT READ: FetchFailed] B" in md and "Not read: FetchFailed: blocked" in md
    assert reporting.NOT_JUDGED not in md


def test_detail_cards_marks_a_card_whose_detail_raises_and_goes_on(sites_dir, fetch):
    cards = [{"site": "toy", "id": n, "url": f"https://toy.test/ad/{n}"} for n in ("9", "1")]  # ad 9 is not in the fake site
    bad, good = detailing.detail_cards(cards, fetch, [sites_dir])
    assert bad["not_read"] == "KeyError: 'https://toy.test/ad/9'" and "text" not in bad
    assert good["text"].startswith("# Ad 1") and "not_read" not in good


def test_report_not_read_wins_over_answer_and_counts_once():
    card = {"site": "toy", "id": "2", "url": "u2", "title": "B", "change": "new", "not_read": "FetchFailed: x", "answer": {"verdict": "match", "summary": "s"}}
    md = reporting.report([card], title="T")
    assert "## [NOT READ: FetchFailed] B" in md and "Not read: FetchFailed: x" in md
    assert "[match]" not in md and "1 match" not in md and "0 match, 0 maybe, 0 reject, 1 not read" in md


def test_an_import_error_from_a_detail_propagates(tmp_path, fetch):
    (tmp_path / "imp.py").write_text("def listings(s, f):\n    return []\n\n\ndef detail(card, fetch):\n    import no_such_module_xyz\n")
    with pytest.raises(ModuleNotFoundError):
        list(detailing.detail_cards([{"site": "imp", "id": "1", "url": "u"}], fetch, [tmp_path]))
    (tmp_path / "imp2.py").write_text("def listings(s, f):\n    return []\n\n\ndef detail(card, fetch):\n    raise ImportError('synthetic')\n")
    with pytest.raises(ImportError, match="synthetic"):
        list(detailing.detail_cards([{"site": "imp2", "id": "1", "url": "u"}], fetch, [tmp_path]))


def test_a_type_error_from_the_default_detail_is_a_not_read_card(tmp_path, fetch, monkeypatch):
    (tmp_path / "plain.py").write_text("def listings(s, f):\n    return []\n")

    def boom(card, fetch):
        raise TypeError("synthetic")

    monkeypatch.setattr(detailing, "default_detail", boom)
    (out,) = detailing.detail_cards([{"site": "plain", "id": "1", "url": "u"}], fetch, [tmp_path])
    assert out["not_read"] == "TypeError: synthetic"


def test_a_card_arriving_not_read_is_read_afresh(sites_dir, fetch):
    old = {"site": "toy", "id": "1", "url": "https://toy.test/ad/1", "not_read": "Old: stale"}
    (ok,) = detailing.detail_cards([old], fetch, [sites_dir])
    assert "not_read" not in ok and ok["text"].startswith("# Ad 1")
    bad = {**old, "id": "9", "url": "https://toy.test/ad/9"}
    (again,) = detailing.detail_cards([bad], fetch, [sites_dir])
    assert again["not_read"] == "KeyError: 'https://toy.test/ad/9'"


def test_a_card_without_url_is_malformed_input_not_a_not_read_card(sites_dir, fetch):
    with pytest.raises(KeyError, match="url"):
        list(detailing.detail_cards([{"site": "toy", "id": "1"}], fetch, [sites_dir]))
