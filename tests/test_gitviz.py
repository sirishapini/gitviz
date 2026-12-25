"""Tests for gitviz.

The integration tests build a real git repository in a temporary
directory with known authors, dates and contents, then assert the exact
statistics gitviz reports for it.
"""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gitviz.cli import main  # noqa: E402
from gitviz.core import (  # noqa: E402
    NotARepositoryError,
    analyse,
    bar,
    bar_chart,
    render_graph,
    render_heatmap,
    render_report,
    report_to_dict,
)

ADA = ("Ada Lovelace", "ada@example.com")
GRACE = ("Grace Hopper", "grace@example.com")
ALAN = ("Alan Turing", "alan@example.com")


def git(repo, *args, author=None, date=None):
    env = dict(os.environ)
    if author:
        env.update(
            GIT_AUTHOR_NAME=author[0],
            GIT_AUTHOR_EMAIL=author[1],
            GIT_COMMITTER_NAME=author[0],
            GIT_COMMITTER_EMAIL=author[1],
        )
    if date:
        env.update(GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )


def commit(repo, message, author, date, files):
    for rel, content in files.items():
        target = Path(repo) / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-m", message, author=author, date=date)


def init_repo(repo):
    result = subprocess.run(
        ["git", "init", "-b", "main", str(repo)], capture_output=True, text=True
    )
    if result.returncode != 0:
        subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
        git(repo, "symbolic-ref", "HEAD", "refs/heads/main")
    git(repo, "config", "user.name", "gitviz tests")
    git(repo, "config", "user.email", "tests@example.com")
    git(repo, "config", "commit.gpgsign", "false")


class RepoTestCase(unittest.TestCase):
    """A known history:

    *   Merge branch 'feature'   Ada    Fri 2024-02-02 12:00 UTC
    |\\
    * | Extend a.py              Ada    Thu 2024-02-01 09:00 UTC
    | * Add c.js                 Alan   Tue 2024-01-02 21:00 UTC
    |/
    * Add b.py                   Grace  Mon 2024-01-01 10:30 UTC
    * Initial commit             Ada    Mon 2024-01-01 10:00 UTC
    """

    @classmethod
    def setUpClass(cls):
        # Built once per test class; the tests only read the repository.
        cls.tmp = tempfile.TemporaryDirectory()
        cls.repo = Path(cls.tmp.name)
        init_repo(cls.repo)
        commit(
            cls.repo, "Initial commit", ADA, "2024-01-01T10:00:00+00:00",
            {"a.py": "one\ntwo\nthree\n", "README.md": "# Demo\n"},
        )
        commit(
            cls.repo, "Add b.py", GRACE, "2024-01-01T10:30:00+00:00",
            {"b.py": "four\nfive\n"},
        )
        git(cls.repo, "checkout", "-b", "feature")
        commit(
            cls.repo, "Add c.js", ALAN, "2024-01-02T21:00:00+00:00",
            {"c.js": "console.log(1);\n"},
        )
        git(cls.repo, "checkout", "main")
        commit(
            cls.repo, "Extend a.py", ADA, "2024-02-01T09:00:00+00:00",
            {"a.py": "one\ntwo\nthree\nsix\n"},
        )
        git(
            cls.repo, "merge", "--no-ff", "feature",
            "-m", "Merge branch 'feature'",
            author=ADA, date="2024-02-02T12:00:00+00:00",
        )
        cls.report = analyse(cls.repo)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()


class TestStatistics(RepoTestCase):
    def test_totals(self):
        r = self.report
        self.assertEqual(r.total_commits, 5)
        self.assertEqual(r.merges, 1)
        self.assertEqual(len(r.contributors), 3)
        self.assertEqual(sorted(r.branches), ["feature", "main"])
        # 4 (initial) + 2 (b.py) + 1 (c.js) + 1 (extend) + 0 (merge)
        self.assertEqual(r.insertions, 8)
        self.assertEqual(r.deletions, 0)
        self.assertEqual(r.active_days, 4)
        self.assertEqual(str(r.first_date.date()), "2024-01-01")
        self.assertEqual(str(r.last_date.date()), "2024-02-02")

    def test_contributors_sorted_with_counts(self):
        people = [(p.name, p.commits) for p in self.report.contributors]
        self.assertEqual(people[0], ("Ada Lovelace", 3))
        self.assertEqual(sorted(people[1:]), [("Alan Turing", 1), ("Grace Hopper", 1)])
        ada = self.report.contributors[0]
        self.assertEqual(ada.insertions, 5)  # 4 initial + 1 extend

    def test_churn_by_month(self):
        churn = {b.period: b for b in self.report.churn}
        self.assertEqual(sorted(churn), ["2024-01", "2024-02"])
        jan, feb = churn["2024-01"], churn["2024-02"]
        self.assertEqual((jan.commits, jan.insertions, jan.files_changed), (3, 7, 4))
        self.assertEqual((feb.commits, feb.insertions, feb.files_changed), (2, 1, 1))
        self.assertEqual(feb.net, 1)

    def test_heatmap(self):
        heat = self.report.heatmap
        self.assertEqual(sum(sum(row) for row in heat), 5)
        self.assertEqual(heat[0][10], 2)   # Monday 10:00, Ada + Grace
        self.assertEqual(heat[1][21], 1)   # Tuesday 21:00, Alan
        self.assertEqual(heat[3][9], 1)    # Thursday 09:00, Ada
        self.assertEqual(heat[4][12], 1)   # Friday 12:00, merge
        rendered = "\n".join(render_heatmap(heat))
        self.assertIn("Mon", rendered)
        self.assertIn("peak cell = 2", rendered)

    def test_languages(self):
        langs = {s.language: s for s in self.report.languages}
        self.assertEqual((langs["Python"].files, langs["Python"].lines), (2, 6))
        self.assertEqual((langs["Markdown"].files, langs["Markdown"].lines), (1, 1))
        self.assertEqual((langs["JavaScript"].files, langs["JavaScript"].lines), (1, 1))
        # Sorted by lines, Python first.
        self.assertEqual(self.report.languages[0].language, "Python")

    def test_report_and_dict(self):
        text = render_report(self.report)
        for section in (
            "Commit graph", "Contributors", "Code churn by month",
            "Commit heatmap", "Languages",
        ):
            self.assertIn(section, text)
        data = report_to_dict(self.report)
        self.assertEqual(data["total_commits"], 5)
        self.assertEqual(data["merges"], 1)
        json.dumps(data)  # must be JSON-serialisable


class TestGraph(RepoTestCase):
    def test_graph_shape(self):
        lines = render_graph(self.report.commits)
        node_lines = [line for line in lines if "*" in line]
        self.assertEqual(len(node_lines), 5)
        joined = "\n".join(lines)
        self.assertIn("\\", joined)   # merge opens the feature lane
        self.assertIn("/", joined)    # lanes converge on the shared parent
        self.assertIn("(merge)", joined)
        self.assertIn("Initial commit", lines[-1])

    def test_graph_limit(self):
        lines = render_graph(self.report.commits, limit=2)
        self.assertEqual(len([l for l in lines if "*" in l]), 2)
        self.assertIn("and 3 older commits", lines[-1])


class TestCharts(unittest.TestCase):
    def test_bar_scaling(self):
        self.assertEqual(len(bar(10, 10, width=20)), 20)
        self.assertEqual(len(bar(5, 10, width=20)), 10)
        self.assertEqual(bar(0, 10), "")
        self.assertEqual(bar(5, 0), "")

    def test_bar_chart_alignment(self):
        lines = bar_chart([("a", 4), ("longer", 2)], width=10)
        self.assertEqual(len(lines), 2)
        self.assertIn("█" * 10, lines[0])
        self.assertTrue(lines[0].endswith("4"))
        self.assertEqual(bar_chart([]), ["  (no data)"])


class TestEdgeCases(unittest.TestCase):
    def test_not_a_repository(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(NotARepositoryError):
                analyse(tmp)
            with self.assertRaises(NotARepositoryError):
                analyse(Path(tmp) / "missing")

    def test_empty_repository(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_repo(Path(tmp))
            report = analyse(tmp)
            self.assertEqual(report.total_commits, 0)
            self.assertIn("(no commits)", render_report(report))


class TestCLI(RepoTestCase):
    def run_cli(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_analyse_command(self):
        code, out, _ = self.run_cli(["analyse", str(self.repo)])
        self.assertEqual(code, 0)
        self.assertIn("Commits: 5", out)
        self.assertIn("Ada Lovelace", out)

    def test_analyse_json(self):
        code, out, _ = self.run_cli(["analyse", str(self.repo), "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["total_commits"], 5)

    def test_analyse_invalid_path(self):
        code, _, err = self.run_cli(["analyse", "/nonexistent/path/xyz"])
        self.assertEqual(code, 2)
        self.assertIn("gitviz:", err)

    def test_demo_command(self):
        code, out, _ = self.run_cli(["demo"])
        self.assertEqual(code, 0)
        self.assertIn("gitviz demo", out)
        self.assertIn("Commits: 9", out)
        self.assertIn("Merges: 1", out)
        self.assertIn("(merge)", out)


if __name__ == "__main__":
    unittest.main()
