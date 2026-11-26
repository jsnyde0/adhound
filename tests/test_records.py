import io

import pytest

from adhound import records


def test_read_write_round_trip_keeps_unknown_fields():
    lines = '{"site": "toy", "id": "1", "url": "https://x.test/1", "extra": {"a": 1}}\n\n{"site": "toy", "id": "2", "url": "u"}\n'
    got = list(records.read(io.StringIO(lines)))
    assert got[0]["extra"] == {"a": 1}
    out = io.StringIO()
    records.write(got, out)
    assert list(records.read(io.StringIO(out.getvalue()))) == got


def test_read_rejects_non_object_line():
    with pytest.raises(ValueError, match="line 1"):
        list(records.read(io.StringIO("[1, 2]\n")))


def test_key_is_site_colon_id_and_needs_both():
    assert records.key({"site": "toy", "id": "7"}) == "toy:7"
    with pytest.raises(ValueError, match="id"):
        records.key({"site": "toy", "url": "u"})


@pytest.mark.parametrize(
    "price, want",
    [
        (450, 450.0),
        ("450 €", 450.0),
        ("1.200 € VB", 1200.0),
        ("€1,150 (+ €75)", 1150.0),
        ("12,50 €", 12.5),
        ("VB", None),
        ("Zu verschenken", None),
        (None, None),
        ("", None),
    ],
)
def test_price_value(price, want):
    assert records.price_value(price) == want


def test_a_closed_reader_ends_a_part_quietly(tmp_path):
    """`adhound filter | head -1`: the reader is gone; no traceback, exit 0."""
    import os
    import subprocess
    import sys

    feed = tmp_path / "cards.jsonl"
    feed.write_text('{"site": "s", "id": "1", "url": "u", "title": "t"}\n' * 3)
    read_end, write_end = os.pipe()
    os.close(read_end)
    with feed.open() as stdin:
        done = subprocess.run([sys.executable, "-m", "adhound.cli", "filter"], stdin=stdin, stdout=write_end, stderr=subprocess.PIPE, text=True, timeout=30)
    os.close(write_end)
    assert (done.returncode, done.stderr) == (0, "")
