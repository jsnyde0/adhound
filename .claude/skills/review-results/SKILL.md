---
name: review-results
description: Read an adhound report with the human and, where a verdict was wrong, tighten the watch's goal file (not the code) and re-judge that listing to confirm the verdict flips. Use when the human says "go through the report", "this one should have matched", "why was this rejected", or questions a verdict.
---

# Review results

Target: the human has read the latest report; every verdict they called wrong
has led to a `goal.md` edit (or a named reason the goal file was not the
cause), and that listing, re-judged, now gets the verdict the human expects.

Commands run from the repo root as `uv run adhound ...`.
`uv run adhound judge --help` is the reference for its flags.

Re-judge with the watch's own model settings, or a flip compares two
models: `adhound judge --watch <watch folder>` reads the watch's `goal.md`,
`[model]` table and `photos` the way `adhound run` does. If the run used
`--backend endpoint` (or `command`), add the same `--backend`.

This skill changes the goal file only. The code and `watch.toml` stay as
they are, unless the human asks for a `watch.toml` change.

## 1. Find and read the report

The report is the newest `reports/<UTC time>.md` in the watch's work folder
(the watch folder itself, unless the run used `--work`):

```bash
ls -t <work folder>/reports/*.md | head -1
```

Beside it, `<same name>.jsonl` holds the same listings as JSON lines, with
the ad text and the verdict.

Walk the human through it: the count line first, then each `match` and
`maybe` (summary, unmet musts, red flags, price view, the link). Mention
how many were rejected and offer to go through them. A listing marked
NOT READ or NOT JUDGED had no verdict; it is retried on the next run by
itself (README "What a run does").

Done when: the human has seen every match and maybe, and has named the
verdicts they think are wrong (or none).

## 2. Find why each wrong verdict happened

For each listing the human names, read its must lines (`[yes]`, `[NO]`,
`[?]` with evidence) and its ad text in the report. Sort the cause into one
of three:

- **The goal file**: a must is vague, missing, or stricter than the human
  meant; a red flag or price band is missing. Fix in step 3.
- **The model**: the goal is clear and the ad text holds the answer, but the
  model read it wrong. A goal edit will not fix this; tell the human a
  stronger model is the lever (README "Model backends") and stop for this
  listing.
- **The ad text**: the fact the human cares about is on the ad page but not
  in the report's text. That is the site file; use the `add-site` skill to
  repair it, and stop for this listing.

Done when: each named listing has one cause, and the human agrees with it.

## 3. Edit the goal file

Make the smallest edit that would have produced the right verdict: sharpen
one must into a checkable line, add a must or red flag, or add a price band.
Write the rule in general terms ("a frame size between 56 and 58 cm"), never
about this one ad ("not the ad from Hamburg"). Show the human the old and new
lines.

Done when: the human has approved the edit and it is saved in `goal.md`.

## 4. Re-judge that listing

Take the listing's line from the report's `.jsonl` and judge it again with
the edited goal. Read the listing's `id` field from its line (find the line
by its title: `grep -F '<title>' <work folder>/reports/<name>.jsonl`); a URL
does not always end in the id (Kleinanzeigen: `/<id>-<category>-<place>`).
Check first that exactly one line holds that id:

```bash
grep -cF '"id": "<id>"' <work folder>/reports/<name>.jsonl   # must print 1
grep -F '"id": "<id>"' <work folder>/reports/<name>.jsonl \
  | uv run adhound judge --watch <watch folder> \
  | uv run adhound report
```

This uses the saved ad text; nothing is fetched.

Done when: the new verdict is the one the human expected. If it did not
flip, go back to step 2 with the new must lines; a second miss on a clear
goal points at the model.

## 5. Check the edit broke nothing

Judge the whole report again (one model call per listing, so it takes a
while) and compare the verdict lines with the old report's:

```bash
uv run adhound judge --watch <watch folder> \
  < <work folder>/reports/<name>.jsonl | uv run adhound report > /tmp/adhound-rejudge-<watch name>.md
grep -E '^## \[' <work folder>/reports/<name>.md /tmp/adhound-rejudge-<watch name>.md
```

Done when: every verdict the human did not question is unchanged, or each
change is one the human agrees with.

## Hand back

Tell the human: which goal lines changed, which verdicts flipped, and that
the next run judges new listings with the edited goal (listings already
seen are not judged again unless their price or title changes).

Done when: your message names each changed goal line (old and new), each
re-judged listing with its old and new verdict, and each listing whose
cause was the model or the ad text, with the lever you named for it.
