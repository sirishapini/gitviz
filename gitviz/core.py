"""Core analysis for gitviz.

Everything here uses only the Python standard library.  Repository data is
obtained by shelling out to the ``git`` CLI with read-only commands
(``rev-parse``, ``log``, ``branch`` and ``ls-files``); gitviz never writes
to the repository it analyses.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

# --------------------------------------------------------------------------
# Data model
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Commit:
    hash: str
    parents: tuple[str, ...]
    author_name: str
    author_email: str
    date: datetime  # timezone-aware, in the author's own timezone
    subject: str
    insertions: int = 0
    deletions: int = 0
    files_changed: int = 0

    @property
    def short(self) -> str:
        return self.hash[:7]

    @property
    def is_merge(self) -> bool:
        return len(self.parents) > 1


@dataclass
class Contributor:
    name: str
    email: str
    commits: int = 0
    insertions: int = 0
    deletions: int = 0
    first: datetime | None = None
    last: datetime | None = None


@dataclass
class ChurnBucket:
    period: str  # YYYY-MM
    commits: int = 0
    insertions: int = 0
    deletions: int = 0
    files_changed: int = 0

    @property
    def net(self) -> int:
        return self.insertions - self.deletions


@dataclass
class LanguageStat:
    language: str
    files: int = 0
    lines: int = 0


@dataclass
class Report:
    path: str
    commits: list[Commit] = field(default_factory=list)
    branches: list[str] = field(default_factory=list)
    contributors: list[Contributor] = field(default_factory=list)
    churn: list[ChurnBucket] = field(default_factory=list)
    languages: list[LanguageStat] = field(default_factory=list)
    # heatmap[weekday 0=Mon][hour 0..23]
    heatmap: list[list[int]] = field(
        default_factory=lambda: [[0] * 24 for _ in range(7)]
    )

    @property
    def total_commits(self) -> int:
        return len(self.commits)

    @property
    def merges(self) -> int:
        return sum(1 for c in self.commits if c.is_merge)

    @property
    def insertions(self) -> int:
        return sum(c.insertions for c in self.commits)

    @property
    def deletions(self) -> int:
        return sum(c.deletions for c in self.commits)

    @property
    def first_date(self) -> datetime | None:
        return min((c.date for c in self.commits), default=None)

    @property
    def last_date(self) -> datetime | None:
        return max((c.date for c in self.commits), default=None)

    @property
    def active_days(self) -> int:
        return len({c.date.date() for c in self.commits})


class NotARepositoryError(ValueError):
    """Raised when the given path is not inside a git working tree."""


# --------------------------------------------------------------------------
# Talking to git (read-only)
# --------------------------------------------------------------------------


def _git(path: Path, *args: str) -> str:
    """Run a read-only git command in *path* and return stdout."""
    result = subprocess.run(
        ["git", "-C", str(path), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise NotARepositoryError(
            f"git {' '.join(args)} failed in {path}: {result.stderr.strip()}"
        )
    return result.stdout


def _git_ok(path: Path, *args: str) -> str | None:
    """Like :func:`_git` but returns None instead of raising."""
    result = subprocess.run(
        ["git", "-C", str(path), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return result.stdout if result.returncode == 0 else None


_UNIT = "\x1f"  # field separator inside one commit record
_RECORD = "\x1e"  # record separator between commits


def load_commits(path: Path) -> list[Commit]:
    """All commits reachable from any ref, newest first."""
    fmt = _UNIT.join(["%H", "%P", "%an", "%ae", "%aI", "%s"]) + _RECORD
    out = _git_ok(path, "log", "--all", f"--pretty=format:{fmt}")
    if out is None or not out.strip():
        return []  # empty repository: no commits yet

    # Per-commit churn from --numstat.  Binary files report "-" counts.
    churn: dict[str, list[int]] = {}
    numstat = _git_ok(
        path, "log", "--all", "--numstat", "--pretty=format:COMMIT%x1f%H"
    )
    current: str | None = None
    for line in (numstat or "").splitlines():
        if line.startswith("COMMIT" + _UNIT):
            current = line.split(_UNIT, 1)[1].strip()
            churn[current] = [0, 0, 0]
        elif current and "\t" in line:
            parts = line.split("\t")
            if len(parts) >= 3:
                added, removed = parts[0], parts[1]
                churn[current][0] += int(added) if added.isdigit() else 0
                churn[current][1] += int(removed) if removed.isdigit() else 0
                churn[current][2] += 1

    commits: list[Commit] = []
    for record in out.split(_RECORD):
        record = record.strip("\n")
        if not record.strip():
            continue
        fields = record.split(_UNIT)
        if len(fields) != 6:
            continue
        full_hash, parents, name, email, date_s, subject = fields
        try:
            date = datetime.fromisoformat(date_s.strip())
        except ValueError:
            continue
        ins, dele, files = churn.get(full_hash, [0, 0, 0])
        commits.append(
            Commit(
                hash=full_hash,
                parents=tuple(parents.split()) if parents.strip() else (),
                author_name=name,
                author_email=email,
                date=date,
                subject=subject,
                insertions=ins,
                deletions=dele,
                files_changed=files,
            )
        )
    return commits


def load_branches(path: Path) -> list[str]:
    out = _git_ok(path, "branch", "--all", "--format=%(refname:short)")
    if not out:
        return []
    names = []
    for line in out.splitlines():
        name = line.strip()
        # Skip symbolic refs such as "origin/HEAD -> origin/main" targets.
        if name and "->" not in name and name not in names:
            names.append(name)
    return names


EXTENSION_LANGUAGES = {
    ".py": "Python", ".js": "JavaScript", ".mjs": "JavaScript",
    ".ts": "TypeScript", ".tsx": "TypeScript", ".jsx": "JavaScript",
    ".java": "Java", ".c": "C", ".h": "C", ".cpp": "C++", ".cc": "C++",
    ".hpp": "C++", ".cs": "C#", ".go": "Go", ".rs": "Rust", ".rb": "Ruby",
    ".php": "PHP", ".swift": "Swift", ".kt": "Kotlin", ".scala": "Scala",
    ".sh": "Shell", ".bash": "Shell", ".zsh": "Shell", ".html": "HTML",
    ".css": "CSS", ".scss": "CSS", ".md": "Markdown", ".rst": "reStructuredText",
    ".json": "JSON", ".toml": "TOML", ".yaml": "YAML", ".yml": "YAML",
    ".xml": "XML", ".sql": "SQL", ".r": "R", ".lua": "Lua", ".pl": "Perl",
    ".txt": "Text", ".ipynb": "Jupyter Notebook",
}

_MAX_FILE_BYTES = 2_000_000


def language_breakdown(path: Path) -> list[LanguageStat]:
    """Language mix of tracked files, by file count and line count.

    Line counts are read from the working tree; binary and very large
    files contribute their file count but no lines.
    """
    out = _git_ok(path, "ls-files")
    stats: dict[str, LanguageStat] = {}
    for rel in (out or "").splitlines():
        rel = rel.strip()
        if not rel:
            continue
        ext = os.path.splitext(rel)[1].lower()
        language = EXTENSION_LANGUAGES.get(ext, ext or "(no extension)")
        stat = stats.setdefault(language, LanguageStat(language))
        stat.files += 1
        full = path / rel
        try:
            if full.is_file() and full.stat().st_size <= _MAX_FILE_BYTES:
                data = full.read_bytes()
                if b"\x00" not in data:  # not binary
                    text = data.decode("utf-8", errors="ignore")
                    stat.lines += text.count("\n") + (
                        1 if text and not text.endswith("\n") else 0
                    )
        except OSError:
            continue
    return sorted(stats.values(), key=lambda s: (-s.lines, -s.files, s.language))


# --------------------------------------------------------------------------
# Aggregation
# --------------------------------------------------------------------------


def analyse(path: str | os.PathLike[str]) -> Report:
    """Analyse the git repository at *path* and return a :class:`Report`."""
    repo = Path(path).expanduser()
    if not repo.exists():
        raise NotARepositoryError(f"path does not exist: {path}")
    if _git_ok(repo, "rev-parse", "--git-dir") is None:
        raise NotARepositoryError(f"not a git repository: {path}")

    commits = load_commits(repo)

    by_author: dict[str, Contributor] = {}
    churn_by_month: dict[str, ChurnBucket] = {}
    heatmap = [[0] * 24 for _ in range(7)]
    for commit in commits:
        key = commit.author_email.lower() or commit.author_name
        person = by_author.setdefault(
            key, Contributor(commit.author_name, commit.author_email)
        )
        person.commits += 1
        person.insertions += commit.insertions
        person.deletions += commit.deletions
        if person.first is None or commit.date < person.first:
            person.first = commit.date
        if person.last is None or commit.date > person.last:
            person.last = commit.date

        period = commit.date.strftime("%Y-%m")
        bucket = churn_by_month.setdefault(period, ChurnBucket(period))
        bucket.commits += 1
        bucket.insertions += commit.insertions
        bucket.deletions += commit.deletions
        bucket.files_changed += commit.files_changed

        # Author-local wall time, as recorded in the commit itself.
        heatmap[commit.date.weekday()][commit.date.hour] += 1

    contributors = sorted(
        by_author.values(), key=lambda p: (-p.commits, p.name.lower())
    )
    return Report(
        path=str(path),
        commits=commits,
        branches=load_branches(repo),
        contributors=contributors,
        churn=[churn_by_month[k] for k in sorted(churn_by_month)],
        languages=language_breakdown(repo),
        heatmap=heatmap,
    )


# --------------------------------------------------------------------------
# Terminal rendering: bars, heatmap, commit graph
# --------------------------------------------------------------------------


def bar(value: float, maximum: float, width: int = 32) -> str:
    """A proportional unicode bar; empty when *maximum* is zero."""
    if maximum <= 0 or value <= 0:
        return ""
    filled = max(1, round(width * value / maximum))
    return "█" * min(filled, width)


def bar_chart(
    items: list[tuple[str, float]], width: int = 32, value_fmt: str = "{:g}"
) -> list[str]:
    """Render ``(label, value)`` pairs as aligned terminal bar-chart lines."""
    if not items:
        return ["  (no data)"]
    label_w = max(len(label) for label, _ in items)
    maximum = max(value for _, value in items)
    lines = []
    for label, value in items:
        lines.append(
            f"  {label:<{label_w}} | {bar(value, maximum, width):<{width}} "
            f"{value_fmt.format(value)}"
        )
    return lines


_WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
_SHADES = " .:-=+*#%@"


def render_heatmap(heatmap: list[list[int]]) -> list[str]:
    """Weekday x hour commit heatmap as shaded ASCII rows."""
    maximum = max((max(row) for row in heatmap), default=0)
    header = "      " + "".join(
        f"{h:<3}" if h % 3 == 0 else "   " for h in range(24)
    ).rstrip()
    lines = [header.rstrip(), "      " + " ".join(str(h % 10) for h in range(24))]
    for weekday, row in enumerate(heatmap):
        cells = []
        for count in row:
            if count == 0 or maximum == 0:
                cells.append(".")
            else:
                level = 1 + round((len(_SHADES) - 2) * count / maximum)
                cells.append(_SHADES[min(level, len(_SHADES) - 1)])
        lines.append(f"  {_WEEKDAYS[weekday]} {' '.join(cells)}  {sum(row)}")
    lines.append(f"  (each cell = commits in that hour; peak cell = {maximum})")
    return lines


def render_graph(commits: list[Commit], limit: int = 30) -> list[str]:
    """ASCII commit graph with lanes for branches and merges.

    Commits are expected newest-first, as returned by ``git log --all``.
    Each lane is a column; ``*`` marks a commit, ``|`` a lane passing
    through, ``\\`` a merge opening a lane and ``/`` lanes converging
    back onto a shared parent.
    """
    shown = commits[:limit] if limit > 0 else commits
    if not shown:
        return ["  (no commits)"]

    lanes: list[str | None] = []  # hash each lane is waiting to reach
    raw: list[tuple[str, str]] = []  # (graph part, label)

    def allocate(target: str) -> int:
        for i, waiting in enumerate(lanes):
            if waiting is None:
                lanes[i] = target
                return i
        lanes.append(target)
        return len(lanes) - 1

    def connector(marks: dict[int, str], hide: set[int] | None = None) -> str:
        """Build a connector line; *marks* maps character index -> char.

        Lanes in *hide* are opening or closing on this line, so their
        vertical bar is replaced by the diagonal in *marks*.
        """
        width = max(2 * len(lanes) - 1, 1)
        chars = [" "] * width
        for i, waiting in enumerate(lanes):
            if waiting is not None and i not in (hide or set()):
                chars[2 * i] = "|"
        for index, char in marks.items():
            if 0 <= index < width:
                chars[index] = char
        return "".join(chars).rstrip()

    for commit in shown:
        duplicates = [i for i, w in enumerate(lanes) if w == commit.hash]
        if duplicates:
            col = duplicates[0]
        else:
            col = allocate(commit.hash)

        # Lanes converging on this commit collapse before its node line.
        extra = [i for i in duplicates if i != col]
        if extra:
            marks: dict[int, str] = {}
            for dup in extra:
                if dup > col:
                    for x in range(2 * col + 1, 2 * dup):
                        marks[x] = "/" if x == 2 * dup - 1 else "-"
                else:
                    for x in range(2 * dup + 1, 2 * col):
                        marks[x] = "\\" if x == 2 * dup + 1 else "-"
            raw.append((connector(marks, hide=set(extra)), ""))
            for dup in extra:
                lanes[dup] = None

        node = " ".join(
            "*" if i == col else ("|" if w is not None else " ")
            for i, w in enumerate(lanes)
        ).rstrip()
        label = f"{commit.short} {commit.subject}"
        if commit.is_merge:
            label += "  (merge)"
        raw.append((node, label))

        # Advance lanes to this commit's parents.
        if commit.parents:
            lanes[col] = commit.parents[0]
        else:
            lanes[col] = None
        merge_marks: dict[int, str] = {}
        merge_targets: set[int] = set()
        for parent in commit.parents[1:]:
            if parent in lanes:
                target = lanes.index(parent)
            else:
                target = allocate(parent)
            merge_targets.add(target)
            if target > col:
                for x in range(2 * col + 1, 2 * target):
                    merge_marks[x] = "\\" if x == 2 * col + 1 else "-"
            elif target < col:
                for x in range(2 * target + 1, 2 * col):
                    merge_marks[x] = "/" if x == 2 * col - 1 else "-"
        if merge_marks:
            raw.append((connector(merge_marks, hide=merge_targets), ""))

    graph_w = max(len(graph) for graph, _ in raw)
    lines = []
    for graph, label in raw:
        lines.append(f"  {graph:<{graph_w}}  {label}".rstrip())
    if len(commits) > len(shown):
        lines.append(f"  ... and {len(commits) - len(shown)} older commits")
    return lines


# --------------------------------------------------------------------------
# Full report
# --------------------------------------------------------------------------


def render_report(
    report: Report, display_name: str | None = None, graph_limit: int = 30
) -> str:
    name = display_name or report.path
    lines: list[str] = []
    lines.append(f"gitviz report: {name}")
    lines.append("=" * (len(lines[0])))
    lines.append(
        f"Commits: {report.total_commits}   Authors: {len(report.contributors)}"
        f"   Branches: {len(report.branches)}   Merges: {report.merges}"
    )
    lines.append(
        f"Insertions: +{report.insertions}   Deletions: -{report.deletions}"
        f"   Active days: {report.active_days}"
    )
    if report.first_date and report.last_date:
        span = (report.last_date.date() - report.first_date.date()).days
        lines.append(
            f"Period: {report.first_date.date()} to {report.last_date.date()}"
            f" ({span} days)"
        )
    if report.branches:
        lines.append("Branches: " + ", ".join(report.branches))

    lines += ["", "Commit graph (newest first)", "-" * 26]
    lines += render_graph(report.commits, limit=graph_limit)

    lines += ["", "Contributors", "-" * 12]
    if report.contributors:
        total = report.total_commits or 1
        for person in report.contributors:
            share = 100.0 * person.commits / total
            lines.append(
                f"  {person.name} <{person.email}>: {person.commits} commits"
                f" ({share:.1f}%), +{person.insertions}/-{person.deletions}"
            )
        lines += bar_chart(
            [(p.name, p.commits) for p in report.contributors], value_fmt="{:.0f}"
        )
    else:
        lines.append("  (no commits)")

    lines += ["", "Code churn by month", "-" * 19]
    if report.churn:
        for bucket in report.churn:
            lines.append(
                f"  {bucket.period}: {bucket.commits} commits,"
                f" +{bucket.insertions}/-{bucket.deletions}"
                f" (net {bucket.net:+d}), {bucket.files_changed} file changes"
            )
        lines.append("  Insertions:")
        lines += bar_chart(
            [(b.period, b.insertions) for b in report.churn], value_fmt="{:.0f}"
        )
        lines.append("  Deletions:")
        lines += bar_chart(
            [(b.period, b.deletions) for b in report.churn], value_fmt="{:.0f}"
        )
    else:
        lines.append("  (no commits)")

    lines += ["", "Commit heatmap (weekday x hour, author local time)", "-" * 50]
    lines += render_heatmap(report.heatmap)
    hour_totals = [sum(report.heatmap[d][h] for d in range(7)) for h in range(24)]
    lines.append("  Commits by hour of day:")
    lines += bar_chart(
        [(f"{h:02d}:00", hour_totals[h]) for h in range(24) if hour_totals[h]],
        value_fmt="{:.0f}",
    )

    lines += ["", "Languages (tracked files)", "-" * 25]
    if report.languages:
        total_lines = sum(s.lines for s in report.languages)
        for stat in report.languages:
            share = 100.0 * stat.lines / total_lines if total_lines else 0.0
            lines.append(
                f"  {stat.language}: {stat.files}"
                f" file{'s' if stat.files != 1 else ''}, {stat.lines}"
                f" line{'s' if stat.lines != 1 else ''}"
                f" ({share:.1f}% of lines)"
            )
        lines += bar_chart(
            [(s.language, s.lines) for s in report.languages], value_fmt="{:.0f}"
        )
    else:
        lines.append("  (no tracked files)")

    return "\n".join(lines)


def report_to_dict(report: Report) -> dict:
    """JSON-serialisable summary of a report."""
    return {
        "path": report.path,
        "total_commits": report.total_commits,
        "authors": len(report.contributors),
        "branches": report.branches,
        "merges": report.merges,
        "insertions": report.insertions,
        "deletions": report.deletions,
        "active_days": report.active_days,
        "first_commit": report.first_date.isoformat() if report.first_date else None,
        "last_commit": report.last_date.isoformat() if report.last_date else None,
        "contributors": [
            {
                "name": p.name,
                "email": p.email,
                "commits": p.commits,
                "insertions": p.insertions,
                "deletions": p.deletions,
            }
            for p in report.contributors
        ],
        "churn_by_month": [
            {
                "period": b.period,
                "commits": b.commits,
                "insertions": b.insertions,
                "deletions": b.deletions,
                "files_changed": b.files_changed,
            }
            for b in report.churn
        ],
        "heatmap_weekday_hour": report.heatmap,
        "languages": [
            {"language": s.language, "files": s.files, "lines": s.lines}
            for s in report.languages
        ],
    }
