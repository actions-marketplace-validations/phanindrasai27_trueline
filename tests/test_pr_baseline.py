"""The bug this file exists for.

On a pull request the checkout contains the corpus change. If the branch also carries a
regenerated baseline, `gate` compares the new corpus against itself and passes, which is
the tool failing in its primary use case. The gate has to read the baseline from the
branch the change is going into.

The test builds a real git repository with a main branch and a branch that moved the
corpus and the baseline together, then asserts the old behaviour passes and the new one
fails.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

# The generator is deterministic (ties break on (df, term)); the pin is a belt-and-braces guard.
os.environ.setdefault("PYTHONHASHSEED", "0")

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "demo"
TRUELINE = [sys.executable, str(ROOT / "trueline")]


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env={"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
                        "PATH": os.environ.get("PATH", ""), "HOME": str(cwd)})


class PullRequestBaselineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        subprocess.run([sys.executable, str(DEMO / "make_demo.py")], check=True,
                       stdout=subprocess.DEVNULL, cwd=ROOT)
        cls.tmp = Path(tempfile.mkdtemp(prefix="trueline-pr-"))
        repo = cls.tmp / "repo"
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        shutil.copytree(DEMO / "corpus-v1", repo / "notes")
        subprocess.run([*TRUELINE, "--state", ".trueline", "init", "--folder", "notes"],
                       cwd=repo, check=True, stdout=subprocess.DEVNULL)
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "main: corpus and baseline")
        # the pull request: the corpus moves and the author re-baselines in the same commit
        shutil.rmtree(repo / "notes")
        shutil.copytree(DEMO / "corpus-v2", repo / "notes")
        subprocess.run([*TRUELINE, "--state", ".trueline", "init", "--folder", "notes", "--force"],
                       cwd=repo, check=True, stdout=subprocess.DEVNULL)
        git(repo, "checkout", "-q", "-b", "the-pull-request")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "pr: import the folder again and re-baseline")
        cls.repo = repo

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def gate(self, *extra: str) -> int:
        return subprocess.run([*TRUELINE, "--state", ".trueline", "gate", "--folder", "notes", *extra],
                              cwd=self.repo, stdout=subprocess.DEVNULL).returncode

    def test_against_itself_the_gate_passes_and_that_is_the_bug(self) -> None:
        self.assertEqual(self.gate(), 0,
                         "with the branch's own baseline the gate cannot see the change; "
                         "this passing is the bug, not the behaviour")

    def test_against_the_base_branch_the_gate_fails(self) -> None:
        self.assertEqual(self.gate("--baseline-ref", "main"), 1,
                         "reading the baseline from main is what makes a pull-request gate real")


if __name__ == "__main__":
    unittest.main()


class FirstPullRequestWithoutABaselineTest(unittest.TestCase):
    """Adopting this in a repository that has never committed a baseline.

    The first pull request anyone opens in a repository has no baseline on the base branch,
    because nobody has run `init` yet. Refusing to gate there is a dead end: the adoption
    stops on the one change it was meant to check. So the gate builds the baseline from the
    base branch's own corpus, grades the branch against it, and says where it came from.
    """

    @classmethod
    def setUpClass(cls) -> None:
        subprocess.run([sys.executable, str(DEMO / "make_demo.py")], check=True,
                       stdout=subprocess.DEVNULL, cwd=ROOT)
        cls.tmp = Path(tempfile.mkdtemp(prefix="trueline-first-pr-"))
        repo = cls.tmp / "repo"
        repo.mkdir()
        git(repo, "init", "-q", "-b", "main")
        shutil.copytree(DEMO / "corpus-v1", repo / "notes")
        (repo / ".trueline").mkdir()
        # the whole configuration is one file next to the baseline; no workflow edit
        (repo / ".trueline" / "config.json").write_text('{"folder": "notes"}', encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "main: corpus and config, no baseline yet")
        shutil.rmtree(repo / "notes")
        shutil.copytree(DEMO / "corpus-v2", repo / "notes")
        git(repo, "checkout", "-q", "-b", "the-first-pull-request")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "pr: the import that moved the corpus")
        cls.repo = repo

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_it_grades_the_branch_against_a_baseline_built_from_the_base_branch(self) -> None:
        result = subprocess.run([*TRUELINE, "gate", "--baseline-ref", "main"],
                                cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("no baseline on main: built one from its corpus for this run", result.stdout)
        self.assertIn("from main", result.stdout)

    def test_the_folder_comes_from_the_config_on_the_base_branch(self) -> None:
        # no --folder on the command line: main's config.json names the corpus
        result = subprocess.run([*TRUELINE, "gate", "--baseline-ref", "main", "--json"],
                                cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["bootstrapped_from"], "main")

    def test_no_bootstrap_fails_closed_with_the_command_that_fixes_it(self) -> None:
        result = subprocess.run([*TRUELINE, "gate", "--baseline-ref", "main", "--no-bootstrap"],
                                cwd=self.repo, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("has no .trueline/baseline.json", result.stderr)
        self.assertIn("trueline init --folder PATH", result.stderr)
