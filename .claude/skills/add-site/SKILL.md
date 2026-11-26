---
name: add-site
description: Add a site file so adhound can watch a listing site it does not know yet, or repair a site file whose runs started failing. Browser ground truth first, then fetch-ladder, the site file, a count check against the browser, and a synthetic fixture with a replay test. Use when the human wants to watch a site not in the README's Sites table, or a report shows NOT READ or a list error for every listing of a site.
---

# Add a site

Target: a site file whose `adhound list` count matches what the browser shows
for the same search URL, whose ad text carries the facts the ad page shows,
and a replay test on a synthetic fixture that passes.

Commands run from the repo root. `uv run adhound <part> --help` and
`uv run fetch-ladder --help` are the reference for flags.

Two rules for the whole run:

- **The browser is the ground truth.** Compare with what a person sees, not
  with what you expect the page to hold.
- **Nothing real goes into the repo.** Fixtures are synthetic: real page
  structure, made-up text, names, ids, prices and image URLs.

## 0. Where the site file goes

- **In this repo** (default, to share the site): `src/adhound/sites/<name>.py`,
  a fixture under `tests/fixtures/`, a test `tests/test_<name>.py`, and a row
  in the README's Sites table.
- **Private**: `<watch folder>/sites/<name>.py`. A watch finds it there by
  itself; for single parts pass `--sites <watch folder>/sites`. Skip steps 5
  and 6: both write to this repo (a fixture and test, the public README).

`<name>` is a lowercase Python identifier (`immoweb`, `wg_gesucht`). Repair of
an existing site file starts at step 1 too.

Done when: you and the human agree on the name and the place.

## 1. Browser ground truth

Open the search URL in a real browser (a browser automation tool if you have
one; otherwise ask the human to open it and tell you what they see). Note:

- how many listings the first results page shows, and the first and last titles;
- how paging works (page links, "load more", a page parameter in the URL);
- for two ad pages: title, price, place, the main facts, and the number of photos.

Done when: those notes are written down in this session (not in the repo).

## 2. Find where the listings sit in the fetched page

```bash
uv run fetch-ladder "<search url>" --climb --json --gap 3 > /tmp/site-search.json
```

Pass `--gap 3` on every direct `fetch-ladder` call: its own default is 1 s,
and the README promises 3 s between two requests to one site.

The printed `rung` is the client that worked; fetch-ladder remembers it for
the host, so the site file needs no fetch settings. Search the raw `body` for
a title from step 1. Listings sit either in HTML elements (one per card, like
`wg_gesucht`), or in JSON inside the page (a script variable or an attribute,
like `immoweb` and `apple_refurb`). JSON is the sturdier source when it
exists. Do the same for one ad page.

A page whose body does not hold the listings at all (filled in by script
calls only): find the request the browser makes for them and fetch that URL
instead. If none works without a login, stop and tell the human the site
cannot be read this way.

Done when: you know, for the search page and the ad page, which element or
JSON key holds each field.

## 3. Write the site file

The contract (`adhound/siteload.py` loads it by name):

```python
def listings(source: dict, fetch):
    """Yield one card per listing of source["url"]."""
    # fetch(url, form=None) -> the page body as a string (raises on failure)
    # yield {"id": "...", "url": "https://...", "title": "...", "price": ..., "place": "..."}

def detail(card: dict, fetch) -> dict:   # optional
    """Return the card plus "text" (plain text for the model) and "images" (URLs)."""
```

- `url` is required on every card, and `id` is needed to tell new from seen:
  use the site's own listing id. `title`, `price` and `place` are optional:
  leave out a field the site does not show. Never set `site`; adhound sets it.
- Fail loud: when the page lacks the structure you expect (a block page, a
  changed layout), raise `ValueError` naming the site and URL. Never yield
  zero cards quietly.
- Empty search: yield nothing and print one stderr note
  (`<name>: no results for this search: <url>`) only on a positive marker in
  the page that goes with the browser's no-results view (a "(0)" count, an
  empty-results block, a zero result-count field). Find it by opening a search
  with no results in step 1. Missing cards alone are not that marker: raise.
  Marker beside cards: raise.
- Paging: loop with `for page in adhound.pages.bounded("<name>", "search pages"):`
  so a listing that never ends fails instead of hanging. For a "next" link:
  fetch the page, yield its cards, then `break` when the next link is
  missing, else set the URL to the link (made absolute with `urljoin`).
- Start without `detail`: adhound then fetches the card URL and keeps the
  page's main region as text. Run step 4's report once and read that text.
  Write `detail` only when it misses facts or carries clutter (related
  listings, breadcrumbs). Build it with the helpers in `adhound.pages`; read
  their docs with `uv run python -c "import adhound.pages as p; help(p)"`.
  `scope(soup, name, block, title, drop=...)` takes the selector of the
  ad's main block and of a title element inside it, and removes the `drop`
  matches from the page itself: collect image URLs or anything outside the
  block before you call it.
- Model your file on the closest shipped one: `apple_refurb.py` (JSON, list
  only), `immoweb.py` (JSON, list and detail), `wg_gesucht.py` (HTML, list and
  detail).

Done when: `uv run adhound list <name> "<search url>" | head -1` prints a card
with `id`, `url`, `title` and `price`.

## 4. Compare with the browser

An in-repo site file is found by name; a private one needs
`--sites <watch folder>/sites` on `list` and `detail`.

```bash
uv run adhound list <name> "<search url>" | wc -l
uv run adhound list <name> "<search url>" | head -2 | uv run adhound detail | uv run adhound report
```

Compare the count, first and last titles with step 1, and the two ad texts
with the ad pages you read. A right count can hide a wrong field, so check
prices and places card by card on the first few.

Done when: the count equals the browser's, or each difference has a cause
you can name (a sponsored card, a listing outside the search); and each ad
text holds the price, place and main facts the ad page shows.

## 5. Synthetic fixture and replay test (in-repo only)

Save the pages, then make them synthetic:

```bash
uv run fetch-ladder "<search url>" --gap 3 > /tmp/<name>_search.html
uv run fetch-ladder "<ad url>" --gap 3 > /tmp/<name>_ad.html
```

Cut each down to the structure your site file reads, with two or three cards,
and replace every real value with a toy one (titles, names, phone numbers,
addresses, ids, prices, image hosts such as `img.toy.test`). Save them as
`tests/fixtures/<name>_search.html` and `tests/fixtures/<name>_ad.html`.

`fetch-ladder` prints the raw body on stdout (its `rung:` line goes to
stderr). For a paged site, keep two pages as two fixtures.

Write `tests/test_<name>.py` in the shape of `tests/test_wg_gesucht.py`:
feed a fixture to `listings` through a fake `fetch` (for paging, a fake that
picks the fixture by URL), assert the exact cards;
one test that a page without listings raises; with an empty-search marker, a
synthetic `tests/fixtures/<name>_search_empty.html` that yields no cards and
the note, and one test that the marker beside cards raises; and, with
`detail`, one test of the ad text and images.

Done when: `uv run pytest tests/test_<name>.py -q` and `uv run pytest -q`
both pass, and grepping the fixtures for three real titles or names from the
live pages finds nothing.

## 6. Document it (in-repo only)

Add the site to the README's Sites table with one note a watch-setter needs
(what to paste, a URL parameter that misbehaves). Add a paragraph on the
site's terms to the README's terms section, quoting what its terms say about
automated access (or that the site has no terms page), update that section's
count of sites, and tell the human to read it: that section speaks in their
name. Optionally add a toy watch under `examples/<subject>-<name>/`.

Done when: the README names the site in both places, and the human has been
told the terms paragraph waits for their read.

## Hand back

Tell the human: the site file path, the browser count against the
`adhound list` count, the test file, and anything the site file cannot read.

Done when: your message holds the site file path, both counts (or each
named difference), the test file with its pass line (or, for a private
site file, that steps 5 and 6 were skipped), and each fact or page the site
file cannot read (or "none").
