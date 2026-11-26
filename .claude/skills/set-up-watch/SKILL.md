---
name: set-up-watch
description: Set up a new adhound watch from a search URL the human pastes - interview for the goal file, write the watch folder outside the repo, run a dry run, show the first verdicts, and offer a timer. Use when the human says "watch this search", "set up a watch", "tell me when a ... shows up on <site>", or pastes a listing-site search URL.
---

# Set up a watch

Target: a watch folder **outside this repo** holding `watch.toml` and `goal.md`,
a dry-run report with verdicts the human has seen, and a timer installed only
if the human said yes.

Commands: run from the repo root as `uv run adhound ...` (or plain `adhound`
when it is installed as a tool). `uv run adhound <part> --help` is the
reference for every flag; the README sections "Watch folders" and "Sites" hold
the `watch.toml` keys and the per-site notes.

## 1. Get the search URL and name the site

Ask the human to set their filters in the browser and paste the search URL.
Match its host to a site file in the README's Sites table
(`kleinanzeigen`, `immoweb`, `apple_refurb`, `wg_gesucht`). A host not in the
table needs the `add-site` skill first; say so and stop here.

Read that site's note in the Sites table and apply it now. Immoweb: the site
ignores `provinces=` without error and honours `districts=`; rewrite a
province search to districts before going on.

Tell the human that the site's terms restrict automated access and that
they use adhound at their own risk; point them at the README section "Terms
of the sites". If their URL has a shape that section says the site's
`robots.txt` disallows (Immoweb: `orderBy`; Kleinanzeigen: `preis:` or
sorting), say so and offer to drop that part; the choice is theirs.

Then check the URL lists something. Fetch it once and read the saved cards:

```bash
uv run adhound list <site> "<url>" > /tmp/adhound-list-<short-name>.jsonl
wc -l < /tmp/adhound-list-<short-name>.jsonl
head -3 /tmp/adhound-list-<short-name>.jsonl
```

Every shipped site file reads only the first results page of a search. Ask the
human how many results the site says the search has. If that is more
than the count, a watch sees only the first page: help them narrow the
search (a tighter area, price or category), or split it into several
URLs for `urls`.

Done when: the count is above 0, the first titles fit what the human
searched for, and the site's result total is no more than the count (or
the human has chosen to watch the first page only). A count of 0 or an
error: show the human, fix the URL with them, repeat.

## 2. Pick the watch folder

Ask where to keep it; propose `~/watches/<short-name>/`. It must not sit
inside this repo or any adhound checkout: it holds the human's own search and
goal, and adhound refuses to write state there.

Done when: `realpath <folder>` does not start with the repo root
(`git rev-parse --show-toplevel`), and the folder exists.

## 3. Interview for the goal file

Ask the human, a few questions at a time, for four things:

- **Musts**: what a listing must have to be worth a look. Push each one into
  a single checkable line ("Frame size 56 to 58 cm", not "fits me").
- **Nice to have**: what tips a maybe toward a match.
- **Fair price**: price bands by condition or variant, so the judge can say
  whether an asking price is fair.
- **Red flags**: what makes them walk away (payment before viewing, no
  photos, a missing part).

Write `<folder>/goal.md` with those four headings, in the shape of
`examples/*/goal.md`. Read it back to the human.

Done when: the human has confirmed `goal.md`, and every line under Musts can
be answered yes or no from an ad.

## 4. Write watch.toml

Write `<folder>/watch.toml` from the README's watch.toml section: `site`,
`urls = ["<url>"]`, and `max_price` / `drop_words` when the human named a hard
price cap or words that always mean "not this" (accessories, "defekt",
"search" ads). Copy the `[model]` table from an example; keep
`backend = "command"` unless the human wants an API endpoint (README "Model
backends"). Leave `photos` out with the command backend.

Done when: this check, which loads the watch and goal and fetches nothing,
prints `0 listings` and exits 0 (an error names the bad key; fix it and rerun):

```bash
uv run adhound run <folder> --cards /dev/null --dry-run
```

## 5. Dry run and first verdicts

```bash
uv run adhound run <folder> --dry-run > /tmp/adhound-dry-<short-name>.md
```

It lists, filters, reads and judges every current listing, writes no state,
and prints the report only at the end. Expect roughly 5 to 10 seconds per
listing (3 seconds pacing per ad page plus a model call): 50 listings take
about 7 minutes. Run it in the background or with a long timeout, and tell
the human how long to expect.

The quickest view is the count lines and the verdict headers:

```bash
grep -E '^[0-9]+ (listings|match)|^## \[' /tmp/adhound-dry-<short-name>.md
```

Show the human the counts, then each `match` with its summary; for many
`maybe`s, group them by the must marked `[?]` (often a fact the ad does not
state, such as a move-in date) and offer to go through them. Explain NOT JUDGED and
NOT READ if they appear (README "What a run does").

Done when: the human has seen the verdicts. If they disagree with a verdict,
use the `review-results` skill on that listing before going on.

## 6. Offer the timer

Ask: "Shall I run this watch on a schedule?" Default times are in
`systemd/adhound-watch.timer`.

- **No**: install nothing. Tell them the command for a manual run:
  `uv run adhound run <folder>`.
- **Yes**: copy `systemd/adhound-watch.service` and `.timer` to
  `~/.config/systemd/user/adhound-<short-name>.service` and `.timer`, fill in
  the uv path, this checkout and the watch folder, then
  `systemctl --user daemon-reload && systemctl --user enable --now adhound-<short-name>.timer`.
  The dry run stored nothing, so the first scheduled report lists every
  current listing; later ones list only new or changed ones.
  A user timer runs only while the human is logged in. On a machine where
  they are not (a server, a box they log out of), tell them, and on a yes
  run `loginctl enable-linger "$USER"`.

Done when, for no: `systemctl --user list-timers --all | grep adhound-<short-name>`
prints nothing. For yes: the same command shows the timer with a next run
time, and, where linger was asked for, `loginctl show-user "$USER" -p Linger`
prints `Linger=yes`.

## Hand back

Tell the human: the watch folder path, where reports will appear
(`<folder>/reports/`), the verdict counts of the dry run, and whether a timer
runs.

Done when: your message holds the folder path, the reports path, the
match / maybe / reject counts, and either the timer's next run time or the
manual run command.
