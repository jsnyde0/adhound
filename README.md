# adhound

adhound watches listing sites (classifieds, real estate, a shop's refurbished
corner), passes on listings that are new or changed since the last run, and has
a model judge each one against a goal file you write in Markdown. You get a
Markdown report: every new listing with a verdict (`match`, `maybe` or
`reject`), the musts it meets or misses, red flags, and its full ad text.

You run it from an agent session. The repo ships three agent skills (set up a
watch, add a site, review results) and every command has a `--help`. There is
no web UI and no wizard.

## Parts

One command, `adhound`, with small parts that each do one job. They read and
write JSON lines: one listing per line. Each part works alone in a shell pipe;
`adhound run` chains them for a watch folder.

| Part | Job | Knows the site? |
|---|---|---|
| `adhound list <site> <url>` | search URL in, listing cards out | yes (site file) |
| `adhound filter` | drop cards by price or words | no |
| `adhound diff --state F` | pass on only new or changed cards | no |
| `adhound detail` | add full ad text and image URLs | yes (site file, or a generic default) |
| `adhound text` | HTML in, clean text out | no |
| `adhound ask --schema F` | prompt in, answer fitting a JSON schema out | no |
| `adhound judge --goal F` or `--watch W` | cards in, cards with a verdict out | no |
| `adhound report` | cards in, Markdown report out | no |
| `adhound run <watch-folder>` | list, filter, diff, detail, judge, report | no |

`adhound <part> --help` is the reference for every flag.

Example pipe, without a watch folder:

```bash
adhound list kleinanzeigen "<search URL>" | adhound filter --max-price 400 \
  | adhound detail | adhound judge --goal goal.md | adhound report > report.md
```

The line format (fields `site`, `id`, `url`, `title`, `price`, `place`,
`change`, `prev`, `text`, `facts`, `images`, `answer`; parts pass unknown
fields on) may still change before version 1.0.

## Install

Python 3.13 or newer, and [uv](https://docs.astral.sh/uv/).

There are two installs:

- **Base**: the record helpers plus `ask` and `judge`. Its only dependency is
  `httpx`. Use it when you only call a model on text you already have.
- **`scrape` extra**: adds `list`, `filter`, `diff`, `detail`, `text`, `report`
  and `run`. It brings [fetch-ladder](https://github.com/jsnyde0/fetch-ladder)
  and `beautifulsoup4`. Watching a site needs this extra.

```bash
# from a checkout of this repo
git clone https://github.com/jsnyde0/adhound && cd adhound
uv sync --extra scrape
uv run adhound --help

# or as a tool on your PATH
uv tool install "adhound[scrape] @ git+https://github.com/jsnyde0/adhound"
adhound --help
```

Want an agent to run adhound for you? Use the checkout. The agent skills and
`AGENTS.md` live in this repo, and an agent finds them only when its session is
opened inside the checkout. The tool install brings the commands alone.

A part that needs the extra and does not have it says so and exits 1.

## Five-minute start with a toy example

Before you point adhound at a real site, read
[Terms of the sites](#terms-of-the-sites-and-using-this-at-your-own-risk) below.

`examples/` holds four toy watches. Their subjects are made up; change the
search URL and the goal file to make one yours.

| Example | Site |
|---|---|
| `examples/road-bike-kleinanzeigen` | Kleinanzeigen (Germany, classifieds) |
| `examples/flat-ghent-immoweb` | Immoweb (Belgium, real estate) |
| `examples/tablet-apple-refurb` | Apple refurbished store (Germany) |
| `examples/room-leipzig-wg-gesucht` | WG-Gesucht (Germany, shared flats) |

```bash
# look first: judge, but write no state and print the report
# (a couple of minutes for ~20 listings; it prints nothing until the report)
uv run adhound run examples/road-bike-kleinanzeigen --dry-run

# for real: state and reports go to a work folder outside the repo
uv run adhound run examples/road-bike-kleinanzeigen --work /tmp/adhound/bike
uv run adhound run examples/road-bike-kleinanzeigen --work /tmp/adhound/bike   # nothing new now
```

The default model backend runs the `claude` command line on your own
subscription, so the first run needs `claude` on your PATH and logged in. See
[Model backends](#model-backends) for an API endpoint instead.

## Watch folders

A watch is a folder holding two files. Keep your own watch folders **outside
this repo** (for example `~/watches/<name>/`): they hold what you search for,
and adhound refuses to write state or reports inside its own checkout.

```
~/watches/road-bike/
  watch.toml     what to fetch and where the model call goes
  goal.md        what you look for, in plain Markdown
  sites/         optional: your own site files (see "Add a site")
  state.json     written by adhound run: listings already seen
  reports/       written by adhound run: <UTC time>.md and <UTC time>.jsonl
```

### watch.toml

```toml
site = "kleinanzeigen"               # a site file name (see Sites)
urls = ["https://..."]               # one or more search URLs pasted from the browser
max_price = 400                      # optional: drop cards priced above this
drop_words = ["defekt", "frame"]     # optional: drop cards whose title holds one (any case);
                                     #   a run filters before reading ad pages, so ad text is not checked
photos = 0                           # optional: image URLs per listing sent to the model
                                     #   (endpoint backend only; leave 0 with the command backend)

[model]                              # optional: where the judge's model call goes
backend = "command"                  # "command" (default) or "endpoint"
command = ["claude", "-p", "..."]    # optional: the command backend's command line
base_url_env = "ADHOUND_BASE_URL"    # endpoint: env variable holding the base URL (or base_url = "...")
model = "openai/gpt-4o-mini"         # endpoint: model name
api_key_env = "ADHOUND_API_KEY"      # endpoint: env variable holding the API key
timeout = 120                        # optional: seconds per model call
```

Unknown keys fail loud, with the list of known keys. The endpoint keys are
unused while `backend = "command"`, so a watch can keep both ready.

### goal.md

Four headings work well: **Musts**, **Nice to have**, **Fair price** and
**Red flags**. Write each must as one checkable line ("Two bedrooms or more"),
because the judge reports each must as met, unmet or unknown, with evidence.
A goal file must state at least one must. A verdict that checks no must counts
as a failed answer, so its ad shows NOT JUDGED and is judged again on the next
run.
See `examples/*/goal.md`.

### What a run does

`adhound run <watch-folder>` lists the first results page of every search
URL, drops cards by `max_price` and by `drop_words` in the title, keeps only listings that are new or whose price
or title changed since the last run, fetches each one's ad page, judges it
against `goal.md`, and writes `reports/<UTC time>.md` plus
`reports/<UTC time>.jsonl` (the judged cards). State is saved only when the
whole run succeeded, so a failed run is simply repeated next time.

Two marks in a report need knowing:

- **NOT JUDGED**: the model's reply did not fit the verdict schema. That
  listing is judged again on the next run.
- **NOT READ**: the ad page could not be read; the error is shown. That listing
  is read again on the next run. When every listing of a run is NOT READ, the
  report is still written and the run exits 1.

Flags (`adhound run --help`): `--work DIR` puts state and reports elsewhere;
`--dry-run` judges but writes nothing and prints the report; `--backend`
switches backend for one run; `--cards FILE` re-runs on saved cards instead of
fetching.

### Running on a schedule

`systemd/` holds a systemd user service and timer for one watch. Copy
them, fill in the paths in the service file, and enable the timer:

```bash
mkdir -p ~/.config/systemd/user
cp systemd/adhound-watch.{service,timer} ~/.config/systemd/user/
# fill in uv, the checkout and the watch folder in ~/.config/systemd/user/adhound-watch.service
systemctl --user daemon-reload
systemctl --user enable --now adhound-watch.timer
systemctl --user list-timers adhound-watch.timer   # shows the next run
```

Scheduled runs are unattended: no command asks anything mid-run.

A user timer runs only while you are logged in. On a machine where you are
not (a server, a box you log out of), let your user services run without a
login, once:

```bash
loginctl enable-linger "$USER"
loginctl show-user "$USER" -p Linger   # prints Linger=yes
```

## Model backends

The judge calls a model once per new listing, up to four at a time.

- **command** (default): runs a command that reads the prompt on stdin and
  prints JSON. The default is `claude -p` with the haiku model, on your Claude
  subscription; no API key needed. Set `command` in `[model]` to use another
  model or another CLI. The command backend sends no images.
- **endpoint**: any OpenAI-compatible API (OpenAI, OpenRouter, a router such as
  Requesty, a local server). Set `base_url` or `base_url_env`, `model` and
  `api_key_env`; the key is read from that environment variable and never
  written anywhere. A key holding whitespace or control characters (a
  trailing newline from a pasted file, say) is refused before any request.
  Use this backend for `photos > 0`.

Model choice matters. On the toy examples a small model made clear mistakes on
musts (calling a must met when the ad said otherwise). If verdicts look wrong,
try a stronger model before rewriting the goal file.

`adhound ask` is the same model call without the judge preset: give it a
prompt on stdin and a JSON Schema file, get an answer that fits the schema or
an error. An answer that does not fit is never repaired or re-asked.

## Sites

| Site file | Site | What it reads | Notes |
|---|---|---|---|
| `kleinanzeigen` | kleinanzeigen.de | first page of a search, ad pages with seller facts | The appended "results in other places" section of a search is skipped. Seller facts close the ad text as a `## Seller` block: Commercial seller, Seller status, Account active since, Rating, Reviews, Ads online |
| `immoweb` | immoweb.be | first page of a search, listing pages | Narrow a search with `districts=` in the URL; `provinces=` is silently ignored by the site |
| `apple_refurb` | apple.com refurbished store | one refurbished category page (the whole page) | List only: the store has no ad text; detail reads the product page generically |
| `wg_gesucht` | wg-gesucht.de | first page of a search, ad pages | Shipped with a toy example and replay tests; not yet proven on a long-running real watch |

Paste a search URL exactly as the browser shows it after you set your filters.
Every shipped site file reads only the first results page of a search: narrow a
search that has more results than one page shows, or split it into several
`urls`.

A site file you write yourself goes in a `sites/` folder: in the watch folder,
in the folder you run from, or wherever `--sites DIR` points. The agent skill
"add a site" walks it through.

## Agent skills

| Skill | Use when |
|---|---|
| `.claude/skills/set-up-watch` | you want to watch a new search |
| `.claude/skills/add-site` | the site you want is not in the table above |
| `.claude/skills/review-results` | you read a report and a verdict was wrong |

Open an agent session (Claude Code, Codex, Pi) in this repo and ask for one by
name, e.g. "set up a watch for this search: <URL>". The same skills are linked
under `.agents/skills/` for agents that look there.

## Terms of the sites, and using this at your own risk

**Read this before you use adhound on any site.** The terms of all four sites
it ships for restrict automated access or copying of their content. Using
adhound may breach those terms. It is your responsibility to check whether
your use is allowed. The authors accept no liability for damages or legal
consequences. Use is at your own risk. Any unlawful use is prohibited.

What each site's terms say (read 2026-11-21; terms change, so read them
yourself):

- **Kleinanzeigen** ([Nutzungsbedingungen](https://themen.kleinanzeigen.de/nutzungsbedingungen/), § 5):
  forbids using "Crawler, Spider, Scraper oder andere automatisierte
  Mechanismen" to access the service and collect content without
  Kleinanzeigen's express written consent. It also forbids overloading the
  service and copying its content or other users' ads beyond normal use.
  Kleinanzeigen says it blocks access in part to protect its users.
- **Immoweb** ([terms of use](https://www.immoweb.be/en/page/terms-of-use)):
  "expressly prohibits the automated or systematic reading or copying of the
  Platform in whole or in part", by any technical means including scraping,
  and opts out of text and data mining. It also forbids extracting or reusing
  a substantial part of its content.
- **Apple refurbished store** ([website terms](https://www.apple.com/legal/internet-services/terms/site.html)):
  forbids any "page-scrape", "robot", "spider" or other automatic means to
  access, copy or monitor any portion of the site, and reserves the right to
  bar such activity.
- **WG-Gesucht** ([AGB](https://www.wg-gesucht.de/agb.html), as of October 2025):
  names no scraping or bots, but allows copying the portal's listings only
  with prior consent and forbids activity that impairs the portal.

The sites' `robots.txt` files also disallow some search URL shapes for
crawlers (read 2026-11-22):

- [Kleinanzeigen robots.txt](https://www.kleinanzeigen.de/robots.txt):
  price-filtered (`/preis:`) and sorted (`/sortierung:`) searches, among
  others.
- [Immoweb robots.txt](https://www.immoweb.be/robots.txt): searches with
  `orderBy`, among others.

adhound does not read `robots.txt`.

What adhound does, by default:

- **Slow pacing**: at least 3 seconds between two requests to the same site.
  A watch fetches its search pages, then only the ad pages of listings that
  are new or changed since the last run.
- **Escalating fetch**: pages are fetched with fetch-ladder. When a plain
  request is refused, it tries clients that present themselves as a common
  browser, then a hosted page reader (Jina, keyless by default; Firecrawl with
  your key; at most 10 hosted calls a day on your machine), and remembers per site which one
  worked. A site's challenge page counts as a failure: it solves no captchas
  and rotates no proxies.
- **Never logs in.** It reads only pages anyone can open without an account.
- **Never contacts sellers** and never posts anything.
- **Keeps what it reads private**: state and reports stay in your own watch
  folder. adhound does not republish listings.

No site in this repo has given consent to automated access. If a site
operator asks for its site file to be removed, it will be removed.

## Developing

```bash
uv sync --extra scrape
uv run pytest -q
```

Tests never touch the network: site files are tested by replaying saved pages
from `tests/fixtures/`. Fixtures are synthetic or scrubbed; never commit a real
ad's text, a seller's name, or your own search.

## Licence

MIT. See `LICENSE`.
