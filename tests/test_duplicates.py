"""Which documents are the same document, and the finding that made this necessary.

`check` shipped telling a reader to dedupe. Dedupe does not move the number on the corpus it
was measured on: 290 notes, 40 exact copies removed, recall unchanged at 0.04 and 95 ties down
only to 82, because the corpus holds 8 distinct documents. Naming a cause confidently and
getting it wrong is the defect this family of tools exists to catch, so the fix has two parts:
a distinct-document count that changes the advice, and a list that makes the work mechanical.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TRUELINE = [sys.executable, str(ROOT / "trueline")]
TEAM = ROOT / "examples" / "team-notes"


def run(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([*TRUELINE, *args], cwd=cwd, capture_output=True, text=True)


class DuplicatesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="trueline-dupes-"))
        subprocess.run([sys.executable, "-m", "tools.make_vault", "--out", str(cls.tmp / "vault")],
                       cwd=ROOT, check=True, stdout=subprocess.DEVNULL)

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_it_lists_exact_copies_and_keeps_the_original(self) -> None:
        result = run(self.tmp, "--state", "s1", "duplicates", "--folder", "vault", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["documents"], 290)
        self.assertEqual(data["distinct_texts"], 250)
        self.assertEqual(len(data["exact"]), 10)
        for group in data["exact"]:
            self.assertEqual(len(group), 5)
            # the original, not a copy of it, is the one to keep
            self.assertNotIn("(copy", group[0])
        self.assertIn("Nothing was changed", run(self.tmp, "--state", "s1", "duplicates",
                                                "--folder", "vault").stdout)

    def test_a_corpus_of_distinct_documents_says_so(self) -> None:
        result = run(self.tmp, "--state", "s2", "duplicates", "--folder", str(TEAM))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("nothing is duplicated", result.stdout.lower())
        data = json.loads(run(self.tmp, "--state", "s2", "duplicates", "--folder", str(TEAM),
                              "--json").stdout)
        self.assertEqual(data["near"], [])
        self.assertEqual(data["exact"], [])
        self.assertEqual(data["distinct"], data["documents"])

    def test_check_says_consolidate_and_not_dedupe_on_that_corpus(self) -> None:
        result = run(self.tmp, "--state", "s3", "check", "--folder", "vault")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("8 distinct ones", result.stdout)
        self.assertIn("Consolidate", result.stdout)
        self.assertNotIn("Gate it anyway", result.stdout)

    def test_removing_the_exact_copies_does_not_change_the_verdict(self) -> None:
        # the measurement behind the fix: dedupe alone leaves the corpus exactly as ungatable
        deduped = self.tmp / "deduped"
        deduped.mkdir()
        seen = set()
        for path in sorted((self.tmp / "vault").glob("*.md")):
            text = path.read_text(encoding="utf-8")
            if text in seen:
                continue
            seen.add(text)
            (deduped / path.name).write_text(text, encoding="utf-8")
        before = json.loads(run(self.tmp, "--state", "s4", "check", "--folder", "vault", "--json").stdout)
        after = json.loads(run(self.tmp, "--state", "s5", "check", "--folder", "deduped", "--json").stdout)
        self.assertEqual(before["verdict"], "consolidate")
        self.assertEqual(after["verdict"], "consolidate")
        self.assertEqual(after["duplicates"], 0)
        # it does not improve: measured 0.04 -> 0.035, which is the point of the test
        self.assertLessEqual(after["recall"], before["recall"] + 0.01)
        self.assertLess(after["distinct"], 25)      # still a handful of documents, not 250


    def test_the_end_of_the_path_says_what_the_corpus_is_then(self) -> None:
        """Consolidate first, then check: the reader has to be told what is left, not step one.

        The advice says consolidate, and consolidation alone does not reach a gate: 290 notes
        become 8, and 8 notes is a corpus to write in. A reader who is told only "consolidate"
        and then meets a thin-corpus warning has been given two true sentences and an afternoon.
        """
        import sys as _sys
        _sys.path.insert(0, str(ROOT))
        from trueline_gate import regress, similar

        state = self.tmp / "endstate-state"
        snap = regress.snapshot(self.tmp / "vault", state)
        groups = similar.clusters(snap["docs"])
        by_id = {d["id"]: d for d in snap["docs"]}
        consolidated = self.tmp / "consolidated"
        consolidated.mkdir()
        for n, group in enumerate(groups, 1):
            (consolidated / f"note-{n}.md").write_text(by_id[group[0]]["text"], encoding="utf-8")
        self.assertEqual(len(list(consolidated.glob("*.md"))), 8)

        result = run(self.tmp, "--state", "endstate", "check", "--folder", "consolidated")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(run(self.tmp, "--state", "endstate", "check", "--folder", "consolidated",
                              "--json").stdout)
        # it is no longer a corpus of one note repeated, and it is still not a corpus to gate
        self.assertNotEqual(data["verdict"], "consolidate")
        self.assertEqual(data["documents"], 8)
        self.assertLess(data["scored"], 40)
        self.assertIn("is thin", result.stdout)
        self.assertIn("40", result.stdout)          # the number that says when a gate starts to mean something
        self.assertGreater(data["recall"], 0.5)     # and the score did move, so the advice worked

    def test_the_residue_shows_a_merge_list_without_reading_the_notes(self) -> None:
        result = run(self.tmp, "--state", "s6", "duplicates", "--folder", "vault", "--residue")
        self.assertEqual(result.returncode, 0, result.stderr)
        # the payoff line: a group that is one note and forty numbers needs no merge at all
        self.assertIn("this group is one note and 40 numbers, keep one", result.stdout)
        data = json.loads(run(self.tmp, "--state", "s6", "duplicates", "--folder", "vault",
                              "--residue", "--json").stdout)
        first = data["residues"][0]
        self.assertEqual(len(first["group"]), 40)
        self.assertEqual(first["numbers_only"], 40)
        self.assertTrue(all(len(v) == 1 and v[0].isdigit() for v in first["adds"].values()))

    def test_the_default_output_stays_a_list_of_paths(self) -> None:
        result = run(self.tmp, "--state", "s7", "duplicates", "--folder", "vault", "--show", "1")
        self.assertNotIn("adds", result.stdout)
        self.assertIn("files say the same thing: keep one", result.stdout)


if __name__ == "__main__":
    unittest.main()
