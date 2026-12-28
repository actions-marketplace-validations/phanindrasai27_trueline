"""The cost record's rules, one test per rule, plus the two that decide the rung.

Every rule in `trueline_gate/cost.py` exists because there is a way to write a cost number
that looks like a measurement and is not one. The tests below are those ways, written down:
a guessed price, a zero standing in for an unknown, a ratio whose denominator is smaller
than the smallest bill, a quality over nothing, and two records that were never the same
measurement compared as if they were.

The fixtures are real records, not hand-built ones, wherever a real one can be had: the
baseline in `fixtures/baseline/` and the demo corpus's own runs.
"""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from datetime import date
from pathlib import Path
from unittest import mock

from trueline_gate import cost

ROOT = Path(__file__).resolve().parent.parent
TRUELINE = [sys.executable, str(ROOT / "trueline")]
FIXTURE = ROOT / "fixtures" / "baseline" / "baseline.json"


def load_fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def run(argv: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=300)


class PriceTableTest(unittest.TestCase):
    """C3: a price that cannot be checked is a guess wearing a currency symbol."""

    def test_the_shipped_table_is_readable_and_every_row_is_dated(self) -> None:
        prices = cost.load_prices()
        self.assertGreaterEqual(len(prices["rows"]), 2)
        for row in prices["rows"]:
            with self.subTest(sku=row["sku"]):
                self.assertTrue(row["source"].startswith("http") or row["source"])
                date.fromisoformat(row["checked_on"])
                self.assertGreater(len(row["falsifier"]), 20,
                                   "a falsifier is an observation someone could make")
                self.assertGreaterEqual(float(row["usd"]), 0)

    def _table(self, **override) -> str:
        row = {"sku": "x", "unit": "minute", "usd": 0.01, "source": "https://example.test",
               "checked_on": "2026-12-01", "falsifier": "the page says otherwise"}
        row.update(override)
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump({"format": cost.PRICE_FORMAT, "rows": [row]}, tmp)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        return tmp.name

    def test_a_row_with_no_date_is_refused(self) -> None:
        path = self._table(checked_on="")
        with self.assertRaises(SystemExit) as e:
            cost.load_prices(path)
        self.assertIn("checked_on", str(e.exception))

    def test_a_row_with_no_falsifier_is_refused(self) -> None:
        path = self._table(falsifier="")
        with self.assertRaises(SystemExit) as e:
            cost.load_prices(path)
        self.assertIn("falsifier", str(e.exception))

    def test_a_date_that_is_not_a_date_is_refused(self) -> None:
        path = self._table(checked_on="last tuesday")
        with self.assertRaises(SystemExit) as e:
            cost.load_prices(path)
        self.assertIn("yyyy-mm-dd", str(e.exception))

    def test_a_negative_price_is_refused(self) -> None:
        path = self._table(usd=-1)
        with self.assertRaises(SystemExit):
            cost.load_prices(path)

    def test_a_duplicate_sku_is_refused(self) -> None:
        row = {"sku": "x", "unit": "minute", "usd": 0.01, "source": "s", "checked_on": "2026-12-01",
               "falsifier": "f"}
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump({"format": cost.PRICE_FORMAT, "rows": [row, dict(row)]}, tmp)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        with self.assertRaises(SystemExit) as e:
            cost.load_prices(tmp.name)
        self.assertIn("repeats the sku", str(e.exception))


class RecordTest(unittest.TestCase):
    """A record that cannot be read is not a run that was cheap."""

    def test_a_file_that_is_not_a_record_is_refused(self) -> None:
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump({"hello": "world"}, tmp)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        with self.assertRaises(SystemExit) as e:
            cost.read_record(tmp.name)
        self.assertIn("does not look like a trueline record", str(e.exception))

    def test_the_four_record_shapes_are_told_apart(self) -> None:
        self.assertEqual(cost.kind_of(load_fixture()), "baseline")
        self.assertEqual(cost.kind_of({"deltas": {}, "failed": False}), "gate")
        self.assertEqual(cost.kind_of({"verdict": "x", "arms": {}}), "run")
        self.assertEqual(cost.kind_of({"documents": 3, "split_digest": "d", "arms": {}}), "init")
        self.assertIsNone(cost.kind_of({"snap": {}}))


class QuantityTest(unittest.TestCase):
    """C2: a zero is counted when the run made no metered call, and unknown is not zero."""

    def setUp(self) -> None:
        self.prices = cost.load_prices()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def record(self, **override) -> str:
        rec = load_fixture()
        rec.update(override)
        path = self.tmp / "rec.json"
        path.write_text(json.dumps(rec), encoding="utf-8")
        return str(path)

    def price(self, path: str, **kw) -> dict:
        kw.setdefault("prices", self.prices)
        kw.setdefault("priced_on", date(2026, 12, 28))
        return cost.costed(path, **kw)

    def test_a_run_with_no_metered_call_counts_zero_tokens(self) -> None:
        rec = self.price(self.record(metered_calls=0))
        self.assertEqual(rec["quantities"]["tokens"]["value"], 0)
        self.assertEqual(rec["quantities"]["tokens"]["provenance"], cost.COUNTED)

    def test_a_record_that_names_calls_but_no_tokens_is_not_measured(self) -> None:
        rec = self.price(self.record(metered_calls=4))
        tokens = rec["quantities"]["tokens"]
        self.assertIsNone(tokens["value"])
        self.assertEqual(tokens["provenance"], cost.NOT_MEASURED)
        self.assertIn("tokens", [m.get("quantity") for m in rec["not_measured"]])

    def test_absent_wall_time_is_not_zero_dollars(self) -> None:
        rec = self.price(self.record(), runner="github-actions/linux-2-core")
        dollars = rec["quantities"]["dollars"]
        self.assertIsNone(dollars["value"])
        self.assertEqual(dollars["provenance"], cost.NOT_MEASURED)
        self.assertIn("--billed-minutes", dollars["why"])

    def test_a_billed_minute_is_rounded_up_and_priced_from_the_row(self) -> None:
        rec = self.price(self.record(wall_ms=400.0, created="2027-01-05T09:00:00"),
                         runner="github-actions/linux-2-core")
        dollars = rec["quantities"]["dollars"]
        self.assertEqual(dollars["billed_minutes"], 1)
        self.assertEqual(dollars["value"], 0.006)
        self.assertEqual(dollars["price_row"], "github-actions/linux-2-core")
        self.assertEqual(dollars["provenance"], cost.COUNTED)

    def test_a_runner_the_table_does_not_hold_is_not_priced(self) -> None:
        rec = self.price(self.record(wall_ms=400.0), runner="some-cloud/gpu-8")
        dollars = rec["quantities"]["dollars"]
        self.assertIsNone(dollars["value"])
        self.assertEqual(dollars["provenance"], cost.NOT_MEASURED)
        self.assertIn("no price row", dollars["why"])

    def test_a_stale_price_row_turns_dollars_into_an_estimate(self) -> None:
        rec = self.price(self.record(wall_ms=400.0, created="2027-01-05T09:00:00"),
                         runner="github-actions/linux-2-core", priced_on=date(2027, 6, 1))
        dollars = rec["quantities"]["dollars"]
        self.assertEqual(dollars["provenance"], cost.ESTIMATED)
        self.assertTrue(dollars["stale"])
        self.assertTrue(rec["estimated"])
        self.assertEqual(rec["estimated_inputs"], ["dollars"])
        self.assertIn("days before this record was priced", dollars["why"])

    def test_latency_is_counted_from_the_record_and_the_machine_is_named(self) -> None:
        rec = self.price(self.record())
        self.assertEqual(rec["quantities"]["latency"]["provenance"], cost.COUNTED)
        self.assertIsNotNone(rec["quantities"]["latency"]["median_ms"])
        self.assertIn("platform", rec["run"]["machine"])
        self.assertIn("python", rec["run"]["machine"])


class ReviewMinutesTest(unittest.TestCase):
    """The one cost a run cannot know. C2 again, in the place it matters most."""

    def setUp(self) -> None:
        self.prices = cost.load_prices()
        self.path = str(FIXTURE)

    def test_not_measured_by_default_and_the_ratio_is_named_not_dropped(self) -> None:
        rec = cost.costed(self.path, prices=self.prices, priced_on=date(2026, 12, 28))
        self.assertIsNone(rec["quantities"]["review_minutes"]["value"])
        self.assertEqual(rec["quantities"]["review_minutes"]["provenance"], cost.NOT_MEASURED)
        named = [m.get("ratio") for m in rec["not_measured"]]
        self.assertIn("questions passing per review minute", named)
        self.assertNotIn("questions passing per review minute",
                         [e["name"] for e in rec["per_unit"]])

    def test_reported_minutes_are_estimated_and_say_so(self) -> None:
        """A person typing a number is not a measurement of anything, and nobody checks a clock."""
        rec = cost.costed(self.path, prices=self.prices, priced_on=date(2026, 12, 28),
                          review_minutes=12)
        review = rec["quantities"]["review_minutes"]
        self.assertEqual(review["provenance"], cost.ESTIMATED)
        self.assertIn("reported by the operator at invocation, not measured", review["basis"])
        self.assertIn("questions passing per review minute",
                      [e["name"] for e in rec["per_unit"]])
        self.assertTrue(rec["estimated"])
        self.assertEqual(rec["estimated_inputs"], ["review_minutes"])

    def test_an_estimate_is_marked_estimated_and_carries_its_reason(self) -> None:
        rec = cost.costed(self.path, prices=self.prices, priced_on=date(2026, 12, 28),
                          estimate_review_minutes=12,
                          estimate_because="read time for 6 failures, guessed from last month")
        review = rec["quantities"]["review_minutes"]
        self.assertEqual(review["provenance"], cost.ESTIMATED)
        self.assertIn("guessed from last month", review["basis"])
        self.assertTrue(rec["estimated"])
        self.assertEqual(rec["estimated_inputs"], ["review_minutes"])
        ratio = next(e for e in rec["per_unit"] if "review minute" in e["name"])
        self.assertEqual(ratio["provenance"], cost.ESTIMATED)

    def test_an_estimate_with_no_reason_is_refused(self) -> None:
        with self.assertRaises(SystemExit) as e:
            cost.costed(self.path, prices=self.prices, estimate_review_minutes=12)
        self.assertIn("--estimate-because", str(e.exception))


class RatioTest(unittest.TestCase):
    """C1 and C6: a ratio inherits the weakest input, and a denominator under a cent is not a result."""

    def setUp(self) -> None:
        self.prices = cost.load_prices()

    def test_a_per_dollar_ratio_under_a_cent_says_it_is_not_informative(self) -> None:
        rec = cost.costed(str(FIXTURE), prices=self.prices, priced_on=date(2026, 12, 28),
                          runner="github-actions/linux-2-core", billed_minutes=1)
        entry = next(e for e in rec["per_unit"] if e["name"] == "questions passing per dollar")
        self.assertFalse(entry["informative"])
        self.assertIn("smallest bill", entry["why"])
        self.assertGreater(entry["value"], 1)          # printed, and labelled, not hidden

    def test_the_quality_is_the_grader_and_says_where_it_came_from(self) -> None:
        rec = cost.costed(str(FIXTURE), prices=self.prices, priced_on=date(2026, 12, 28))
        self.assertEqual(rec["quality"]["provenance"], cost.COUNTED)
        self.assertEqual(rec["quality"]["recall"], 1.0)
        self.assertIn("arms.C", rec["quality"]["source"])
        self.assertIn("counting questions", rec["quality"]["source"])

    def test_a_quality_over_no_questions_emits_no_ratio(self) -> None:
        rec = load_fixture()
        rec["arms"] = {"C": {"recall@k": 0.0, "passed": 0, "n": 0}}
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump(rec, tmp)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        out = cost.costed(tmp.name, prices=self.prices, priced_on=date(2026, 12, 28))
        self.assertEqual(out["quality"]["provenance"], cost.NOT_MEASURED)
        self.assertEqual(out["per_unit"], [])
        self.assertIn("rate over nothing is not a rate",
                      " ".join(m["why"] for m in out["not_measured"]))

    def test_an_arm_with_no_question_passing_does_not_divide_by_zero(self) -> None:
        rec = load_fixture()
        rec["arms"] = {"C": {"recall@k": 0.0, "passed": 0, "n": 27}}
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump(rec, tmp)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        out = cost.costed(tmp.name, prices=self.prices, priced_on=date(2026, 12, 28),
                          runner="github-actions/linux-2-core", billed_minutes=1)
        named = [m.get("ratio") for m in out["not_measured"]]
        self.assertIn("dollars per question", named)
        self.assertNotIn("dollars per question", [e["name"] for e in out["per_unit"]])


class ComparisonTest(unittest.TestCase):
    """C7, and the rung's own question: can a cheaper arm do the same job."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp())
        for state in ("a", "b", "c"):
            (cls.tmp / state).mkdir()
        demo = ROOT / "demo" / "corpus-v1"
        if not demo.exists():
            subprocess.run([sys.executable, str(ROOT / "demo" / "make_demo.py")], cwd=ROOT,
                           capture_output=True, timeout=300)
        # the same corpus and the same questions, two instruments: the built-in bm25, and a
        # retriever that returns corpus order. A real pair, measured, not a hand-written one.
        r = run(TRUELINE + ["--state", str(cls.tmp / "a"), "init", "--folder", str(demo), "--json"], ROOT)
        assert r.returncode == 0, r.stderr
        r = run(TRUELINE + ["--state", str(cls.tmp / "b"), "init", "--folder", str(demo),
                            "--retriever", "tests.fake_retriever:make_order", "--json"], ROOT)
        assert r.returncode == 0, r.stderr
        # a third record over the same corpus with a smaller question set: a different
        # measurement, so the comparison has to refuse it
        r = run(TRUELINE + ["--state", str(cls.tmp / "c"), "init", "--folder", str(demo),
                            "--questions", "12", "--json"], ROOT)
        assert r.returncode == 0, r.stderr

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp)

    def price(self, **kw) -> dict:
        kw.setdefault("prices", cost.load_prices())
        kw.setdefault("priced_on", date(2026, 12, 28))
        kw.setdefault("runner", "github-actions/linux-2-core")
        return kw

    def test_a_comparison_names_the_questions_that_flipped(self) -> None:
        out = cost.compare(self.tmp / "a" / "baseline.json", self.tmp / "b" / "baseline.json",
                           **self.price())
        self.assertGreater(len(out["flips"]["lost"]), 0)
        self.assertEqual(out["flips"]["won"], [])
        self.assertLess(out["flips"]["p"], 0.05)
        self.assertTrue(out["flips"]["distinguishable"])
        self.assertEqual(out["delta"]["recall"], -out["a"]["quality"]["recall"])
        self.assertIsNotNone(out["delta"]["scoring_ms"])

    def test_two_records_over_different_questions_are_refused(self) -> None:
        with self.assertRaises(SystemExit) as e:
            cost.compare(self.tmp / "a" / "baseline.json", self.tmp / "c" / "baseline.json",
                         **self.price())
        self.assertIn("did not measure the same questions", str(e.exception))
        self.assertIn("arithmetic dressed as evaluation", str(e.exception))

    def test_the_comparison_says_when_the_flips_could_be_noise(self) -> None:
        a = json.loads((self.tmp / "a" / "baseline.json").read_text())
        b = json.loads((self.tmp / "b" / "baseline.json").read_text())
        # one question lost, and nothing else: p=1.0 under the paired test
        ids = [q for q, v in a["per_question"].items() if v.get("pass")]
        b["per_question"] = {q: dict(v) for q, v in a["per_question"].items()}
        b["per_question"][ids[0]]["pass"] = False
        pa = self.tmp / "one-a.json"
        pb = self.tmp / "one-b.json"
        pa.write_text(json.dumps(a))
        pb.write_text(json.dumps(b))
        out = cost.compare(pa, pb, **self.price())
        self.assertEqual(len(out["flips"]["lost"]), 1)
        self.assertFalse(out["flips"]["distinguishable"])
        self.assertIn("not distinguishable from noise", cost.render_comparison(out))


class TheRecordNamesTheRunTest(unittest.TestCase):
    """One run's cost is one run's cost, and the record has to say which run."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp())
        cls.state = cls.tmp / "state"
        demo = ROOT / "demo" / "corpus-v1"
        if not demo.exists():
            subprocess.run([sys.executable, str(ROOT / "demo" / "make_demo.py")], cwd=ROOT,
                           capture_output=True, timeout=300)
        cls.demo = demo
        r = run(TRUELINE + ["--state", str(cls.state), "init", "--folder", str(demo), "--json"], ROOT)
        assert r.returncode == 0, r.stderr
        cls.init_record = json.loads(r.stdout)
        (cls.tmp / "init.json").write_text(json.dumps(cls.init_record))

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp)

    def test_init_records_wall_time_and_a_counted_zero_for_metered_calls(self) -> None:
        self.assertIn("wall_ms", self.init_record)
        self.assertGreater(self.init_record["wall_ms"], 0)
        self.assertEqual(self.init_record["metered_calls"], 0)
        self.assertTrue(self.init_record["command"].startswith("trueline "))
        self.assertEqual(self.init_record["exit"], 0)

    def test_the_cost_record_names_the_command_the_exit_and_the_machine(self) -> None:
        path = self.tmp / "init.json"
        path.write_text(json.dumps(self.init_record))
        rec = cost.costed(path, prices=cost.load_prices(), priced_on=date(2026, 12, 28),
                          runner="github-actions/linux-2-core")
        self.assertIn("trueline", rec["run"]["command"])
        self.assertEqual(rec["run"]["exit"], 0)
        self.assertTrue(rec["run"]["command_recorded"])
        self.assertEqual(rec["run"]["corpus"]["digest"], self.init_record["digest"])
        self.assertEqual(rec["run"]["questions"]["dev"], self.init_record["dev"])
        self.assertIn("platform", rec["run"]["machine"])
        self.assertIn("re-run the command", rec["falsifier"])

    def test_a_gate_record_is_priced_too(self) -> None:
        r = run(TRUELINE + ["--state", str(self.state), "gate", "--folder", str(self.demo), "--json"],
                ROOT)
        self.assertEqual(r.returncode, 0, r.stderr)
        path = self.tmp / "gate.json"
        path.write_text(r.stdout)
        rec = cost.costed(path, prices=cost.load_prices(), priced_on=date(2026, 12, 28),
                          runner="github-actions/linux-2-core")
        self.assertEqual(rec["run"]["kind"], "gate")
        self.assertEqual(rec["quality"]["provenance"], cost.COUNTED)
        self.assertIn("deltas.C.after", rec["quality"]["source"])

    def test_the_json_and_the_text_are_the_same_record(self) -> None:
        r = run(TRUELINE + ["cost", "--record", str(self.tmp / "init.json"), "--json",
                            "--format", "trueline",
                            "--priced-on", "2026-12-28", "--runner",
                            "github-actions/linux-2-core"], ROOT)
        self.assertEqual(r.returncode, 0, r.stderr)
        rec = json.loads(r.stdout)
        text = cost.render(rec)
        self.assertIn(rec["run"]["record"], text)
        self.assertIn("falsifier", text)
        self.assertIn(rec["quality"]["unit"], text)


class CounterTest(unittest.TestCase):
    """The metered-call count is read from where the call happens, not asserted as a constant.

    The first version of this field printed `0` from the code. A test asserted that, so it
    passed whatever the code did: add a model call to the gate path and every record would
    still say zero. These tests fail if the field goes back to a constant.
    """

    def test_a_call_to_a_remote_endpoint_is_counted_and_metered(self) -> None:
        from trueline_gate import llm
        llm.usage.reset()
        body = json.dumps({"choices": [{"message": {"content": "yes"}}],
                           "usage": {"prompt_tokens": 11, "completion_tokens": 2}}).encode()

        class Fake:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return body

        old = llm.BASE_URL
        llm.BASE_URL = "https://api.example.test/v1"
        self.addCleanup(setattr, llm, "BASE_URL", old)
        with unittest.mock.patch("urllib.request.urlopen", return_value=Fake()):
            self.assertEqual(llm.chat([{"role": "user", "content": "x"}]), "yes")
        self.assertEqual(llm.usage.calls, 1)
        self.assertEqual(llm.usage.metered_calls, 1)
        self.assertEqual(llm.usage.tokens_in, 11)
        self.assertEqual(llm.usage.tokens_out, 2)

    def test_a_call_to_a_local_endpoint_is_counted_and_not_metered(self) -> None:
        from trueline_gate import llm
        llm.usage.reset()
        body = json.dumps({"choices": [{"message": {"content": "yes"}}]}).encode()

        class Fake:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return body

        old = llm.BASE_URL
        llm.BASE_URL = "http://127.0.0.1:8080/v1"
        self.addCleanup(setattr, llm, "BASE_URL", old)
        with unittest.mock.patch("urllib.request.urlopen", return_value=Fake()):
            llm.chat([{"role": "user", "content": "x"}])
        self.assertEqual(llm.usage.calls, 1)
        self.assertEqual(llm.usage.metered_calls, 0)

    def test_a_gate_record_reads_the_counter(self) -> None:
        """Set the counter to 3 and the record has to say 3, not the constant."""
        from trueline_gate import cli, llm
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        demo = ROOT / "demo" / "corpus-v1"
        if not demo.exists():
            subprocess.run([sys.executable, str(ROOT / "demo" / "make_demo.py")], cwd=ROOT,
                           capture_output=True, timeout=300)
        state = tmp / "s"
        r = run(TRUELINE + ["--state", str(state), "init", "--folder", str(demo), "--json"], ROOT)
        self.assertEqual(r.returncode, 0, r.stderr)
        stub = mock.Mock(metered_calls=3, calls=3)
        stub.reset = lambda: None
        buf = io.StringIO()
        with mock.patch.object(llm, "usage", stub), contextlib.redirect_stdout(buf):
            cli.main(["gate", "--state", str(state), "--folder", str(demo), "--json"])
        self.assertEqual(json.loads(buf.getvalue())["metered_calls"], 3)


class SampledGateTest(unittest.TestCase):
    """A sampled gate priced as if it scored everything is wrong in the flattering direction."""

    def test_a_sampled_gate_says_so_in_the_record(self) -> None:
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        demo = ROOT / "demo" / "corpus-v1"
        if not demo.exists():
            subprocess.run([sys.executable, str(ROOT / "demo" / "make_demo.py")], cwd=ROOT,
                           capture_output=True, timeout=300)
        state = tmp / "s"
        r = run(TRUELINE + ["--state", str(state), "init", "--folder", str(demo), "--json"], ROOT)
        self.assertEqual(r.returncode, 0, r.stderr)
        r = run(TRUELINE + ["--state", str(state), "gate", "--folder", str(demo),
                            "--sample", "20", "--json"], ROOT)
        self.assertIn(r.returncode, (0, 1), r.stderr)
        rec = json.loads(r.stdout)
        self.assertTrue(rec["sampled"])
        path = tmp / "gate.json"
        path.write_text(r.stdout)
        out = cost.costed(path, prices=cost.load_prices())
        self.assertTrue(out["quality"]["sampled"])
        self.assertIn("sampled:", cost.render(out))

    def test_an_unsampled_gate_does_not(self) -> None:
        rec = json.loads((ROOT / "fixtures" / "baseline" / "baseline.json").read_text())
        self.assertFalse(cost._quality({"deltas": {}, "dev_questions": 1}, "gate", "C")["sampled"])


class PricedOnTest(unittest.TestCase):
    """A record is a claim about a run, and a run has a date."""

    def test_the_pricing_date_defaults_to_the_records_own_date(self) -> None:
        rec = load_fixture()          # created 2026-12-18
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump(rec, tmp)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        out = cost.costed(tmp.name, prices=cost.load_prices(), runner="github-actions/linux-2-core",
                          billed_minutes=1)
        self.assertEqual(out["run"]["priced_on"], "2026-12-18")
        self.assertEqual(out["run"]["priced_on_source"], "the record's own date")

    def test_an_old_run_priced_today_downgrades_a_row_that_is_now_stale(self) -> None:
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump(load_fixture(), tmp)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        out = cost.costed(tmp.name, prices=cost.load_prices(), runner="github-actions/linux-2-core",
                          billed_minutes=1, priced_on=date(2027, 6, 1))
        self.assertEqual(out["run"]["priced_on_source"], "supplied on the command line")
        self.assertEqual(out["quantities"]["dollars"]["provenance"], cost.ESTIMATED)

    def test_a_row_read_after_the_run_is_an_estimate_for_that_run(self) -> None:
        """The fixture ran on 2026-12-18 and the price rows were read on 2026-12-28."""
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump(load_fixture(), tmp)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        out = cost.costed(tmp.name, prices=cost.load_prices(), runner="github-actions/linux-2-core",
                          billed_minutes=1)
        dollars = out["quantities"]["dollars"]
        self.assertEqual(dollars["provenance"], cost.ESTIMATED)
        self.assertFalse(dollars["stale"])
        self.assertIn("after the run on 2026-12-18", dollars["why"])
        self.assertEqual(out["estimated_inputs"], ["dollars"])

    def test_a_row_read_before_the_run_stays_counted(self) -> None:
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        rec = load_fixture()
        rec["created"] = "2027-01-05T09:00:00"
        json.dump(rec, tmp)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        out = cost.costed(tmp.name, prices=cost.load_prices(), runner="github-actions/linux-2-core",
                          billed_minutes=1)
        dollars = out["quantities"]["dollars"]
        self.assertEqual(dollars["provenance"], cost.COUNTED)
        self.assertFalse(dollars["stale"])
        self.assertFalse(out["estimated"])


class BasisSchemaTest(unittest.TestCase):
    """The emitted record is basis's cost schema, and the four rules its guard checks hold.

    basis is the family's format standard, so the emitter conforms rather than asking a reader
    to translate. The assertions below are the guard's rules written out on this side: a
    counted quantity that names nothing, a dollar figure its own quantities do not produce, or
    a ratio that does not name its inputs all fail here without basis being installed.
    """

    def emit(self, path, **kw) -> dict:
        kw.setdefault("prices", cost.load_prices())
        priced = cost.costed(path, **kw)
        rec = cost.read_record(path)
        return cost.basis_record(priced, source={
            "record": str(path), "wall_ms": rec.get("wall_ms"),
            "metered_calls": rec.get("metered_calls")})

    def assert_holds(self, record: dict) -> None:
        from datetime import date as _d
        rows = record["price_table"]["rows"]
        _d.fromisoformat(record["priced_on"])
        for row in rows:
            self.assertTrue(row["sku"])
            self.assertTrue(str(row["source"]).strip())
            self.assertIsInstance(row["usd"], (int, float))
            _d.fromisoformat(row["checked_on"])
        by_sku = {r["sku"]: r for r in rows}
        computed, state = 0.0, "counted"
        for name, q in record["quantities"].items():
            if name == "dollars":
                continue
            if q["provenance"] == "not_measured":
                self.assertTrue(str(q.get("why") or "").strip(), f"{name} has no why")
                if q.get("sku"):
                    state = "not_measured"
                continue
            if q["provenance"] == "estimated":
                state = "estimated"
            else:
                # only a counted quantity has to name its evidence: that is the guard's rule
                self.assertIn(q.get("about"), ("run", "world"),
                              f"{name} does not say what it is about")
                found = cost._dig(record, q["in_record"])
                self.assertEqual(found, q["value"],
                                 f"{name} traces to {q['in_record']} which holds {found!r}")
            if q.get("sku") in by_sku:
                row = by_sku[q["sku"]]
                computed += float(q["value"]) / float(row.get("per") or 1) * float(row["usd"])
        dollars = record["quantities"]["dollars"]
        self.assertIn(dollars["provenance"], ("counted", "estimated", "not_measured"))
        if dollars["provenance"] == "not_measured":
            self.assertIsNone(dollars["value"])
            self.assertTrue(str(dollars.get("why") or "").strip())
        else:
            self.assertAlmostEqual(dollars["value"], computed, places=4)
            # the guard's rule, not a stricter one: counted needs a counted computation, and an
            # estimate needs a computation to estimate (a row read after the run makes this case)
            if dollars["provenance"] == "counted":
                self.assertEqual(state, "counted")
            else:
                self.assertNotEqual(state, "not_measured")
        for name, ratio in record["ratios"].items():
            self.assertTrue(ratio.get("inputs"), f"{name} names no inputs")
            if ratio["provenance"] == "counted":
                for side in ratio["inputs"]:
                    prov = (record["quality"]["provenance"] if side == "quality"
                            else record["quantities"][side]["provenance"])
                    self.assertEqual(prov, "counted", f"{name} is counted over a {prov} {side}")
        if dollars["value"]:
            expected = record["quality"]["value"] / dollars["value"]
            self.assertAlmostEqual(record["ratios"]["per_dollar"]["value"], expected, places=2)

    def test_the_emitted_record_holds_every_rule(self) -> None:
        rec = self.emit(FIXTURE, runner="github-actions/linux-2-core", billed_minutes=1)
        self.assertEqual(rec["format"], cost.BASIS_FORMAT)
        self.assert_holds(rec)

    def test_the_published_number_does_not_move(self) -> None:
        rec = self.emit(FIXTURE, runner="github-actions/linux-2-core", billed_minutes=1,
                        review_minutes=12)
        # 7 questions passing over one billed minute at $0.006, the fixture's own numbers
        self.assertEqual(rec["ratios"]["per_dollar"]["value"], 1166.6667)
        self.assertEqual(rec["ratios"]["per_review_minute"]["value"], 0.5833)
        self.assertEqual(rec["ratios"]["per_review_minute"]["provenance"], "estimated")
        self.assert_holds(rec)

    def test_an_estimated_review_minute_carries_its_reason_and_its_state(self) -> None:
        rec = self.emit(FIXTURE, runner="github-actions/linux-2-core", billed_minutes=1,
                        estimate_review_minutes=12, estimate_because="read last month")
        self.assertEqual(rec["quantities"]["review_minutes"]["provenance"], "estimated")
        self.assertEqual(rec["ratios"]["per_review_minute"]["provenance"], "estimated")
        self.assert_holds(rec)

    def test_a_record_with_no_wall_time_is_not_measured_not_zero(self) -> None:
        rec = self.emit(FIXTURE, runner="github-actions/linux-2-core")
        self.assertEqual(rec["quantities"]["dollars"]["provenance"], "not_measured")
        self.assertEqual(rec["ratios"]["per_dollar"]["provenance"], "not_measured")
        self.assert_holds(rec)

    def test_a_runner_the_table_does_not_hold_is_not_measured_and_still_holds(self) -> None:
        rec = self.emit(FIXTURE, runner="some-cloud/gpu-8", billed_minutes=1)
        self.assertEqual(rec["quantities"]["dollars"]["provenance"], "not_measured")
        self.assertIn("no price row", rec["quantities"]["dollars"]["why"])
        self.assertEqual(rec["ratios"]["per_dollar"]["provenance"], "not_measured")
        self.assert_holds(rec)

    def test_the_record_says_which_ratios_are_counted_in_one_line(self) -> None:
        rec = self.emit(FIXTURE, runner="github-actions/linux-2-core", billed_minutes=1,
                        review_minutes=9)
        # this fixture ran before the price rows were read, so both sides are estimates
        self.assertEqual(rec["ratios_counted"], [])
        self.assertEqual(rec["ratios_estimated"], ["per_dollar", "per_review_minute"])
        # and on a run the rows could have priced, only the review axis is an estimate
        dated = load_fixture()
        dated["created"] = "2027-01-05T09:00:00"
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump(dated, tmp)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        rec = self.emit(tmp.name, runner="github-actions/linux-2-core", billed_minutes=1,
                        review_minutes=9)
        self.assertEqual(rec["ratios_counted"], ["per_dollar"])
        self.assertEqual(rec["ratios_estimated"], ["per_review_minute"])

    def test_the_quality_is_a_count_with_its_denominator(self) -> None:
        rec = self.emit(FIXTURE, runner="github-actions/linux-2-core", billed_minutes=1)
        self.assertEqual(rec["quality"]["value"], 7)
        self.assertEqual(rec["quality"]["of"], 7)
        self.assertIn("7 questions", rec["ratios"]["per_dollar"]["comparable_only_with"])

    def test_the_old_schema_is_still_emitted_on_request(self) -> None:
        r = run(TRUELINE + ["cost", "--record", str(FIXTURE), "--json", "--format", "trueline"], ROOT)
        self.assertEqual(r.returncode, 0, r.stderr)
        rec = json.loads(r.stdout)
        self.assertEqual(rec["format"], cost.FORMAT)
        self.assertIn("per_unit", rec)


if __name__ == "__main__":
    unittest.main()
