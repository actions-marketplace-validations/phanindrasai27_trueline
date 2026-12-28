"""The label `check` puts on a corpus, tested branch by branch.

Every branch ends in different work, so the order of the tests is the decision: a corpus that is
one note written many times has to be called consolidate before it is called a tie problem,
because dedupe does not fix it and that was the bug.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from trueline_gate.triage import _verdict

FLAT = {"found": 0.1, "tie": 0.1, "vocabulary": 0.0, "ranking": 0.1}


def shares(**kw):
    return {**FLAT, **kw}


class VerdictTest(unittest.TestCase):
    def test_nothing_to_measure(self) -> None:
        self.assertEqual(_verdict(shares(), 1.0, 0.0, 3, 3, 4), "empty")
        self.assertEqual(_verdict(shares(), 1.0, 0.0, 30, 40, 2), "empty")

    def test_one_note_written_many_times_is_consolidate_not_ties(self) -> None:
        self.assertEqual(_verdict(shares(tie=0.95), 1.0, 0.04, 8, 290, 99), "consolidate")

    def test_a_distinct_corpus_with_many_ties_is_ties(self) -> None:
        self.assertEqual(_verdict(shares(tie=0.7), 1.0, 0.2, 290, 290, 99), "ties")

    def test_vocabulary_and_unfindable_and_ranking(self) -> None:
        self.assertEqual(_verdict(shares(vocabulary=0.6), 1.0, 0.2, 290, 290, 99), "vocabulary")
        self.assertEqual(_verdict(shares(), 0.3, 0.2, 290, 290, 99), "unfindable")
        self.assertEqual(_verdict(shares(ranking=0.5), 1.0, 0.2, 290, 290, 99), "ranking")

    def test_healthy_and_mixed(self) -> None:
        self.assertEqual(_verdict(shares(found=0.93), 1.0, 0.93, 163, 163, 57), "healthy")
        self.assertEqual(_verdict(shares(found=0.55, tie=0.42), 1.0, 0.57, 4000, 4000, 246), "mixed")

    def test_a_small_corpus_is_never_called_consolidate(self) -> None:
        # 12 notes holding 12 distinct documents: small, but not one document repeated
        self.assertEqual(_verdict(shares(found=1.0), 1.0, 1.0, 12, 12, 11), "healthy")


if __name__ == "__main__":
    unittest.main()
