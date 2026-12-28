"""The whole command surface: five verbs decide something. A sixth, `cost`, decides nothing.

    trueline init --folder PATH      build the questions, seal a split, store a baseline
    trueline run  --folder PATH      the arms, the verdict, the prescription
    trueline gate --folder PATH      compare with the baseline, exit 1 on regression
    trueline check --folder PATH     before any baseline: is a low score retrieval or notes
    trueline duplicates --folder PATH  which documents are the same document
    trueline explain ID              which mechanism made one question fail

and one that decides nothing, for the cost side of a run that already happened:

    trueline cost                    what a recorded run cost, and the quality it bought
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import time
from datetime import date, datetime
from pathlib import Path

from . import __version__, config, cost, dense, llm, regress, retrievers, similar, triage

# Exit codes are a contract the action and any wrapper depends on:
#   0  passed
#   1  retrieval regressed against the baseline
#   2  usage or configuration error (bad arguments, no baseline, unreadable folder)
PASS, REGRESSED, MISUSE = 0, 1, 2


def _pct(v: float | None) -> str:
    return "  -  " if v is None else f"{v:.2f}"


def _command(a) -> str:
    """The command as the reader typed it, so a record can name the run it priced."""
    return "trueline " + " ".join(getattr(a, "argv", []) or [])


def _fill_defaults(a) -> None:
    """The values that are neither on the command line nor in the config file."""
    if getattr(a, "exclude", None) is None:
        a.exclude = []
    for name, default in (("questions", 0), ("k", regress.K), ("tolerance", regress.TOLERANCE),
                          ("alpha", regress.ALPHA), ("latency_factor", 0.0)):
        if hasattr(a, name) and getattr(a, name) is None:
            setattr(a, name, default)
    if getattr(a, "strict", None) is None:
        a.strict = False


def _need_folder(a) -> None:
    """Every verb needs a corpus, and a missing one is a usage error worth explaining."""
    if getattr(a, "folder", None):
        return
    raise SystemExit(
        "no folder to index. Pass --folder PATH, or commit a .trueline/config.json with "
        "{\"folder\": \"notes\"} so that the workflow and every contributor use the same "
        "one. The action reads that file too, so the workflow needs no `with:` block.")


def cmd_init(a) -> int:
    _need_folder(a)
    retriever = retrievers.load(a.retriever) if getattr(a, "retriever", None) else None
    res = regress.init(a.folder, limit=a.questions, state=Path(a.state), force=a.force,
                       full=bool(a.full), command=_command(a),
                       metered_calls=llm.usage.metered_calls, model_calls=llm.usage.calls,
                       retriever=retriever, retriever_name=a.retriever or "bm25", exclude=a.exclude)
    b, qs = res["baseline"], res["questions"]
    if a.json:
        print(json.dumps({
            "command": _command(a), "exit": 0, "wall_ms": b.get("wall_ms"),
            "recorded_at": b.get("created"),
            "metered_calls": llm.usage.metered_calls, "model_calls": llm.usage.calls,
            "documents": b["docs"], "questions": b["questions"], "k": b["k"],
            "dev": len(b["dev"]), "sealed": len(b["sealed"]),
            "split_digest": b["split_digest"], "digest": b["digest"],
            "arms": {arm: {"n": s["n"], "passed": s["passed"], "recall_at_k": s["recall@k"]}
                     for arm, s in res["scored"].items()},
            "unmatched_excludes": res["snap"]["summary"].get("unmatched_excludes", []),
        }, indent=2))
        return 0
    print(f"trueline init  {a.folder}")
    print(f"  {b['docs']} documents, {b['questions']} questions "
          f"({len(b['dev'])} dev, {len(b['sealed'])} sealed, split {b['split_digest']})")
    if not any(s["n"] for s in res["scored"].values()):
        print(f"  {regress.NO_RETRIEVAL}. {regress.MORE_NOTES}")
    for arm in res["scored"]:
        s = res["scored"][arm]
        if not s["n"]:
            continue
        print(f"  arm {arm}  recall@{b['k']} {_pct(s['recall@k'])}   {s['passed']}/{s['n']} pass")
    print(f"  baseline stored in {a.state}/baseline.json, digest {b['digest']}")
    scored_c = res["scored"].get("C", {})
    if scored_c.get("n") and (scored_c.get("recall@k") or 0) < 0.6:
        print(f"\n  this baseline scores {scored_c['recall@k']:.2f} on its own questions, so a gate "
              f"built on it can only catch a fall from a pass. `trueline check --folder "
              f"{a.folder}` says in about a minute whether that is your retrieval or your notes, "
              f"and which of the two to fix first.")
    print("\n  next: commit the baseline, then run `trueline gate` in CI")
    return 0


def cmd_run(a) -> int:
    _need_folder(a)
    r = regress.run(a.folder, state=Path(a.state), k=a.k, full=bool(a.full), exclude=a.exclude)
    snap, base = r["snap"], r["baseline"]
    if a.json:
        print(json.dumps({
            "command": _command(a), "exit": 0, "wall_ms": r.get("wall_ms"),
            "recorded_at": datetime.now().isoformat(timespec="seconds"), "sampled": False,
            "metered_calls": llm.usage.metered_calls, "model_calls": llm.usage.calls,
            "documents": len(snap["docs"]), "dev": len(r["dev"]), "k": a.k,
            "baseline": {"created": base["created"], "documents": base["docs"],
                         "digest": base["digest"], "sealed": len(base["sealed"])},
            "arms": {arm: ({"n": s["n"], "passed": s["passed"], "fails": s["n"] - s["passed"],
                            "recall_at_k": s["recall@k"],
                            "answer_in_top_k": s.get("answer_in_topk")} if s.get("n") else
                           {"n": 0, "not_run": True})
                     for arm, s in r["results"].items()},
            "counting": r["results"]["C"]["counting"],
            "verdict": r["verdict"], "prescription": r["prescription"],
            "unmatched_excludes": snap["summary"].get("unmatched_excludes", []),
        }, indent=2))
        return 0
    print(f"trueline run  {a.folder}")
    print(f"  {len(snap['docs'])} documents, {len(r['dev'])} dev questions "
          f"(baseline from {base['created'][:16]}, {base['docs']} documents)")
    print(f"\n  arm  {'interface':<14} recall@{a.k}  answer in top-{a.k}  fails")
    for arm, name in regress.FAST_ARMS + regress.SLOW_ARMS:
        s = r["results"].get(arm)
        if not s:
            print(f"  {arm:<4} {name:<14} not run: pass --full with a local embedding model installed")
            continue
        if not s["n"]:
            print(f"  {arm:<4} {name:<14} {regress.NO_RETRIEVAL}")
            continue
        fails = s["n"] - s["passed"]
        print(f"  {arm:<4} {name:<14} {_pct(s['recall@k']):>8}  {_pct(s.get('answer_in_topk')):>14}  "
              f"{fails}/{s['n']}")
    c = r["results"]["C"]["counting"]
    print(f"\n  counting tool  {c['passed']}/{c['n']} exact, without ranking anything")
    print(f"\n  verdict: {r['verdict']}")
    print("\n  prescription:")
    for line in r["prescription"]:
        print(f"    - {line}")
    print(f"\n  {len(base['sealed'])} sealed questions untouched; "
          f"`trueline gate` compares the next run against this baseline")
    return 0


def cmd_gate(a) -> int:
    _need_folder(a)
    # Bad configuration is not a regression, and NaN/Infinity are not JSON numbers.
    for flag, value in (("--tolerance", a.tolerance), ("--alpha", a.alpha),
                        ("--latency-factor", a.latency_factor)):
        if not math.isfinite(value):
            raise SystemExit(f"{flag} must be finite")
    if a.tolerance < 0:
        raise SystemExit("--tolerance must be non-negative")
    if a.latency_factor < 0:
        raise SystemExit("--latency-factor must be non-negative")
    full = True if a.full else (False if a.fast else None)
    retriever = retrievers.load(a.retriever) if getattr(a, "retriever", None) else None
    g = regress.gate(a.folder, state=Path(a.state), k=a.k, tolerance=a.tolerance, full=full,
                     baseline_ref=a.baseline_ref, sample=a.sample, alpha=a.alpha,
                     latency_factor=a.latency_factor, retriever=retriever,
                     retriever_name=a.retriever or "bm25", exclude=a.exclude,
                     bootstrap=bool(a.bootstrap), strict=bool(a.strict))
    snap, base = g["snap"], g["baseline"]
    if getattr(a, "report", None):
        from . import report
        written = report.write(g, a.report, folder=str(g["snap"]["folder"]))
        # stdout is JSON when --json is set, so the confirmation goes to stderr
        print(f"  report  {written}", file=sys.stderr if a.json else sys.stdout)

    if a.json:
        print(json.dumps({"command": _command(a),
                          "exit": 1 if g["failed"] else 0, "wall_ms": g.get("wall_ms"),
                          "metered_calls": llm.usage.metered_calls,
                          "model_calls": llm.usage.calls, "k": a.k,
                          "sampled": bool(g.get("sampled")),
                          "recorded_at": datetime.now().isoformat(timespec="seconds"),
                          "passed": {arm: s.get("passed") for arm, s in g["now"].items()
                                     if s.get("n")},
                          "scored": {arm: s.get("n") for arm, s in g["now"].items()
                                     if s.get("n")},
                          "corpus": {"digest": snap["digest"], "documents": len(snap["docs"])},
                          "unmatched_excludes": snap["summary"].get("unmatched_excludes", []),
                          "failed": g["failed"], "deltas": g["deltas"],
                          "regressed": [d["id"] for d in g["diagnoses"]],
                          "dev_questions": len(g["dev"]),
                          "causes": {k: len(v) for k, v in g["causes"].items()},
                          "paired": g["paired"], "alpha": g["alpha"], "latency": g["latency"],
                          "retriever": g.get("retriever"),
                          "bootstrapped_from": base.get("bootstrapped_from"),
                          "strict": g.get("strict"),
                          
                          "added": len(g["added"]), "removed": len(g["removed"])}, indent=2))
        return 1 if g["failed"] else 0

    print(f"trueline gate  {a.folder}")
    src = f" from {g['baseline_ref']}" if g.get("baseline_ref") else ""
    print(f"  baseline {base['created'][:16]}  {base['docs']} docs  digest {base['digest']}{src}")
    print(f"  now      {len(snap['docs'])} docs  digest {snap['digest']}  "
          f"(+{len(g['added'])}, -{len(g['removed'])})")
    print()
    names = dict(regress.FAST_ARMS + regress.SLOW_ARMS)
    for arm, _ in g["arms"]:
        d = g["deltas"].get(arm)
        if not d:
            continue
        flag = "FAIL" if d["after"] < d["before"] - a.tolerance else "ok"
        print(f"  arm {arm}  {names.get(arm, arm):<14} recall@{a.k} {d['before']:.2f} -> {d['after']:.2f}   "
              f"{d['delta']:+.2f}   {flag}")
    if g.get("latency", {}).get("ratio") is not None:
        lat = g["latency"]
        verdict = "FAIL" if lat["failed"] else "reported only"
        print(f"  latency  median {lat['baseline_ms']:.2f} ms -> {lat['now_ms']:.2f} ms  "
              f"{lat['ratio']:.2f}x  ({verdict})")
    if g["paired"]:
        print()
        for arm, r in g["paired"].items():
            if r["discordant"]:
                verdict = ("distinguishable from noise" if r["p"] < r["alpha"]
                           else "not distinguishable from noise")
                if r["p"] >= r["alpha"] and any(v.get("delta", 0.0) < -a.tolerance
                                                for v in g["deltas"].values()):
                    verdict += "; the aggregate guard is what failed this run"
                print(f"  paired  arm {arm}  {r['regressed']} broke, {r['recovered']} recovered "
                      f"of {r['discordant']} questions that changed state  "
                      f"p={r['p']:.3f} (alpha {r['alpha']})  {verdict}")
            else:
                print(f"  paired  arm {arm}  no question changed state")
    if g.get("headroom", 1.0) < 0.5:
        print(f"  warning: the baseline itself scores {g['headroom']:.2f} recall@{a.k}, so most questions "
              f"already fail and the gate can only catch a fall from a pass. Whether that is your "
              f"retrieval or your notes is what `trueline check --folder {a.folder}` answers, and "
              f"it needs no baseline to run.")
    if g.get("sampled"):
        print(f"  sampled {len(g['dev'])} of the dev questions for time, deterministically")
    for w in g.get("warnings") or []:
        print(f"  warning: {w}")
    if g["same_corpus"] and not g.get("baseline_ref"):
        print("  note: the baseline was built from this exact corpus, so nothing has moved. "
              "On a pull request pass --baseline-ref <base branch>.")
    if g["dense_note"]:
        print(f"  {g['dense_note']}")
    if g.get("auto"):
        if len(g["arms"]) > 1:
            print(f"  auto  gating {', '.join(a for a, _ in g['arms'])}: a local embedding backend is installed")
        elif not dense.available():
            print("  auto  lexical only: no embedding backend installed, so the dense arms are not gated. "
                  "the `dense` extra (`pip install .[dense]`) adds them, offline after the first download")
        elif not g.get("dense_note"):
            print("  auto  lexical only: this baseline has no dense arms to compare against. "
                  "`trueline init --full` stores them, then the dense and hybrid arms are gated too")
    if g.get("bootstrap_note"):
        print(f"  note  {g['bootstrap_note']}")
    if g.get("rename_note"):
        print(f"  note  {g['rename_note']}")
    if g.get("verdict_basis"):
        print(f"  note  {g['verdict_basis']}")
    if g.get("diagnosis_instrument"):
        print(f"  note  {g['diagnosis_instrument']}")
    if g.get("undated"):
        print(f"  note  {g['undated']} document(s) carry no date of their own, so no recency "
              f"question is built from them: a file's modification time says when this "
              f"checkout wrote it, not when the note was written, and using it would change "
              f"the digest on a fresh clone. Put a date in the note to have it answer one.")
    if g["embedder"]["changed"]:
        print(f"  embedding model {g['embedder']['was']} -> {g['embedder']['now']}")
    print()
    if not g["failed"]:
        if g.get("warnings"):
            print("  no regression the guards can tell from noise; the warning above says "
                  "what flipped")
        else:
            print("  no regression: every dev question that passed still passes")
        return 0

    if g.get("explained_drift"):
        print(f"  {len(g['explained_drift'])} counting answer(s) moved because the corpus grew, "
              f"which is arithmetic, not a regression: "
              + ", ".join(f"{d['was']} to {d['now']} ({d['added_mentions']} added notes mention it)"
                          for d in g["explained_drift"][:3]))
        print("  re-baseline deliberately if the new counts are the ones you want to hold")
        print()
    if g["regressed"]:
        print(f"  {len(g['regressed'])} of {len(g['dev'])} dev questions regressed, "
              f"{len(g['causes'])} causes:")
        for mech, items in g["causes"].items():
            first = items[0]
            print(f"    {len(items):>2}  {mech:<26} {first['detail']}")
        print("\n  first failure:")
        # the first failure a reader meets should be one that names a mechanism, not a count
        first = next((d for d in g["diagnoses"] if d["mechanism"] != "answer drift"),
                     g["diagnoses"][0])
        print(f"    {first['id']}  {first['question']}")
        print(f"    {first['detail']}")
        print(f"    fix: {first['fix']}")
        r = first.get("rule") or {}
        if r:
            print(f"    basis: {r['basis']} ({r['source']})")
    else:
        print("  no question changed state, but the run is not clean:")
        for f in g["failures"]:
            print(f"    - {f}")
    print("\n  exit 1: retrieval regressed against the stored baseline. "
          "`trueline explain <id>` for one question.")
    return 1


def cmd_answers(a) -> int:
    """Answer-level metrics. Never part of the gate: the fast path stays keyless."""
    _need_folder(a)
    state = Path(a.state)
    snap = regress.snapshot(a.folder, state, exclude=a.exclude)
    if not snap["docs"]:
        raise SystemExit(f"no readable notes under {snap['folder']}")
    corpus = regress.Corpus(snap["dir"])
    questions = regress.load_questions(state)
    baseline = regress.load_baseline(state)
    dev = [q for q in questions if q["id"] not in set(baseline.get("sealed", []))]
    dev = sorted(dev, key=lambda q: hashlib.sha256(q["id"].encode()).hexdigest())[:a.limit]

    from .answers import answer_one
    rows = [(q, answer_one(corpus, "C", q, k=a.k)) for q in dev]
    total = max(1, len(rows))
    refused = sum(1 for _, r in rows if r.get("refused"))
    def gold_of(q: dict) -> list[str]:
        return list(q.get("sources") or ([q["gold"]] if q.get("gold") else []))

    cited_gold = sum(1 for q, r in rows if set(gold_of(q)) & set(r.get("cited") or []))
    answer_in_text = sum(1 for q, r in rows
                         if str(q.get("answer", "")).lower() in str(r.get("text", "")).lower())

    judged = None
    if a.judge:
        if not llm.available():
            raise SystemExit("--judge needs a model: set TRUELINE_LLM_URL to an OpenAI-compatible "
                             "endpoint. Nothing else in this tool needs one.")
        judged = []
        for _, r in rows:
            judged.append(llm.chat([
                {"role": "system", "content": "Grade whether the answer is supported by the context. "
                                              "Reply with one word: yes, partial or no."},
                {"role": "user", "content": f"Question: {r['question']}\nContext: {r.get('context', '')}"
                                            f"\nAnswer: {r.get('answer', '')}"},
            ]).strip().lower())

    if a.json:
        # The counts alone force anything built on this verb to import an internal function and
        # rebuild the loop to get one verdict per question. The rows are the run; the counts are
        # a summary of them, and both belong in the object.
        per_item = [{"id": q["id"], "family": q.get("family"), "question": q["question"],
                     "answer": r.get("text", ""), "cited": list(r.get("cited") or []),
                     "refused": bool(r.get("refused")), "score": r.get("score"),
                     "gold": list(q.get("sources") or [])}
                    for q, r in rows]
        print(json.dumps({"metered_calls": llm.usage.metered_calls,
                          "model_calls": llm.usage.calls,
                          "unmatched_excludes": snap["summary"].get("unmatched_excludes", []),
                          "questions": len(rows), "refused": refused,
                          "cited_the_gold_note": cited_gold, "answer_in_the_text": answer_in_text,
                          "judged": judged, "rows": per_item}, indent=2))
    else:
        print(f"trueline answers  {snap['folder']}")
        print(f"  {len(rows)} dev questions, arm C, k={a.k}")
        print(f"  answered rather than refused:   {len(rows) - refused}/{len(rows)}")
        print(f"  cited the note the answer came from: {cited_gold}/{len(rows)}  ({cited_gold / total:.2f})")
        print(f"  answer text present verbatim:   {answer_in_text}/{len(rows)}  ({answer_in_text / total:.2f})")
        if judged:
            yes = sum(1 for v in judged if v.startswith("yes"))
            part = sum(1 for v in judged if v.startswith("partial"))
            print(f"  judged: {yes} yes, {part} partial, {len(judged) - yes - part} no")
        print("  note: this verb is not part of gate; the gate itself never needs a model.")
    return 0


def cmd_check(a) -> int:
    """Measure a folder before any baseline exists: the first ten minutes, not the gate."""
    _need_folder(a)
    r = triage.look(a.folder, state=Path(a.state), exclude=a.exclude, limit=a.questions)
    if a.json:
        print(json.dumps({k: v for k, v in r.items() if k != "examples"}, indent=2))
        return 0
    b = r["buckets"]
    find = r["findable"]
    print(f"trueline check  {r['folder']}")
    print(f"  {r['documents']} documents, {r['questions']} questions built from them "
          f"({r['questions_per_document']} per document, median {r['median_words']} words)")
    print()
    print("  your index, on your own notes")
    print(f"    findable    {find['found']}/{find['total']} notes come back in the top {r['k']} for their "
          f"own title and first words ({find['share']:.2f})")
    print(f"    recall@{r['k']}    {r['recall']:.2f}   {b.get('found', 0)} of {r['scored']} questions "
          f"answered from the note they were built from")
    print(f"                five random notes would score {r['chance']:.2f}")
    misses = r["scored"] - b.get("found", 0)
    if r["scored"] and not misses:
        print()
        print(f"  nothing misses: all {r['scored']} scored questions come back from the note they "
              f"were built from.")
    elif r["scored"]:
        print()
        print(f"  why the other {misses} miss")
        for cause, meaning in (("tie", "more notes contain every word than fit in the top "
                                       f"{r['k']}, so the top {r['k']} is a coin flip among them"),
                               ("vocabulary", "the note does not hold the question's words, so no "
                                              "word-matching ranking can find it"),
                               ("ranking", "the note has the words and no tie is in the way, and it "
                                           "still ranks below the cut: this one is the retriever")):
            n = b.get(cause, 0)
            print(f"    {n:>4}  {cause:<11} {meaning}")
            ex = r["examples"].get(cause)
            if ex:
                print(f"          e.g. {ex['question'][:64]}")
                print(f"               {ex['detail']}")
        print()
        print(f"  a ranking can decide {r['decidable']} of the {r['scored']} questions "
              f"({r['ceiling']:.2f}). The other {r['scored'] - r['decidable']} measure your notes, "
              f"not your retriever.")
        print(f"  distinct    {r['distinct']} of {r['documents']} documents say something the others "
              f"do not (grouped at {r['cluster_threshold']:.2f} word overlap)")
        if r["duplicates"]:
            print(f"  {r['duplicates']} of them are exact copies of another document.")
        if r["counting"] or r["absent"]:
            print(f"  ({r['counting']} counting question(s) are answered by arithmetic and "
                  f"{r['absent']} have no note in the corpus; neither is a ranking result.)")
    print()
    print(f"  {r['sample_note']}")
    print()
    print("  what to do")
    for line in r["advice"]:
        print(f"    - {line}")
    return 0


def cmd_duplicates(a) -> int:
    """Which documents are the same document, or near enough that retrieval cannot tell."""
    _need_folder(a)
    r = similar.report(a.folder, state=Path(a.state), exclude=a.exclude, threshold=a.threshold,
                       with_residue=a.residue)
    if a.json:
        print(json.dumps(r, indent=2))
        return 0
    print(f"trueline duplicates  {r['folder']}")
    print(f"  {r['documents']} documents: {r['distinct_texts']} distinct texts, "
          f"{r['distinct']} distinct documents at {r['threshold']:.2f} word overlap")
    if not r["exact"] and not r["near"]:
        print("\n  nothing is duplicated. This corpus says distinct things.")
        return 0
    if r["exact"]:
        print(f"\n  exact copies: {sum(len(g) for g in r['exact'])} files in {len(r['exact'])} groups")
        for group in r["exact"][:a.show]:
            print(f"    keep  {group[0]}")
            for other in group[1:4]:
                print(f"          {other}")
            if len(group) > 4:
                print(f"          and {len(group) - 4} more")
        if len(r["exact"]) > a.show:
            print(f"    and {len(r['exact']) - a.show} more groups (--json for all of them)")
    if r["near"]:
        print(f"\n  near-duplicates, largest first: {len(r['near'])} groups")
        for n, group in enumerate(r["near"][:a.show]):
            res = (r.get("residues") or [None] * len(r["near"]))[n] if a.residue else None
            if res:
                print(f"    {len(group):>3} files say the same thing, sharing "
                      f"{len(res['common'])} words")
                for path in group[:a.show_paths]:
                    adds = res["adds"].get(path) or []
                    shown = ", ".join(adds[:6]) + ("..." if len(adds) > 6 else "")
                    print(f"          {path:<44} adds {shown if adds else 'nothing'}")
                if len(group) > a.show_paths:
                    print(f"          and {len(group) - a.show_paths} more (--json for all)")
                if res["numbers_only"] == len(group):
                    print(f"          every one of the {len(group)} notes adds only a number: "
                          f"this group is one note and {len(group)} numbers, keep one")
                elif res["numbers_only"]:
                    print(f"          {res['numbers_only']} of the {len(group)} notes add only a "
                          f"number; the rest add words, and those are what to merge")
            else:
                print(f"    {len(group):>3} files say the same thing: keep one, or merge what differs")
                for path in group[:3]:
                    print(f"          {path}")
                if len(group) > 3:
                    print(f"          and {len(group) - 3} more")
        if len(r["near"]) > a.show:
            print(f"    and {len(r['near']) - a.show} more groups (--json for all of them)")
    print("\n  Nothing was changed: this lists, it does not delete.")
    return 0


def cmd_explain(a) -> int:
    _need_folder(a)
    state = Path(a.state)
    questions = {q["id"]: q for q in regress.load_questions(state)}
    if a.question_id not in questions:
        near = [qid for qid in questions if a.question_id.lower() in qid.lower()]
        raise SystemExit(f"unknown question {a.question_id!r}" + (f"; did you mean {near[0]}?" if near else ""))
    q = questions[a.question_id]
    base = regress.load_baseline(state)
    snap = regress.snapshot(a.folder, state, exclude=base.get("exclude", []))
    corpus = regress.Corpus(snap["dir"])
    d = regress.diagnose(q, base, corpus, snap)
    was = base["per_question"].get(q["id"], {})
    if a.json:
        gold = q.get("sources") or ([q["gold"]] if q.get("gold") else [])
        print(json.dumps({
            "question": q["question"], "answer": q["answer"],
            "gold": gold,
            "baseline": {"pass": bool(was.get("pass")), "rank": was.get("rank")},
            "now": d.get("now"),
            "cause": d["mechanism"], "detail": d["detail"], "fix": d["fix"],
        }, indent=2))
        return 0
    print(f"trueline explain  {q['id']}")
    print(f"  question  {q['question']}")
    print(f"  answer    {q['answer'][:160]}")
    if q.get("sources"):
        gid = q["sources"][0]
        doc = corpus.by_id.get(gid)
        where = f"{doc.title!r} ({doc.date})" if doc else "the note is gone"
        print(f"  gold      {gid}  {where}")
    print(f"  baseline  {'pass' if was.get('pass') else 'fail'}  rank {was.get('rank', '-')}")
    now = d.get("now")
    print(f"  now       {'rank ' + str(now) if now else 'not retrieved'}")
    print(f"\n  cause     {d['mechanism']}")
    print(f"  {d['detail']}")
    print(f"  fix       {d['fix']}")
    rule = d.get("rule") or {}
    if rule:
        print(f"  basis     {rule['basis']}: {rule['evidence']}")
        print(f"  source    {rule['source']}")
    if d.get("above"):
        print("\n  ranked above the gold note:")
        for title, dt, is_new in d["above"][:5]:
            print(f"    {'new ' if is_new else 'old '} {dt}  {title}")
    return 0




def cmd_cost(a) -> int:
    """What a recorded run cost, and the quality that bought. Prices a run, runs nothing."""
    prices = cost.load_prices(a.prices)
    record = a.record or str(Path(a.state) / "baseline.json")
    kw = dict(prices=prices, arm=a.arm, runner=a.runner, billed_minutes=a.billed_minutes,
              review_minutes=a.review_minutes,
              estimate_review_minutes=a.estimate_review_minutes,
              estimate_because=a.estimate_because,
              priced_on=date.fromisoformat(a.priced_on) if a.priced_on else None,
              stale_after=a.stale_after)
    if a.against:
        out = cost.compare(record, a.against, **kw)
        text = cost.render_comparison(out)
    else:
        priced = cost.costed(record, **kw)
        text = cost.render(priced)
        out = priced
        if a.format == "basis":
            src = cost.read_record(record)
            out = cost.basis_record(priced, source={
                "record": str(record), "kind": cost.kind_of(src),
                "created": src.get("created"), "recorded_at": src.get("recorded_at"),
                "wall_ms": src.get("wall_ms"), "metered_calls": src.get("metered_calls"),
                "model_calls": src.get("model_calls"), "sampled": src.get("sampled"),
                "digest": src.get("digest"), "dev_questions": src.get("dev_questions"),
            })
    if a.write:
        Path(a.write).write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
        print(f"  record  {a.write}", file=sys.stderr if a.json else sys.stdout)
    print(json.dumps(out, indent=2) if a.json else text)
    return 0


def _also_after_the_verb(p) -> None:
    """Accept --state and --config on either side of the verb.

    People type `trueline gate --state x` as often as `trueline --state x gate`, and being
    told an argument is unrecognized is a poor answer to a reasonable guess. SUPPRESS means
    a subparser only writes the value when it is actually given, so it cannot clobber the
    global one with a default.
    """
    p.add_argument("--state", default=argparse.SUPPRESS,
                   help="where the baseline lives (the global --state, accepted here too)")
    p.add_argument("--config", default=argparse.SUPPRESS, metavar="PATH",
                   help="read the settings from this file (the global --config, accepted here too)")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="trueline", description="a regression test for retrieval")
    ap.add_argument("--state", default=str(regress.STATE), help="where the baseline lives (default .trueline)")
    ap.add_argument("--config", default=None, metavar="PATH",
                    help="read the settings from this file instead of <state>/config.json")
    sub = ap.add_subparsers(dest="verb", required=True)

    p = sub.add_parser("init", help="build questions, seal a split, store a baseline")
    p.add_argument("--exclude", action="append", default=None, metavar="PATTERN",
                   help="skip relative paths matching a case-sensitive glob (repeatable)")
    p.add_argument("--folder", default=None)
    p.add_argument("--questions", type=int, default=None,
                   help="how many questions to build; 0 scales it with the corpus (40 up to a "
                        "hundred documents, then half the document count, capped at 1000)")
    p.add_argument("--force", action="store_true", help="replace an existing baseline")
    p.add_argument("--full", action="store_true", default=None,
                   help="also store a dense and hybrid baseline (needs the dense extra)")
    p.add_argument("--retriever", default=None,
                   help="module:factory returning an object with search(query, k); gate your "
                        "own retriever instead of the built-in BM25")
    p.add_argument("--json", action="store_true")
    _also_after_the_verb(p)
    p.set_defaults(fn=cmd_init)

    p = sub.add_parser("run", help="the arms, the verdict, the prescription")
    p.add_argument("--exclude", action="append", default=None, metavar="PATTERN",
                   help="skip relative paths matching a case-sensitive glob (repeatable)")
    p.add_argument("--folder", default=None)
    p.add_argument("--k", type=int, default=None)
    p.add_argument("--full", action="store_true", default=None,
                   help="also run the arms that need a local embedding model (slow, not offline)")
    p.add_argument("--json", action="store_true")
    _also_after_the_verb(p)
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("gate", help="compare with the baseline, exit 1 on regression")
    p.add_argument("--exclude", action="append", default=None, metavar="PATTERN",
                   help="skip relative paths matching a case-sensitive glob (repeatable)")
    p.add_argument("--folder", default=None)
    p.add_argument("--k", type=int, default=None)
    p.add_argument("--tolerance", type=float, default=None,
                   help="the aggregate guard: how much recall may drop before the gate fails")
    p.add_argument("--alpha", type=float, default=None,
                   help="the paired test: significance for a per-question change to count as real")
    p.add_argument("--latency-factor", type=float, default=None,
                   help="fail when median retrieval time grows by more than this factor, e.g. 3; "
                        "0 reports the ratio without failing, which is the default because a "
                        "shared CI runner is noisy")
    p.add_argument("--full", action="store_true", default=None,
                   help="gate the dense and hybrid arms; this is the default when a local "
                        "embedding backend is installed")
    p.add_argument("--fast", action="store_true",
                   help="lexical only, for a per-push check that must stay quick")
    p.add_argument("--retriever", default=None,
                   help="module:factory returning an object with search(query, k); gate your "
                        "own retriever instead of the built-in BM25")
    p.add_argument("--baseline-ref", default=None,
                   help="read the baseline and questions from this git ref, e.g. origin/main; "
                        "required on a pull request, or the branch is compared with itself")
    p.add_argument("--strict", action=argparse.BooleanOptionalAction, default=None,
                   help="fail on any question that regresses, however few, instead of waiting "
                        "for the paired test to reach significance; the verdict then says the "
                        "statistics could not tell it from noise")
    p.add_argument("--bootstrap", action=argparse.BooleanOptionalAction, default=True,
                   help="when --baseline-ref has no committed baseline, build one from that "
                        "ref's corpus for this run and say so, instead of refusing to gate; "
                        "--no-bootstrap refuses instead")
    p.add_argument("--sample", type=int, default=0,
                   help="score at most N dev questions, chosen by hash; for very large corpora")
    p.add_argument("--report", default=None,
                   help="write the verdict as a file: .html for a dark page a human can read, "
                        ".md for a pull request comment")
    p.add_argument("--json", action="store_true")
    _also_after_the_verb(p)
    p.set_defaults(fn=cmd_gate)

    p = sub.add_parser("answers", help="answer-level metrics, opt-in and separate from the gate")
    p.add_argument("--exclude", action="append", default=None, metavar="PATTERN",
                   help="skip relative paths matching a case-sensitive glob (repeatable)")
    p.add_argument("--folder", default=None, help="the folder to answer questions from")
    p.add_argument("--k", type=int, default=regress.K, help="how many documents to read per question")
    p.add_argument("--limit", type=int, default=40, help="how many dev questions to answer")
    p.add_argument("--judge", action="store_true",
                   help="also ask a model to grade the answers (needs TRUELINE_LLM_URL)")
    p.add_argument("--json", action="store_true")
    _also_after_the_verb(p)
    p.set_defaults(fn=cmd_answers)

    p = sub.add_parser("duplicates", help="which documents are the same document, or near "
                                          "enough that no ranking can tell them apart")
    p.add_argument("--exclude", action="append", default=None, metavar="PATTERN",
                   help="skip relative paths matching a case-sensitive glob (repeatable)")
    p.add_argument("--folder", default=None)
    p.add_argument("--threshold", type=float, default=similar.THRESHOLD,
                   help="word overlap at which two documents count as the same document")
    p.add_argument("--show", type=int, default=5, help="how many groups to print")
    p.add_argument("--show-paths", type=int, default=3,
                   help="how many notes to print per group when --residue is on")
    p.add_argument("--residue", action="store_true",
                   help="with each group, show what each note adds once the group's shared "
                        "words are taken out: the merge list, without reading the notes")
    p.add_argument("--json", action="store_true")
    _also_after_the_verb(p)
    p.set_defaults(fn=cmd_duplicates)

    p = sub.add_parser("check", help="measure a folder before you gate it: is a low score "
                                     "your retrieval or your notes?")
    p.add_argument("--exclude", action="append", default=None, metavar="PATTERN",
                   help="skip relative paths matching a case-sensitive glob (repeatable)")
    p.add_argument("--folder", default=None)
    p.add_argument("--questions", type=int, default=None,
                   help="how many questions to build; 0 scales it with the corpus")
    p.add_argument("--json", action="store_true")
    _also_after_the_verb(p)
    p.set_defaults(fn=cmd_check)

    p = sub.add_parser("explain", help="which mechanism made one question fail")
    p.add_argument("question_id")
    p.add_argument("--folder", default=None)
    p.add_argument("--json", action="store_true")
    _also_after_the_verb(p)
    p.set_defaults(fn=cmd_explain)

    p = sub.add_parser("cost", help="what a recorded run cost, and the quality it bought: "
                                    "prices a run that already happened, and runs nothing")
    p.add_argument("--record", default=None, metavar="PATH",
                   help="a saved `trueline init|run|gate --json` output, or a baseline.json "
                        "(default: <state>/baseline.json)")
    p.add_argument("--against", default=None, metavar="PATH",
                   help="a second record over the same questions, to compare cost and quality")
    p.add_argument("--prices", default=None, metavar="PATH",
                   help="a price table of your own (default: the dated table this package ships)")
    p.add_argument("--runner", default="local",
                   help="the price row for the machine: local, github-actions/linux-2-core, "
                        "github-actions/public-repository, ...")
    p.add_argument("--arm", default="C", help="which arm's quality to read (default C, bm25)")
    p.add_argument("--billed-minutes", type=int, default=None,
                   help="the minutes the bill shows, when the bill is what you are recording")
    p.add_argument("--review-minutes", type=float, default=None,
                   help="minutes a person spent reading this run's verdict: counted, because "
                        "someone recorded them")
    p.add_argument("--estimate-review-minutes", type=float, default=None,
                   help="an estimate of those minutes: marked estimated, and needs a reason")
    p.add_argument("--estimate-because", default=None,
                   help="why the review minutes are an estimate")
    p.add_argument("--priced-on", default=None, metavar="YYYY-MM-DD",
                   help="the day the prices apply (default: today)")
    p.add_argument("--stale-after", type=int, default=cost.STALE_AFTER,
                   help="days a price row stays current before dollars become an estimate")
    p.add_argument("--format", default="basis", choices=("basis", "trueline"),
                   help="the JSON schema: basis's cost record (default, the family's format "
                        "standard) or trueline's own trueline-cost/1, which the numbers on this "
                        "page were computed with and which stays readable")
    p.add_argument("--write", default=None, metavar="PATH", help="write the record as JSON")
    p.add_argument("--json", action="store_true")
    _also_after_the_verb(p)
    p.set_defaults(fn=cmd_cost)

    ap.add_argument("--version", action="version", version=f"trueline {__version__}")
    a = ap.parse_args(argv)
    a.argv = list(sys.argv[1:]) if argv is None else list(argv)
    llm.usage.reset()
    try:
        config.apply(a, config.load(Path(a.state), a.config))
        _fill_defaults(a)
        return a.fn(a)
    except SystemExit as exc:            # a configuration error, not a verdict
        if isinstance(exc.code, int):
            return exc.code
        if exc.code:
            print(exc.code, file=sys.stderr)
        return MISUSE


if __name__ == "__main__":
    sys.exit(main())
