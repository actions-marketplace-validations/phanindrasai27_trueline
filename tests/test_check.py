"""The first ten minutes on a folder, before there is a baseline to gate against.

The case this exists for: a reader arrives with search that is bad, and the gate's answer
arrives only after they have built a gate that cannot fail. `check` has to say, before any
baseline, whether the low score is their retrieval or their notes, and the two have to come
out differently because they want opposite work.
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
FIXTURE = ROOT / "fixtures" / "quotes"
TEAM = ROOT / "examples" / "team-notes"


def run(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([*TRUELINE, *args], cwd=cwd, capture_output=True, text=True)


def redundant_corpus(root: Path) -> Path:
    """The shape of a vault imported twice: boilerplate in every note, and copies."""
    notes = root / "notes"
    notes.mkdir(parents=True)
    tag = "Tags: #work #standup #daily #team #notes #update #sync #planning\n"
    for i in range(40):
        (notes / f"2026-01-{i + 1:02d} standup.md").write_text(
            f"Standup notes. Blockers: none. Notes: {i}. Talked about the dashboard again. " + tag,
            encoding="utf-8")
    for i in range(6):
        src = sorted(notes.glob("*.md"))[i]
        for copy in range(3):
            (notes / f"{src.stem} (copy {copy + 1}).md").write_text(
                src.read_text(encoding="utf-8"), encoding="utf-8")
    return notes


class CheckTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="trueline-check-"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_a_redundant_corpus_is_named_as_one_document_and_told_to_consolidate(self) -> None:
        notes = redundant_corpus(self.tmp)
        result = run(self.tmp, "--state", "state", "check", "--folder", str(notes))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("findable", result.stdout)
        self.assertIn("1 of 58 documents say something the others do not", result.stdout)
        self.assertIn("Consolidate", result.stdout)
        # the advice a bad score used to produce, which is wrong for this corpus
        self.assertNotIn("Fix retrieval first", result.stdout)
        # and no "gate it anyway": a corpus that is one note repeated is not a ratchet either
        self.assertNotIn("Gate it anyway", result.stdout)

    def test_the_verdict_is_in_the_json_and_says_consolidate(self) -> None:
        notes = redundant_corpus(self.tmp)
        result = run(self.tmp, "--state", "state", "check", "--folder", str(notes), "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual(data["verdict"], "consolidate")
        self.assertEqual(data["distinct"], 1)
        self.assertGreater(data["buckets"]["tie"], data["buckets"]["ranking"])
        self.assertGreater(data["duplicates"], 0)
        self.assertLess(data["recall"], 0.6)
        self.assertGreater(data["findable"]["share"], 0.5)

    def test_a_healthy_corpus_is_told_to_gate_it(self) -> None:
        result = run(self.tmp, "--state", "state", "check", "--folder", str(TEAM))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Run `trueline init`", result.stdout)
        self.assertIn("thin", result.stdout)      # 12 notes yield few questions, and it says so

    def test_a_small_question_set_says_what_it_cannot_tell_you(self) -> None:
        result = run(self.tmp, "--state", "state", "check", "--folder", str(FIXTURE), "--json")
        data = json.loads(result.stdout)
        self.assertIn("scored questions", data["sample_note"])
        self.assertLess(data["scored"], 40)
        self.assertIn("cannot tell you", data["sample_note"])

    def test_check_never_writes_a_baseline(self) -> None:
        run(self.tmp, "--state", "state", "check", "--folder", str(FIXTURE))
        self.assertFalse((self.tmp / "state" / "baseline.json").exists(),
                         "check is a measurement; a baseline is init's job")

    def test_the_folder_can_come_from_the_config_file(self) -> None:
        shutil.copytree(FIXTURE, self.tmp / "notes")
        (self.tmp / ".trueline").mkdir()
        (self.tmp / ".trueline" / "config.json").write_text('{"folder": "notes"}', encoding="utf-8")
        result = run(self.tmp, "check")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("trueline check", result.stdout)

    def test_no_documents_says_what_this_reads(self) -> None:
        empty = self.tmp / "empty"
        empty.mkdir()
        result = run(self.tmp, "--state", "state", "check", "--folder", str(empty))
        self.assertEqual(result.returncode, 2)
        self.assertIn("Markdown, text, HTML", result.stderr)


if __name__ == "__main__":
    unittest.main()
