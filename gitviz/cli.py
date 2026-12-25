"""Command-line interface for gitviz.

Usage:
    python -m gitviz analyse <path> [--limit N] [--json]
    python -m gitviz demo [--keep]

``analyse`` is read-only.  ``demo`` builds a small throwaway repository
in a temporary directory (fixed authors, dates and contents, so the
output is reproducible), analyses it, and removes it again unless
``--keep`` is given.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .core import NotARepositoryError, analyse, render_report, report_to_dict


def _run_git(repo: Path, *args: str, env_extra: dict | None = None) -> None:
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )


def _commit(
    repo: Path,
    message: str,
    author: tuple[str, str],
    date: str,
    files: dict[str, str] | None = None,
) -> None:
    for rel, content in (files or {}).items():
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    _run_git(repo, "add", "-A")
    name, email = author
    env = {
        "GIT_AUTHOR_NAME": name,
        "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": name,
        "GIT_COMMITTER_EMAIL": email,
        "GIT_AUTHOR_DATE": date,
        "GIT_COMMITTER_DATE": date,
    }
    _run_git(repo, "commit", "--allow-empty", "-m", message, env_extra=env)


ADA = ("Ada Lovelace", "ada@example.com")
GRACE = ("Grace Hopper", "grace@example.com")
ALAN = ("Alan Turing", "alan@example.com")


def build_demo_repo(repo: Path) -> None:
    """Create the deterministic sample repository used by ``demo``."""
    repo.mkdir(parents=True, exist_ok=True)
    # -b main needs git >= 2.28; fall back to init + symbolic-ref.
    result = subprocess.run(
        ["git", "init", "-b", "main", str(repo)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
        _run_git(repo, "symbolic-ref", "HEAD", "refs/heads/main")
    _run_git(repo, "config", "user.name", "gitviz demo")
    _run_git(repo, "config", "user.email", "demo@example.com")
    _run_git(repo, "config", "commit.gpgsign", "false")

    _commit(
        repo, "Initial commit", ADA, "2026-11-02T09:15:00+05:30",
        {
            "README.md": "# Demo project\n\nA tiny sample repository.\n",
            "app.py": "def main():\n    print('hello')\n\n\nif __name__ == '__main__':\n    main()\n",
        },
    )
    _commit(
        repo, "Add greeting module", GRACE, "2026-11-02T11:40:00+05:30",
        {"greet.py": "def greet(name):\n    return f'Hello, {name}!'\n"},
    )
    _commit(
        repo, "Wire greeting into main", ADA, "2026-11-03T10:05:00+05:30",
        {
            "app.py": "from greet import greet\n\n\ndef main():\n    print(greet('world'))\n\n\nif __name__ == '__main__':\n    main()\n"
        },
    )

    _run_git(repo, "checkout", "-b", "feature/web")
    _commit(
        repo, "Add web front end", ALAN, "2026-11-10T21:30:00+05:30",
        {
            "web/index.html": "<!doctype html>\n<html>\n<body>\n<h1>Demo</h1>\n</body>\n</html>\n",
            "web/app.js": "console.log('demo');\n",
        },
    )
    _commit(
        repo, "Style the page", ALAN, "2026-11-11T22:10:00+05:30",
        {"web/style.css": "body {\n  font-family: sans-serif;\n}\n"},
    )

    _run_git(repo, "checkout", "main")
    _commit(
        repo, "Document usage", GRACE, "2026-11-12T09:00:00+05:30",
        {
            "README.md": "# Demo project\n\nA tiny sample repository.\n\n## Usage\n\nRun `python app.py`.\n"
        },
    )

    env = {
        "GIT_AUTHOR_NAME": ADA[0],
        "GIT_AUTHOR_EMAIL": ADA[1],
        "GIT_COMMITTER_NAME": ADA[0],
        "GIT_COMMITTER_EMAIL": ADA[1],
        "GIT_AUTHOR_DATE": "2026-11-16T14:20:00+05:30",
        "GIT_COMMITTER_DATE": "2026-11-16T14:20:00+05:30",
    }
    _run_git(
        repo, "merge", "--no-ff", "feature/web",
        "-m", "Merge branch 'feature/web'", env_extra=env,
    )

    _commit(
        repo, "Add tests", GRACE, "2026-12-01T16:45:00+05:30",
        {"test_greet.py": "from greet import greet\n\n\ndef test_greet():\n    assert greet('Ada') == 'Hello, Ada!'\n"},
    )
    _commit(
        repo, "Tidy greeting punctuation", ADA, "2026-12-01T17:05:00+05:30",
        {"greet.py": "def greet(name):\n    return f'Hello, {name}.'\n"},
    )


def cmd_demo(args: argparse.Namespace) -> int:
    tmp = Path(tempfile.mkdtemp(prefix="gitviz-demo-"))
    try:
        build_demo_repo(tmp)
        report = analyse(tmp)
        print(render_report(report, display_name="gitviz demo (temporary repository)"))
        if args.keep:
            print(f"\nDemo repository kept at: {tmp}")
        return 0
    finally:
        if not args.keep:
            shutil.rmtree(tmp, ignore_errors=True)


def cmd_analyse(args: argparse.Namespace) -> int:
    try:
        report = analyse(args.path)
    except NotARepositoryError as exc:
        print(f"gitviz: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report_to_dict(report), indent=2))
    else:
        print(render_report(report, graph_limit=args.limit))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gitviz",
        description="Analyse a git repository: commit graph, contributors, "
        "code churn, commit heatmap and language breakdown.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_analyse = sub.add_parser(
        "analyse", aliases=["analyze"], help="analyse a repository (read-only)"
    )
    p_analyse.add_argument("path", help="path to the git repository")
    p_analyse.add_argument(
        "--limit", type=int, default=30,
        help="maximum commits shown in the graph (0 = all, default 30)",
    )
    p_analyse.add_argument(
        "--json", action="store_true", help="emit the summary as JSON"
    )
    p_analyse.set_defaults(func=cmd_analyse)

    p_demo = sub.add_parser(
        "demo", help="build a temporary sample repository and analyse it"
    )
    p_demo.add_argument(
        "--keep", action="store_true",
        help="keep the temporary demo repository instead of deleting it",
    )
    p_demo.set_defaults(func=cmd_demo)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
