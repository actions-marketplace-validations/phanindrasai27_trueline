"""The settings live next to the corpus, and a workflow does not have to repeat them.

A composite action's inputs are workflow YAML, so before this the folder to index was set
in a file that has nothing to do with the corpus, invisible to anyone reading the notes and
different in every repository that copied the snippet. `.trueline/config.json` is committed
with the baseline and read by both the CLI and the action, and a flag on the command line
still wins over it.

These tests run the CLI and the action's own script, because the point is what a user sees
when they get it wrong: a typo has to be an error that names the settings it does read, not
a setting that is silently ignored.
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

ROOT = Path(__file__).resolve().parent.parent
TRUELINE = [sys.executable, str(ROOT / "trueline")]
FIXTURE = ROOT / "fixtures" / "quotes"


def run(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([*TRUELINE, *args], cwd=cwd, capture_output=True, text=True)


class ConfigTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="trueline-config-"))
        shutil.copytree(FIXTURE, self.tmp / "notes")
        (self.tmp / ".trueline").mkdir()

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_config(self, value: dict) -> None:
        (self.tmp / ".trueline" / "config.json").write_text(json.dumps(value), encoding="utf-8")

    def test_the_config_supplies_the_folder_so_the_command_has_no_flags(self) -> None:
        self.write_config({"folder": "notes"})
        result = run(self.tmp, "init")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("trueline init  notes", result.stdout)
        baseline = json.loads((self.tmp / ".trueline" / "baseline.json").read_text())
        self.assertGreater(baseline["docs"], 0)

    def test_a_flag_beats_the_config(self) -> None:
        shutil.copytree(FIXTURE, self.tmp / "other")
        self.write_config({"folder": "notes"})
        result = run(self.tmp, "init", "--folder", "other")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("trueline init  other", result.stdout)

    def test_an_unknown_setting_is_an_error_that_names_the_real_ones(self) -> None:
        self.write_config({"folder": "notes", "tolerence": 0.1})
        result = run(self.tmp, "init")
        self.assertEqual(result.returncode, 2)
        self.assertIn("tolerence", result.stderr)
        self.assertIn("tolerance", result.stderr)
        self.assertIn("Nothing was run", result.stderr)

    def test_a_setting_of_the_wrong_type_says_what_it_wanted(self) -> None:
        self.write_config({"folder": "notes", "tolerance": "0.05"})
        result = run(self.tmp, "gate")
        self.assertEqual(result.returncode, 2)
        self.assertIn("tolerance is \"0.05\"", result.stderr)
        self.assertIn("must be a number", result.stderr)

    def test_a_config_named_on_the_command_line_has_to_exist(self) -> None:
        for where in (("--config", "nope.json", "init"), ("init", "--config", "nope.json")):
            with self.subTest(where=where):
                result = run(self.tmp, *where)
                self.assertEqual(result.returncode, 2)
                self.assertIn("no config file at nope.json", result.stderr)

    def test_the_global_flags_are_also_accepted_after_the_verb(self) -> None:
        self.write_config({"folder": "notes"})
        result = run(self.tmp, "init", "--state", ".trueline", "--config", ".trueline/config.json")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_no_folder_anywhere_says_where_to_put_one(self) -> None:
        result = run(self.tmp, "gate")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--folder PATH", result.stderr)
        self.assertIn(".trueline/config.json", result.stderr)

    def test_init_keeps_the_corpus_cache_out_of_git(self) -> None:
        self.write_config({"folder": "notes"})
        self.assertEqual(run(self.tmp, "init").returncode, 0)
        ignore = (self.tmp / ".trueline" / ".gitignore").read_text()
        self.assertIn("corpus/", ignore)
        self.assertIn("embeddings.json", ignore)

    def test_init_does_not_overwrite_a_gitignore_someone_wrote(self) -> None:
        self.write_config({"folder": "notes"})
        (self.tmp / ".trueline" / ".gitignore").write_text("mine\n")
        self.assertEqual(run(self.tmp, "init").returncode, 0)
        self.assertEqual((self.tmp / ".trueline" / ".gitignore").read_text(), "mine\n")


@unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "requires a POSIX Bash launcher")
class ActionReadsTheConfigTest(unittest.TestCase):
    """The workflow is three lines: the action passes no settings and the repo supplies them."""

    def test_a_workflow_with_no_inputs_gates_through_the_config_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(FIXTURE, repo / "notes")
            (repo / ".trueline").mkdir()
            (repo / ".trueline" / "config.json").write_text(
                json.dumps({"folder": "notes"}), encoding="utf-8")
            subprocess.run([*TRUELINE, "init"], cwd=repo, check=True, capture_output=True)
            output = repo / "output"
            output.write_text("")
            env = {"PATH": os.pathsep.join([str(ROOT), os.environ["PATH"]]),
                   "INPUT_INSTALL": "false", "INPUT_BASELINE_REF": "none",
                   "GITHUB_OUTPUT": str(output)}
            result = subprocess.run(["bash", str(ROOT / "scripts" / "action-gate.sh")],
                                    cwd=repo, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("verdict=pass", output.read_text(encoding="utf-8"))

    def test_with_no_folder_and_no_config_the_job_says_what_to_add(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            shutil.copytree(FIXTURE, repo / "notes")
            output = repo / "output"
            output.write_text("")
            env = {"PATH": os.pathsep.join([str(ROOT), os.environ["PATH"]]),
                   "INPUT_INSTALL": "false", "INPUT_BASELINE_REF": "none",
                   "GITHUB_OUTPUT": str(output)}
            result = subprocess.run(["bash", str(ROOT / "scripts" / "action-gate.sh")],
                                    cwd=repo, env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            self.assertIn(".trueline/config.json", result.stderr)
            self.assertIn("verdict=error", output.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
