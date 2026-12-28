"""Cost is a dimension of a recorded run, not a property of a tool.

A run record already says how good the result was: recall@k over the dev questions, the
number that passed, the paired test over the questions that changed state. It does not say
what that quality cost, so a reader cannot tell a cheap improvement from an expensive one.
This module adds the second half, reads nothing but a record that already exists, and runs
nothing.

Four quantities, each of which says how it is known:

    tokens          counted        the record names the metered model calls it made
    dollars         counted        a counted quantity times a dated price row, with the row named
    latency         counted        seconds of this machine, and the record names the machine
    review minutes  not measured   unless a person records them, because no run can know

Three states, never blurred:

    counted        read from the record, or arithmetic on numbers read from it
    estimated      supplied as an estimate, with the reason kept beside it
    not_measured   no number exists; the record says so rather than printing a zero

The rules, each with a test in tests/test_cost.py:

    C1  A ratio is counted only when every input under it is counted. Otherwise it is
        estimated, and `estimated_inputs` names the input that made it so.
    C2  A zero is counted when the run made no metered call. Unknown is not zero: an absent
        quantity is `not_measured`, never 0.
    C3  Dollars need a price row. A runner or model the table does not hold is not priced,
        because a guessed price is the same sin as a guessed effect size.
    C4  A price row older than STALE_AFTER days turns dollars into an estimate and names the
        row that went stale, and so does a row read after the run it prices: nobody could have
        known that price when the run happened, whatever the row's age.
    C5  Quality is read from the grader the record already ran, never recomputed here and
        never replaced by a score of this module's invention. A quality over zero questions
        is unproven, and no ratio is emitted from it.
    C6  A per-unit figure whose denominator is below the smallest bill (a cent) is printed
        with `informative: false`: it is arithmetic, not a result.
    C7  A comparison refuses two records that did not measure the same question set, because
        then the quality side is not the same measurement.

Why the record and not the tool: one run's cost is one run's cost. The record names the
command, its exit code, the corpus and baseline digests, the question counts, the arm, the
retriever and the machine, so a number cannot be lifted out and quoted as a property of the
tool the first time someone repeats it.
"""
from __future__ import annotations

import json
import math
import os
import platform
from datetime import date
from pathlib import Path

from . import regress

FORMAT = "trueline-cost/1"
PRICE_FORMAT = "trueline-prices/1"
PRICES = Path(__file__).with_name("prices.json")

COUNTED, ESTIMATED, NOT_MEASURED = "counted", "estimated", "not_measured"

STALE_AFTER = 90          # days a price row stays current
CENT = 0.01               # the smallest bill; below it a per-dollar ratio is arithmetic

CANNOT_SEE = [
    "the price of the machine you already own: a local run is priced at zero metered dollars "
    "because no service is metered, not because the machine is free",
    "what it cost to write the corpus, or to run the pipeline that produced it",
    "the cost of a wrong verdict: a gate that passes a regression costs more than any number "
    "in this record, and nothing here prices it",
    "any quantity this record did not capture; those are listed in `not_measured` rather than "
    "estimated",
    "prices after the day the row was checked; a stale row turns dollars into an estimate",
]


# ------------------------------------------------------------------ the price table

def load_prices(path: str | Path | None = None) -> dict:
    """Read and validate the price table. A row that cannot be checked is a config error."""
    p = Path(path) if path else PRICES
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SystemExit(f"{p} is not readable as a price table ({exc.__class__.__name__}: "
                         f"{exc}). A table is JSON: {{\"format\": \"{PRICE_FORMAT}\", "
                         f"\"rows\": [...]}}.")
    if not isinstance(raw, dict) or raw.get("format") != PRICE_FORMAT:
        raise SystemExit(f"{p} is not a {PRICE_FORMAT} table: its `format` field has to say "
                         f"so, or a table of something else would be read as prices.")
    rows = raw.get("rows")
    if not isinstance(rows, list) or not rows:
        raise SystemExit(f"{p} has no rows: a table with no prices cannot price a run.")
    seen = set()
    for i, row in enumerate(rows, 1):
        where = f"{p}, row {i}"
        if not isinstance(row, dict):
            raise SystemExit(f"{where} is not an object.")
        for field in ("sku", "unit", "usd", "source", "checked_on", "falsifier"):
            if field not in row or row[field] in ("", None):
                raise SystemExit(
                    f"{where} has no {field}. Every row carries the page it was read from "
                    f"(`source`), the day it was read (`checked_on`) and the observation that "
                    f"would make it wrong (`falsifier`): a price with no date is a guess, and a "
                    f"price that cannot be checked is a guess wearing a currency symbol.")
        if not isinstance(row["usd"], (int, float)) or isinstance(row["usd"], bool) or row["usd"] < 0:
            raise SystemExit(f"{where} ({row['sku']}) has usd {row['usd']!r}: a price is a "
                             f"non-negative number.")
        try:
            date.fromisoformat(str(row["checked_on"]))
        except ValueError:
            raise SystemExit(f"{where} ({row['sku']}) has checked_on {row['checked_on']!r}: a "
                             f"date is yyyy-mm-dd, the day the price was read.")
        if row["sku"] in seen:
            raise SystemExit(f"{where} repeats the sku {row['sku']!r}: one row per thing a run "
                             f"can consume, or which price applies is ambiguous.")
        seen.add(row["sku"])
    return raw


def row_for(prices: dict, sku: str) -> dict | None:
    return next((r for r in prices["rows"] if r["sku"] == sku), None)


# ------------------------------------------------------------------ the record

def read_record(path: str | Path) -> dict:
    """Read a saved run: a baseline.json, or the `--json` output of init, run or gate."""
    p = Path(path)
    try:
        rec = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SystemExit(f"{p} is not readable as a run record ({exc.__class__.__name__}: "
                         f"{exc}). It is a baseline.json, or the output of `trueline init|run|"
                         f"gate --json` saved to a file.")
    if not isinstance(rec, dict) or kind_of(rec) is None:
        raise SystemExit(f"{p} does not look like a trueline record: none of the shapes of "
                         f"`init --json`, `run --json`, `gate --json` or a baseline.json. "
                         f"Nothing was priced, because a record that cannot be read is not a "
                         f"run that was cheap.")
    return rec


def kind_of(rec: dict) -> str | None:
    """Which command wrote this record. Shape, not a version field, so old records work."""
    if "per_question" in rec and "digest" in rec and "arms" in rec:
        return "baseline"
    if "deltas" in rec and "failed" in rec:
        return "gate"
    if "verdict" in rec and "arms" in rec:
        return "run"
    if "documents" in rec and "split_digest" in rec and "arms" in rec:
        return "init"
    return None


def question_set(rec: dict) -> tuple[str, str] | None:
    """What makes two records the same measurement: the split, or the question ids."""
    if rec.get("split_digest"):
        return ("split_digest", str(rec["split_digest"]))
    if isinstance(rec.get("per_question"), dict) and rec["per_question"]:
        return ("questions", ",".join(sorted(rec["per_question"])))
    return None


# ------------------------------------------------------------------ quantities

def _quality(rec: dict, kind: str, arm: str) -> dict:
    """The quality side, read from the grader the record already ran. C5."""
    if kind == "baseline":
        a = (rec.get("arms") or {}).get(arm) or {}
        n = a.get("n")
        return {"recall": a.get("recall@k"), "passed": a.get("passed"), "n": n,
                "unit": f"recall@{rec.get('k', regress.K)}",
                "source": (f"the record's own baseline: arms.{arm}, over the {n} of "
                           f"{len(rec.get('dev') or [])} dev questions that are ranked; the "
                           f"rest are counting questions, answered by arithmetic"),
                "grader": f"trueline init on this corpus, arm {arm} ({rec.get('retriever') or 'bm25'})"}
    if kind in ("run", "init"):
        a = (rec.get("arms") or {}).get(arm) or {}
        n = a.get("n")
        unit = f"recall@{rec.get('k', regress.K)}"
        return {"recall": a.get("recall_at_k"), "passed": a.get("passed"), "n": n, "unit": unit,
                "source": f"the record's own run: arms.{arm}",
                "grader": f"trueline {kind} on this corpus, arm {arm}"}
    # gate: the quality after the change, and the denominator the gate scored
    d = (rec.get("deltas") or {}).get(arm) or {}
    n = (rec.get("scored") or {}).get(arm) or rec.get("dev_questions")
    dev = rec.get("dev_questions")
    return {"recall": d.get("after"), "passed": (rec.get("passed") or {}).get(arm), "n": n,
            "sampled": bool(rec.get("sampled")),
            "unit": f"recall@{rec.get('k', regress.K)}",
            "source": (f"the record's own gate: deltas.{arm}.after, over the {n} of {dev} dev "
                       f"questions that are ranked; the rest are counting questions, answered "
                       f"by arithmetic"),
            "grader": f"trueline gate on this corpus, arm {arm}"}


def _scoring_ms(rec: dict, kind: str) -> float | None:
    if kind == "gate":
        return (rec.get("latency") or {}).get("scoring_ms")
    if kind != "baseline":
        return None
    per = rec.get("per_question") or {}
    times = [v["ms"] for v in per.values() if isinstance(v, dict) and "ms" in v]
    return round(sum(times), 3) if times else None


def _latency(rec: dict, kind: str) -> dict:
    """Seconds, counted, and the machine is named in the run block. C2: absent is not zero."""
    median = None
    if kind == "baseline":
        median = (rec.get("latency") or {}).get("median_ms")
    elif kind == "gate":
        median = (rec.get("latency") or {}).get("now_ms")
    scoring = _scoring_ms(rec, kind)
    wall = rec.get("wall_ms")
    known = any(v is not None for v in (median, scoring, wall))
    out = {"median_ms": median, "scoring_ms": scoring, "wall_ms": wall,
           "provenance": COUNTED if known else NOT_MEASURED}
    if not known:
        out["why"] = ("the record carries no timing at all: it was written before the cost "
                      "dimension, and a number invented here would be a number about nothing")
    return out


def _tokens(rec: dict, arm: str) -> dict:
    """Tokens are zero when the run made no metered call, and that zero is counted. C2."""
    metered = rec.get("metered_calls")
    if metered == 0:
        return {"value": 0, "unit": "tokens", "provenance": COUNTED,
                "basis": "the record names 0 metered model calls"}
    if metered:
        tokens = rec.get("tokens")
        if isinstance(tokens, int) and tokens >= 0:
            return {"value": tokens, "unit": "tokens", "provenance": COUNTED,
                    "basis": f"the record names {metered} metered model calls and {tokens} tokens"}
        return {"value": None, "provenance": NOT_MEASURED,
                "why": (f"the record names {metered} metered model calls but no token count, so "
                        f"the tokens are unknown and a zero here would be a lie")}
    # Records written before `metered_calls` existed. Every arm in a gate record runs on this
    # machine: BM25 scoring, local embeddings, or the extractive answerer, and none of them
    # contacts a metered endpoint (docs/architecture.md). `trueline answers --judge` is the
    # only path that can, and it is not part of a gate, run or init record.
    return {"value": 0, "unit": "tokens", "provenance": COUNTED,
            "basis": ("the record predates the metered-call count, and no arm in a gate, run or "
                      "init record contacts a metered endpoint (docs/architecture.md)")}


def _dollars(prices: dict, runner: str, latency: dict, billed_minutes: int | None,
             priced_on: date, stale_after: int, run_date: date | None = None) -> dict:
    """A counted quantity times a dated price row. C3 and C4."""
    row = row_for(prices, runner)
    if row is None:
        return {"value": None, "provenance": NOT_MEASURED, "price_row": runner,
                "why": (f"no price row for {runner!r} in the table. A price the table does not "
                        f"hold is not guessed: add a row with its source and the day it was "
                        f"read, or pass --prices with a table of your own")}
    wall = latency.get("wall_ms")
    if billed_minutes is None:
        if wall is None:
            return {"value": None, "provenance": NOT_MEASURED, "price_row": runner,
                    "why": ("the record carries no wall time, so the billed minutes are "
                            "unknown; pass --billed-minutes N, or re-run the command with this "
                            "version, which records wall_ms")}
        if row.get("rounding") == "up":
            billed_minutes = max(1, math.ceil(wall / 60000))
        else:
            billed_minutes = round(wall / 60000, 6)
    value = round(billed_minutes * float(row["usd"]), 8)
    checked = date.fromisoformat(str(row["checked_on"]))
    age = (priced_on - checked).days
    # The mirror of staleness, and the one a reader will not notice: a row read after the run
    # could not have priced it. The number is still printed, and it is an estimate for that
    # run whatever the row's age, because nobody could have known that price at the time.
    postdates = run_date is not None and checked > run_date
    stale = (not postdates) and age > stale_after
    if float(row["usd"]) == 0:
        basis = (f"row {row['sku']}: no metered service is called for this run, price read "
                 f"{row['checked_on']} ({row.get('applies_to', '')})")
    else:
        basis = (f"{billed_minutes} billed minute(s) at ${float(row['usd']):.3f}/minute, "
                 f"row {row['sku']}, price read {row['checked_on']}")
    out = {"value": value, "unit": "USD",
           "provenance": ESTIMATED if (stale or postdates) else COUNTED,
           "price_row": row["sku"], "price_checked_on": str(row["checked_on"]),
           "price_source": row["source"], "price_falsifier": row.get("falsifier"),
           "billed_minutes": billed_minutes,
           "usd_per_minute": float(row["usd"]), "stale": stale, "basis": basis}
    if postdates:
        out["why"] = (f"the price row was read on {checked}, after the run on {run_date}: nobody "
                      f"could have known that price when the run happened, so the dollars are an "
                      f"estimate for this run")
    elif stale:
        out["why"] = (f"the price row was read {age} days before this record was priced "
                      f"(limit {stale_after}): the dollars are an estimate until the row is "
                      f"checked again")
    return out


def _review(minutes: float | None, estimate: float | None, because: str | None) -> dict:
    """The one cost a run cannot know. C2."""
    if minutes is not None:
        # Not counted, and not traced to the command either. Review minutes are a fact about what
        # a person typed, not a fact about how long anything took, and nobody can check a
        # person's clock. A record that marked them counted would have a reader believe the
        # number was measured; estimated with this reason says exactly what happened.
        return {"value": float(minutes), "unit": "minutes", "provenance": ESTIMATED,
                "basis": ("reported by the operator at invocation, not measured: --review-minutes "
                          "records that the operator said this many minutes, and no artifact "
                          "witnessed the clock")}
    if estimate is not None:
        if not because:
            raise SystemExit("--estimate-review-minutes needs --estimate-because: an estimate "
                             "with no reason beside it is a guess wearing a number, and the "
                             "reason is what makes it arguable.")
        return {"value": float(estimate), "unit": "minutes", "provenance": ESTIMATED,
                "basis": because}
    return {"value": None, "provenance": NOT_MEASURED,
            "why": ("no run record can know the minutes a person spent reading the verdict. "
                    "Pass --review-minutes N to record them, or --estimate-review-minutes N "
                    "--estimate-because \"...\" to mark an estimate as one")}


def _provenance(*parts: str) -> str:
    if any(p == ESTIMATED for p in parts):
        return ESTIMATED
    return COUNTED


def _per_unit(quality: dict, dollars: dict, latency: dict, review: dict) -> tuple[list, list]:
    """The ratios, and the ones that could not be formed. C1, C2, C6."""
    out, missing = [], []
    n = quality.get("n")
    passed = quality.get("passed")
    if passed is None and quality.get("recall") is not None and n:
        passed = round(quality["recall"] * n)          # recall@k is passed/n by construction
    if not n or passed is None:
        missing.append({"ratio": "every per-unit ratio", "why":
                        "the record scored no dev questions, so there is no quality to divide "
                        "by and a rate over nothing is not a rate"})
        return out, missing

    def add(name, value, unit, provenance, informative=True, why=""):
        entry = {"name": name, "value": None if value is None else round(value, 4), "unit": unit,
                 "provenance": provenance, "informative": informative}
        if why:
            entry["why"] = why
        out.append(entry)

    if dollars.get("value"):
        d = dollars["value"]
        add("questions passing per dollar", passed / d, "questions/USD",
            _provenance(quality.get("provenance", COUNTED), dollars["provenance"]),
            informative=d >= CENT,
            why="" if d >= CENT else
            (f"the metered cost of this run is ${d:.6f}, under a cent: a per-dollar ratio here "
             f"is arithmetic on a denominator smaller than the smallest bill, not a result"))
        if passed:
            add("dollars per question", d / passed, "USD/question",
                _provenance(quality.get("provenance", COUNTED), dollars["provenance"]))
        else:
            missing.append({"ratio": "dollars per question", "why":
                            "no dev question passes on this arm, so a per-question cost has "
                            "nothing to divide by"})
    elif dollars.get("provenance") == NOT_MEASURED:
        missing.append({"ratio": "questions passing per dollar", "why": dollars.get("why", "")})

    if latency.get("scoring_ms"):
        secs = latency["scoring_ms"] / 1000
        add("questions passing per second of scoring", passed / secs, "questions/s", COUNTED)
        if passed:
            add("seconds of scoring per question", secs / passed, "s/question", COUNTED)
        else:
            missing.append({"ratio": "seconds of scoring per question", "why":
                            "no dev question passes on this arm, so a per-question cost has "
                            "nothing to divide by"})
    elif latency.get("provenance") == NOT_MEASURED:
        missing.append({"ratio": "questions passing per second of scoring",
                        "why": latency.get("why", "")})

    if review.get("value"):
        out.insert(0, {"name": "questions passing per review minute",
                       "value": round(passed / review["value"], 4), "unit": "questions/minute",
                       "provenance": _provenance(COUNTED, review["provenance"]),
                       "informative": True})
    else:
        missing.append({"ratio": "questions passing per review minute", "why": review.get("why", "")})
    return out, missing


def _run_block(path: Path, rec: dict, kind: str, arm: str, priced_on: date) -> dict:
    """What this is a run of. A cost with no run attached is a cost of nothing in particular."""
    if kind == "baseline":
        corpus = {"digest": rec.get("digest"), "documents": rec.get("docs")}
        questions = {"dev": len(rec.get("dev") or []), "sealed": len(rec.get("sealed") or []),
                     "k": rec.get("k")}
        recorded_at = rec.get("created")
        command = rec.get("command") or f"trueline init --folder {rec.get('folder')} --json"
    elif kind == "gate":
        corpus = {"digest": (rec.get("snap") or {}).get("digest"), "documents": None}
        questions = {"dev": rec.get("dev_questions"), "sealed": None, "k": rec.get("k")}
        recorded_at = None
        command = rec.get("command") or "trueline gate --json"
    elif kind == "init":
        corpus = {"digest": rec.get("digest"), "documents": rec.get("documents")}
        questions = {"dev": rec.get("dev"), "sealed": rec.get("sealed"), "k": rec.get("k")}
        recorded_at = None
        command = rec.get("command") or "trueline init --json"
    else:
        corpus = {"digest": (rec.get("baseline") or {}).get("digest"),
                  "documents": rec.get("documents")}
        questions = {"dev": rec.get("dev"), "sealed": rec.get("sealed"), "k": rec.get("k")}
        recorded_at = None
        command = rec.get("command") or "trueline run --json"
    return {"record": str(path), "kind": kind, "command": command,
            "command_recorded": bool(rec.get("command")), "exit": rec.get("exit"),
            "corpus": corpus, "questions": questions, "arm": arm,
            "retriever": rec.get("retriever"), "recorded_at": recorded_at,
            "priced_on": str(priced_on),
            "priced_on_source": ("the record's own date" if record_date(rec) == priced_on
                                 else "supplied on the command line"),
            "machine": {"python": platform.python_version(), "platform": platform.platform(),
                        "cpus": os.cpu_count()}}


def record_date(rec: dict) -> date | None:
    """The day the record was written, which is the day its prices have to be judged against.

    A record is a claim about a run and a run has a date, so pricing it defaults to that date
    rather than to today. Pricing a January run in July answers a different question, and
    that question is available on purpose with --priced-on.
    """
    for field in ("created", "recorded_at"):
        raw = rec.get(field)
        if isinstance(raw, str) and len(raw) >= 10:
            try:
                return date.fromisoformat(raw[:10])
            except ValueError:
                continue
    return None


def costed(path: str | Path, *, prices: dict, arm: str = "C", runner: str = "local",
           billed_minutes: int | None = None, review_minutes: float | None = None,
           estimate_review_minutes: float | None = None, estimate_because: str | None = None,
           priced_on: date | None = None, stale_after: int = STALE_AFTER) -> dict:
    """The whole record: the run, four quantities, the quality, and the ratios that hold."""
    p = Path(path)
    rec = read_record(p)
    kind = kind_of(rec)
    priced_on = priced_on or record_date(rec) or date.today()
    quality = _quality(rec, kind, arm)
    quality["provenance"] = COUNTED if (quality.get("n") and quality.get("recall") is not None) \
        else NOT_MEASURED
    if quality["provenance"] == NOT_MEASURED:
        quality["why"] = ("the record scored no dev questions for this arm, so there is no "
                          "quality here: a rate over nothing is unproven, not zero")
    latency = _latency(rec, kind)
    tokens = _tokens(rec, arm)
    dollars = _dollars(prices, runner, latency, billed_minutes, priced_on, stale_after,
                       run_date=record_date(rec))
    review = _review(review_minutes, estimate_review_minutes, estimate_because)
    per_unit, missing = _per_unit(quality, dollars, latency, review)
    said = {m.get("why") for m in missing}
    for name, q in (("tokens", tokens), ("dollars", dollars), ("latency", latency),
                    ("review_minutes", review)):
        if q.get("provenance") == NOT_MEASURED and q.get("why") and q["why"] not in said:
            missing.append({"quantity": name, "why": q["why"]})
            said.add(q["why"])

    estimated_inputs = [k for k, q in (("tokens", tokens), ("dollars", dollars),
                                       ("latency", latency), ("review_minutes", review),
                                       ("quality", quality))
                        if q.get("provenance") == ESTIMATED]
    return {
        "format": FORMAT,
        "produced_by": "trueline cost, exit 0",
        "run": _run_block(p, rec, kind, arm, priced_on),
        "quantities": {"tokens": tokens, "dollars": dollars, "latency": latency,
                       "review_minutes": review},
        "quality": quality,
        "per_unit": per_unit,
        "estimated": bool(estimated_inputs),
        "estimated_inputs": estimated_inputs,
        "not_measured": missing,
        "cannot_see": CANNOT_SEE,
        "falsifier": ("re-run the command in run.command on this corpus with this baseline, "
                      "price the same seconds with the same row, and read the same grader: if "
                      "the recall, the seconds or the price differ, this record is wrong"),
    }


# ------------------------------------------------------------------ the comparison

def compare(a_path: str | Path, b_path: str | Path, **kw) -> dict:
    """Two records over the same questions: the cost delta, the quality delta, the flips.

    This is the rung's actual question, can a cheaper arm do the same job, and it is only
    answerable when both records measured the same questions (C7).
    """
    a, b = costed(a_path, **kw), costed(b_path, **kw)
    ra, rb = read_record(a_path), read_record(b_path)
    sa, sb = question_set(ra), question_set(rb)
    if sa and sb and sa != sb:
        raise SystemExit(
            f"these two records did not measure the same questions: {a_path} splits its "
            f"questions {sa[1]}, {b_path} splits them {sb[1]}. Different questions are "
            f"different measurements, so one quality divided by the other's cost would be "
            f"arithmetic dressed as evaluation. Compare two records of the same corpus, or "
            f"two arms of one record, which share the split by construction.")

    qa, qb = a["quality"], b["quality"]
    flip = {"won": [], "lost": [], "p": None, "alpha": regress.ALPHA, "distinguishable": None}
    pa, pb = ra.get("per_question") or {}, rb.get("per_question") or {}
    if pa and pb:
        for qid in sorted(set(pa) & set(pb)):
            va, vb = pa[qid].get("pass"), pb[qid].get("pass")
            if va is None or vb is None:
                continue
            if vb and not va:
                flip["won"].append(qid)
            elif va and not vb:
                flip["lost"].append(qid)
        if flip["won"] or flip["lost"]:
            flip["p"] = round(regress.paired_p(len(flip["lost"]), len(flip["won"])), 4)
            flip["distinguishable"] = flip["p"] < flip["alpha"]

    def delta(key, sub=None):
        va = qa.get(key) if sub is None else (qa.get(key) or {}).get(sub)
        vb = qb.get(key) if sub is None else (qb.get(key) or {}).get(sub)
        if not isinstance(va, (int, float)) or not isinstance(vb, (int, float)):
            return None
        return round(vb - va, 6)

    return {
        "format": FORMAT,
        "kind": "comparison",
        "a": {"record": str(a_path), "run": a["run"], "quality": qa, "quantities": a["quantities"],
              "per_unit": a["per_unit"]},
        "b": {"record": str(b_path), "run": b["run"], "quality": qb, "quantities": b["quantities"],
              "per_unit": b["per_unit"]},
        "delta": {"recall": delta("recall"), "passed": delta("passed"),
                  "dollars": _delta(a, b, "dollars", "value"),
                  "scoring_ms": _delta(a, b, "latency", "scoring_ms"),
                  "median_ms": _delta(a, b, "latency", "median_ms"),
                  "wall_ms": _delta(a, b, "latency", "wall_ms"),
                  "review_minutes": _delta(a, b, "review_minutes", "value")},
        "flips": flip,
        "cannot_see": CANNOT_SEE + [
            "two records from different machines: their seconds are not comparable, and this "
            "comparison does not check whether they came from the same one",
        ],
        "falsifier": ("re-run both commands on their own corpora and read both graders: if "
                      "either recall, either cost, or the list of questions that flipped differs, "
                      "this comparison is wrong"),
    }


def _delta(a: dict, b: dict, group: str, field: str) -> float | None:
    va = (a["quantities"].get(group) or {}).get(field)
    vb = (b["quantities"].get(group) or {}).get(field)
    if not isinstance(va, (int, float)) or not isinstance(vb, (int, float)):
        return None
    return round(vb - va, 6)


# ------------------------------------------------------------------ basis's schema

BASIS_FORMAT = "basis/cost/1"


def _dig(node, path: str):
    for step in path.split("."):
        if not isinstance(node, dict) or step not in node:
            return None
        node = node[step]
    return node


def basis_record(rec: dict, source: dict | None = None) -> dict:
    """The same run in basis's cost schema, which is the family's format standard.

    basis is where the shape is specified, so the emitter conforms rather than asking every
    reader to translate. The four things that make the translation honest:

    - `not_measured` stays a provenance with a `why`, never a null and never a zero;
    - every counted quantity says what it is `about` and names the field that carries it, so a
      reader can dig for the number instead of trusting the label;
    - the price rows travel with the record, each dated, and the record says the day it priced
      the run, so a row read after the run is an estimate with the reason attached;
    - the ratios name their inputs, so a guard can see which side made them estimated.

    The run's own record travels under `trueline` and the fields this record was built from
    under `source_record`, because `in_record` has to point at something a stranger can read.
    """
    q = rec["quantities"]
    run = rec["run"]
    source = source or {}
    rows = []
    dollars = q["dollars"]
    if dollars.get("price_row") and dollars.get("usd_per_minute") is not None:
        rows.append({"sku": dollars["price_row"], "unit": "minute",
                     "usd": float(dollars["usd_per_minute"]), "per": 1,
                     "source": dollars.get("price_source"),
                     "checked_on": dollars.get("price_checked_on"),
                     "falsifier": dollars.get("price_falsifier")})

    def counted(value, unit: str, path: str, sku=None) -> dict:
        return {"value": value, "unit": unit, "sku": sku, "provenance": COUNTED,
                "about": "run", "in_record": path}

    quantities: dict = {}
    if source.get("wall_ms") is not None:
        quantities["wall_ms"] = counted(source["wall_ms"], "millisecond", "source_record.wall_ms")
    if source.get("metered_calls") is not None:
        quantities["metered_calls"] = counted(source["metered_calls"], "calls",
                                              "source_record.metered_calls")
    tokens = q["tokens"]
    if tokens.get("provenance") == COUNTED:
        quantities["tokens"] = counted(tokens.get("value"), "tokens",
                                       "trueline.quantities.tokens.value")
    else:
        quantities["tokens"] = {"value": None, "unit": "tokens", "sku": None,
                                "provenance": NOT_MEASURED,
                                "why": tokens.get("why") or tokens.get("basis")}
    if dollars.get("billed_minutes") is not None and dollars.get("provenance") != NOT_MEASURED:
        quantities["billed_minutes"] = counted(dollars["billed_minutes"], "minute",
                                               "trueline.quantities.dollars.billed_minutes",
                                               sku=dollars["price_row"])
    review = q["review_minutes"]
    quantities["review_minutes"] = {
        "value": review.get("value"), "unit": "minutes", "sku": None,
        "provenance": review.get("provenance") or NOT_MEASURED,
    }
    if review.get("provenance") in (ESTIMATED, NOT_MEASURED):
        quantities["review_minutes"]["why"] = review.get("basis") or review.get("why")

    dollars_out = {"value": dollars.get("value"), "provenance": dollars.get("provenance")}
    if dollars.get("provenance") in (ESTIMATED, NOT_MEASURED):
        dollars_out["why"] = dollars.get("why")
    quantities["dollars"] = dollars_out

    quality = rec["quality"]
    passed = quality.get("passed")
    if passed is None and quality.get("recall") is not None and quality.get("n"):
        passed = round(quality["recall"] * quality["n"])
    # A count with its denominator, not a rate: a rate hides n, and a reader cannot tell 25 of
    # 27 from 250 of 270. The denominator travels on the same object so nobody has to divide to
    # find out what the number is out of.
    quality_out = {"value": passed, "of": quality.get("n"), "unit": "questions passing",
                   "provenance": quality.get("provenance") or NOT_MEASURED}
    if quality.get("recall") is not None:
        quality_out["rate"] = quality["recall"]
        quality_out["rate_unit"] = quality.get("unit")
    if quality.get("sampled"):
        quality_out["sampled"] = True

    ratios: dict = {}
    if dollars_out["value"]:
        state = (COUNTED if quality_out["provenance"] == COUNTED
                 and dollars_out["provenance"] == COUNTED else ESTIMATED)
        ratios["per_dollar"] = {"value": round((passed or 0) / dollars_out["value"], 4),
                                "unit": "questions/USD", "provenance": state,
                                "inputs": ["quality", "dollars"],
                                # The trap this rung exists to expose, in the same breath as
                                # the number: a count over a cost only compares runs that scored
                                # the same number of questions.
                                "comparable_only_with": (
                                    f"runs that scored the same {quality.get('n')} questions: this "
                                    f"divides a count by a cost, so a larger question set gives a "
                                    f"larger figure for the same quality")}
    else:
        ratios["per_dollar"] = {"value": None, "provenance": NOT_MEASURED,
                                "inputs": ["quality", "dollars"],
                                "why": dollars_out.get("why") or "no priced quantity in this record"}
    review_q = quantities["review_minutes"]
    if review_q["value"]:
        ratios["per_review_minute"] = {
            "value": round((passed or 0) / review_q["value"], 4), "unit": "questions/minute",
            "provenance": (COUNTED if review_q["provenance"] == COUNTED else ESTIMATED),
            "inputs": ["quality", "review_minutes"]}
    else:
        ratios["per_review_minute"] = {"value": None, "provenance": NOT_MEASURED,
                                       "inputs": ["quality", "review_minutes"],
                                       "why": review_q.get("why") or "review minutes were not measured"}

    # Which of the ratios are counted, in one line near the top: a reader deciding whether to
    # trust the page should not have to walk every ratio to find out that the leading one is an
    # estimate and the counted ones are the axes that turned out not to discriminate.
    counted = sorted(k for k, v in ratios.items() if v.get("provenance") == COUNTED)
    estimated = sorted(k for k, v in ratios.items() if v.get("provenance") == ESTIMATED)
    missing = sorted(k for k, v in ratios.items() if v.get("provenance") == NOT_MEASURED)

    return {
        "format": BASIS_FORMAT,
        "run": run.get("command") or run.get("record"),
        "run_at": (run.get("recorded_at") or run.get("priced_on") or "")[:19],
        "priced_on": run.get("priced_on"),
        "ratios_counted": counted,
        "ratios_estimated": estimated,
        "ratios_not_measured": missing,
        "price_table": {"rows": rows},
        "quantities": quantities,
        "quality": quality_out,
        "ratios": ratios,
        "cannot_see": rec["cannot_see"],
        "falsifier": rec["falsifier"],
        "source_record": source,
        "trueline": rec,
    }


# ------------------------------------------------------------------ printing

def _money(v: float | None) -> str:
    if v is None:
        return "   -    "
    if v and v < 0.0001:
        return f"${v:.6f}"
    return f"${v:.4f}"


def _state(q: dict) -> str:
    prov = q.get("provenance") or NOT_MEASURED
    return {"counted": "counted", "estimated": "ESTIMATED", "not_measured": "not measured"}[prov]


def render(rec: dict) -> str:
    run, q = rec["run"], rec["quantities"]
    lines = [f"trueline cost  {run['record']}  ({run['kind']} record)",
             f"  run      {run['command']}"
             + ("" if run.get("command_recorded") else "  (inferred: the record names no command)")
             + (f", exit {run['exit']}" if run.get("exit") is not None else "")]
    corpus = run["corpus"]
    bits = []
    if corpus.get("documents") is not None:
        bits.append(f"{corpus['documents']} documents")
    if corpus.get("digest"):
        bits.append(f"corpus digest {corpus['digest']}")
    if run["questions"].get("dev") is not None:
        bits.append(f"{run['questions']['dev']} dev questions")
    if run["questions"].get("k") is not None:
        bits.append(f"k={run['questions']['k']}")
    bits.append(f"arm {run['arm']}")
    if run.get("retriever"):
        bits.append(str(run["retriever"]))
    if run.get("recorded_at"):
        bits.append(f"recorded {run['recorded_at'][:16]}")
    lines.append("           " + ", ".join(bits))
    m = run["machine"]
    lines.append(f"           {m['platform']}, python {m['python']}, {m['cpus']} cpus")
    lines.append("")
    lines.append("  cost")
    t = q["tokens"]
    lines.append(f"    tokens          {t.get('value') if t.get('value') is not None else '-':>10}"
                 f"  {_state(t):<12} {t.get('basis') or t.get('why') or ''}")
    d = q["dollars"]
    dval = _money(d.get("value"))
    lines.append(f"    dollars         {dval:>10}  {_state(d):<12} "
                 f"{d.get('basis') or d.get('why') or ''}")
    if d.get("why") and d.get("basis"):
        lines.append(f"    {'':<15} {'':>10}  {'':<12} {d['why']}")
    lat = q["latency"]
    if lat.get("scoring_ms") is not None:
        lines.append(f"    scoring         {lat['scoring_ms']:>8.1f} ms  {_state(lat):<12} "
                     f"median {lat['median_ms']} ms per question")
    if lat.get("wall_ms") is not None:
        lines.append(f"    wall            {lat['wall_ms']:>8.1f} ms  {_state(lat):<12} "
                     f"the whole command")
    if lat.get("scoring_ms") is None and lat.get("wall_ms") is None:
        lines.append(f"    latency         {'-':>10}  {_state(lat):<12} {lat.get('why') or ''}")
    r = q["review_minutes"]
    rval = f"{r['value']:.1f} min" if r.get("value") is not None else "-"
    lines.append(f"    review          {rval:>10}  {_state(r):<12} "
                 f"{r.get('basis') or r.get('why') or ''}")
    lines.append("")
    if r.get("value") is not None:
        lines.append(f"  attention  {r['value']:.1f} min of a person's time, {_state(r)}. At this "
                     f"size that is the cost that decides between two configurations: the dollars "
                     f"cannot.")
    else:
        lines.append("  attention  not measured, and it is the cost that scales: at this size the "
                     "billed minute cannot separate two runs, and the minutes a person spends "
                     "when it fails can. --review-minutes N records them.")
    lines.append("")
    qual = rec["quality"]
    qv = f"{qual['recall']:.2f}" if qual.get("recall") is not None else "-"
    passed = qual.get("passed")
    detail = qual.get("source") or qual.get("why") or ""
    if passed is not None and qual.get("n"):
        detail = f"{passed} of {qual['n']} scored questions pass; {detail}"
    lines.append("  quality")
    lines.append(f"    {qual['unit']:<15} {qv:>10}  {_state(qual):<12} {detail}")
    if qual.get("sampled"):
        lines.append(f"    {'':<15} {'':>10}  {'':<12} sampled: the gate scored a subset of the "
                     f"dev questions, so the quality side is a sample and so is every ratio "
                     f"below it")
    lines.append("")
    lines.append("  per unit")
    for e in rec["per_unit"]:
        flag = "" if e["informative"] else "  (not informative)"
        lines.append(f"    {e['name']:<38} {e['value']:>10} {e['unit']:<16} "
                     f"{_state(e):<12}{flag}")
        if e.get("why"):
            lines.append(f"    {'':<38} {e['why']}")
    for miss in rec["not_measured"]:
        name = miss.get("ratio") or miss.get("quantity")
        lines.append(f"    {name:<38} {'-':>10} {'':<16} not measured")
        if miss.get("why"):
            lines.append(f"    {'':<38} {miss['why']}")
    if rec.get("estimated"):
        lines.append("")
        lines.append(f"  this record is an estimate: {', '.join(rec['estimated_inputs'])} "
                     f"{'is' if len(rec['estimated_inputs']) == 1 else 'are'} estimated, so every "
                     f"ratio above is too")
    lines.append("")
    lines.append("  cannot see")
    for c in rec["cannot_see"]:
        lines.append(f"    - {c}")
    lines.append("")
    lines.append(f"  falsifier  {rec['falsifier']}")
    return "\n".join(lines)


def render_comparison(cmp: dict) -> str:
    a, b, d, f = cmp["a"], cmp["b"], cmp["delta"], cmp["flips"]
    def head(side: dict) -> str:
        run = side["run"]
        bits = [f"arm {run['arm']}"]
        if run.get("retriever"):
            bits.append(str(run["retriever"]))
        if run["corpus"].get("digest"):
            bits.append(f"corpus {run['corpus']['digest']}")
        return f"  {run['record']}  {', '.join(bits)}  {run['command']}"

    lines = ["trueline cost  comparison", head(a), head(b), ""]
    rows = [("recall", a["quality"].get("recall"), b["quality"].get("recall"), d["recall"]),
            ("questions passing", a["quality"].get("passed"), b["quality"].get("passed"), d["passed"]),
            ("dollars", a["quantities"]["dollars"].get("value"),
             b["quantities"]["dollars"].get("value"), d["dollars"]),
            ("scoring ms", a["quantities"]["latency"].get("scoring_ms"),
             b["quantities"]["latency"].get("scoring_ms"), d["scoring_ms"]),
            ("median ms", a["quantities"]["latency"].get("median_ms"),
             b["quantities"]["latency"].get("median_ms"), d["median_ms"]),
            ("wall ms", a["quantities"]["latency"].get("wall_ms"),
             b["quantities"]["latency"].get("wall_ms"), d["wall_ms"]),
            ("review minutes", a["quantities"]["review_minutes"].get("value"),
             b["quantities"]["review_minutes"].get("value"), d["review_minutes"])]
    lines.append(f"  {'':<18}{'a':>12}{'b':>12}{'b - a':>12}")
    for name, va, vb, dv in rows:
        fa = "-" if va is None else (f"{va:.4f}" if isinstance(va, float) else str(va))
        fb = "-" if vb is None else (f"{vb:.4f}" if isinstance(vb, float) else str(vb))
        fd = "-" if dv is None else f"{dv:+.4f}"
        lines.append(f"  {name:<18}{fa:>12}{fb:>12}{fd:>12}")
    lines.append("")
    if f["p"] is None:
        lines.append("  flips  neither record carries per-question results, so no question can "
                     "be named and the paired test cannot run")
    else:
        verdict = ("distinguishable from noise" if f["distinguishable"]
                   else "not distinguishable from noise")
        ptxt = "p<0.0001" if f["p"] < 0.0001 else f"p={f['p']}"
        lines.append(f"  flips  {len(f['won'])} won, {len(f['lost'])} lost  {ptxt} "
                     f"(alpha {f['alpha']})  {verdict}")
        if f["won"]:
            lines.append(f"    b gains  {', '.join(f['won'][:10])}"
                         + (" ..." if len(f["won"]) > 10 else ""))
        if f["lost"]:
            lines.append(f"    b loses  {', '.join(f['lost'][:10])}"
                         + (" ..." if len(f["lost"]) > 10 else ""))
        if len(f["won"]) + len(f["lost"]) and not f["distinguishable"]:
            lines.append("    the flips are named because they are the whole result on a set this "
                         "small: read them rather than the average")
    lines.append("")
    lines.append("  cannot see")
    for c in cmp["cannot_see"]:
        lines.append(f"    - {c}")
    lines.append("")
    lines.append(f"  falsifier  {cmp['falsifier']}")
    return "\n".join(lines)
