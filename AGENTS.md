# Agent Instructions

adhound watches listing sites and has a model judge new listings against a
goal file. You operate it for a human through commands; you never need its
source to learn a command.

## Using adhound

- Commands: `uv run adhound --help` and `uv run adhound <part> --help` are
  the reference. Run them from the repo root.
- Concepts, `watch.toml` keys, model backends, sites and their quirks:
  `README.md`.
- Skills, one per job:
  - set up a watch from a pasted search URL: `.claude/skills/set-up-watch/SKILL.md`
  - add or repair a site file: `.claude/skills/add-site/SKILL.md`
  - review a report and tighten a goal file: `.claude/skills/review-results/SKILL.md`
- A human's watch folders, goals, state and reports live outside this repo.
  Copy none of their searches, goals or listing text into the repo.

If you had to open a source file to learn how to use a command, `--help` or
a skill is missing something: say so to the human.

## Developing adhound

- Tests: `uv run pytest -q` (the dev group brings the scrape extra). Tests replay
  synthetic fixtures from `tests/fixtures/`; none touch the network.
