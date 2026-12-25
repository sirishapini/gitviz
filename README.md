# gitviz

A small git repository analyser that runs entirely in your terminal.
Point it at a repository and it draws the commit graph as ASCII, ranks
contributors, charts code churn over time, shows a weekday × hour
commit heatmap, and breaks the codebase down by language — all with
terminal bar charts, and all using only the Python standard library.

gitviz reads a repository by shelling out to the `git` CLI with
read-only commands (`rev-parse`, `log`, `branch`, `ls-files`). It never
writes to the repository it analyses. The only mode that creates
anything is `demo`, which builds a throwaway sample repository in a
temporary directory and deletes it afterwards.

## Features

- **Commit graph** — ASCII rendering with a lane per branch, `\` where
  a merge opens a lane and `/` where lanes converge back onto a shared
  parent; merges are labelled.
- **Contributor stats** — commits, share of total, and insertions /
  deletions per author, with a bar chart.
- **Code churn** — commits, insertions, deletions, net change and file
  changes bucketed by month, charted separately for insertions and
  deletions.
- **Commit heatmap** — a 7 × 24 grid of weekday against hour of day,
  using each commit's author-local time as recorded in the commit,
  plus a commits-by-hour bar chart.
- **Language breakdown** — tracked files grouped by extension into
  languages, with file counts, line counts and share of lines.
- **JSON output** — the same summary as machine-readable JSON with
  `--json`.

## Requirements

- Python 3.9 or newer (standard library only, no dependencies)
- The `git` command-line tool on your `PATH`

## Usage

Run it straight from a checkout:

```bash
python3 -m gitviz analyse /path/to/repository
python3 -m gitviz analyse . --limit 50     # show 50 graph commits (0 = all)
python3 -m gitviz analyse . --json         # JSON summary instead of a report
python3 -m gitviz demo                     # analyse a built-in sample repo
python3 -m gitviz demo --keep              # ...and keep the sample repo on disk
```

Or install it to get a `gitviz` command:

```bash
pip install .
gitviz analyse /path/to/repository
```

`analyse` also accepts the spelling `analyze`. Analysing a path that
is not a git repository exits with status 2 and an explanatory message;
an empty repository (no commits yet) produces a report of zeroes.

## Demo

`python3 -m gitviz demo` creates a temporary repository with fixed
authors, dates and contents — a `main` branch, a `feature/web` branch
merged back in, and three authors — then analyses it. Because the
inputs are fixed, the output is reproducible. Actual output:

```text
gitviz report: gitviz demo (temporary repository)
=================================================
Commits: 9   Authors: 3   Branches: 2   Merges: 1
Insertions: +35   Deletions: -2   Active days: 7
Period: 2026-11-02 to 2026-12-01 (29 days)
Branches: feature/web, main

Commit graph (newest first)
--------------------------
  *    c3e0119 Tidy greeting punctuation
  *    2d7d5ab Add tests
  *    d77ebbb Merge branch 'feature/web'  (merge)
  |\
  * |  1fd03da Document usage
  | *  e1891fe Style the page
  | *  917b5bb Add web front end
  |/
  *    c66d5ad Wire greeting into main
  *    2a17861 Add greeting module
  *    5877951 Initial commit

Contributors
------------
  Ada Lovelace <ada@example.com>: 4 commits (44.4%), +14/-2
  Grace Hopper <grace@example.com>: 3 commits (33.3%), +11/-0
  Alan Turing <alan@example.com>: 2 commits (22.2%), +10/-0
  Ada Lovelace | ████████████████████████████████ 4
  Grace Hopper | ████████████████████████         3
  Alan Turing  | ████████████████                 2

Code churn by month
-------------------
  2026-11: 7 commits, +29/-1 (net +28), 8 file changes
  2026-12: 2 commits, +6/-1 (net +5), 2 file changes
  Insertions:
  2026-11 | ████████████████████████████████ 29
  2026-12 | ███████                          6
  Deletions:
  2026-11 | ████████████████████████████████ 1
  2026-12 | ████████████████████████████████ 1

Commit heatmap (weekday x hour, author local time)
--------------------------------------------------
      0        3        6        9        12       15       18       21
      0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1 2 3
  Mon . . . . . . . . . @ . @ . . @ . . . . . . . . .  3
  Tue . . . . . . . . . . @ . . . . . @ @ . . . @ . .  4
  Wed . . . . . . . . . . . . . . . . . . . . . . @ .  1
  Thu . . . . . . . . . @ . . . . . . . . . . . . . .  1
  Fri . . . . . . . . . . . . . . . . . . . . . . . .  0
  Sat . . . . . . . . . . . . . . . . . . . . . . . .  0
  Sun . . . . . . . . . . . . . . . . . . . . . . . .  0
  (each cell = commits in that hour; peak cell = 1)
  Commits by hour of day:
  09:00 | ████████████████████████████████ 2
  10:00 | ████████████████                 1
  11:00 | ████████████████                 1
  14:00 | ████████████████                 1
  16:00 | ████████████████                 1
  17:00 | ████████████████                 1
  21:00 | ████████████████                 1
  22:00 | ████████████████                 1

Languages (tracked files)
-------------------------
  Python: 3 files, 16 lines (48.5% of lines)
  Markdown: 1 file, 7 lines (21.2% of lines)
  HTML: 1 file, 6 lines (18.2% of lines)
  CSS: 1 file, 3 lines (9.1% of lines)
  JavaScript: 1 file, 1 line (3.0% of lines)
  Python     | ████████████████████████████████ 16
  Markdown   | ██████████████                   7
  HTML       | ████████████                     6
  CSS        | ██████                           3
  JavaScript | ██                               1
```

## How it works

- Commits come from `git log --all`, so every branch and ref is
  included, newest first. Per-commit insertions, deletions and file
  counts come from `git log --numstat`; binary files contribute a file
  change but no lines, and merge commits report no line churn, matching
  git's own default.
- The graph renderer assigns each branch a lane: a commit occupies the
  lane that was waiting for it, its first parent continues that lane,
  and extra parents (merges) open or join other lanes. Lanes waiting
  for the same parent converge with a `/` connector.
- The heatmap uses the weekday and hour in each commit's recorded
  author timezone, not the timezone of the machine running gitviz.
- Languages are detected from file extensions of tracked files
  (`git ls-files`). Line counts are read from the working tree;
  binary files and files over 2 MB contribute their file count but no
  lines. Unknown extensions are reported under their extension.

## Tests

The test suite builds a real git repository in a temporary directory
with known authors, dates, a branch and a merge, then asserts the exact
statistics, churn buckets, heatmap cells, language counts and graph
shape gitviz reports for it. It also covers the CLI, JSON output, the
demo, empty repositories and invalid paths.

```bash
python3 -m unittest discover -s tests -v
```

16 tests, all passing at the time of writing.

## Project layout

```text
gitviz/
  core.py    # git plumbing, aggregation, graph/heatmap/chart rendering
  cli.py     # argparse CLI and the deterministic demo repository
  __main__.py
tests/
  test_gitviz.py
pyproject.toml
```

## License

MIT — see [LICENSE](LICENSE). Copyright (c) 2026 Sirisha Pinisetti.
