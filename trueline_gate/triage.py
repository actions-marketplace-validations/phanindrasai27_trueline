"""The first ten minutes on a folder, before any baseline exists.

Nobody arrives at a regression gate because their retrieval works. They arrive because search
is bad, run `init`, and get a baseline that scores badly. `gate` can then only tell them that
the gate cannot catch a fall from a pass, and "fix retrieval first" is wrong advice for most
of the corpora that produce a bad number: the notes are near copies of each other, or they do
not use the words the questions use, and no retriever fixes either.

So this measures the folder before a baseline exists, with two numbers and one partition:

  findability   can the index find a note from the note's own title and first words? No
                questions, no labels, no model.
  recall        what a gate would record, on questions built from the reader's own notes.

and every miss is sorted into exactly one cause: a tie, a vocabulary gap, or the ranking.
Only the last one is about the retriever. The definitions are the ones `tools/ceiling.py` and
`tools/question_margin.py` already use, moved here so a reader who has not cloned the
repository can run them.

The argument for this shape, and what it cannot do, is in docs/first-look.md.
"""
from __future__ import annotations

import hashlib
import statistics
from collections import Counter
from pathlib import Path

from . import qgen, regress, similar
from .answers import content_terms
from .bm25 import tokenize
from .retrieval import Corpus

K = 5
# below this many scored questions, one question is worth more than 2.5% and the number is a
# smoke test rather than a measurement; the note says so with the reader's own arithmetic
THIN_QUESTIONS = 40
# the share of a question's content words the gold note has to hold for a lexical ranking to
# be able to find it at all
VOCABULARY_SHARE = 0.5


def _tokens(doc: dict) -> set[str]:
    return set(tokenize(f"{doc['title']} {doc['text']}"))


def findability(corpus: Corpus, docs: list[dict], k: int = K) -> dict:
    """How many documents come back in the top k for their own title and opening words."""
    found = 0
    for d in docs:
        query = f"{d['title']} {' '.join(d['text'].split()[:20])}".strip()
        if not query:
            continue
        ranked = [i for i, _ in corpus.bm25.search(query, k)]
        found += d["id"] in ranked
    return {"found": found, "total": len(docs), "share": round(found / len(docs), 3) if docs else None}


def look(folder: str, state: Path = regress.STATE, exclude=(), limit: int = 0,
         k: int = K) -> dict:
    """Measure a folder as it is today. Writes the corpus cache, never a baseline."""
    snap = regress.snapshot(folder, state, exclude=exclude)
    docs = snap["docs"]
    if not docs:
        raise SystemExit(
            f"no readable documents under {snap['folder']}: this reads Markdown, text, HTML, "
            f"docx, PDF, source code and transcripts. Point --folder at the folder your "
            f"documents are in, not at its parent.")
    corpus = Corpus(snap["dir"])
    questions = qgen.generate(docs, limit=limit or regress.default_questions(len(docs)),
                              seed=snap["digest"])
    if not questions:
        raise SystemExit(
            f"{len(docs)} documents, and no question could be built from them: they are too "
            f"short, or too alike, to ask anything distinct. That is a corpus to write in "
            f"before it is a corpus to gate.")
    dev, sealed, split_digest = qgen.split(questions)
    dev_qs = [q for q in questions if q["id"] in set(dev)]
    scored = regress.score(corpus, dev_qs, "C", k)

    tokens = {d["id"]: _tokens(d) for d in docs}
    buckets = Counter()
    examples: dict[str, dict] = {}
    counting = absent = 0
    for q in dev_qs:
        per = scored["per"].get(q["id"], {})
        if q["family"] == "absent":
            absent += 1
            continue
        if q["family"] == "counting":
            counting += 1
            continue
        if per.get("pass"):
            buckets["found"] += 1
            continue
        gold = [s for s in (q.get("sources") or []) if s in corpus.by_id]
        terms = content_terms(q["question"])
        if not gold:
            # the note the question came from is not in the corpus: the ground truth left, not
            # a ranking problem. On a first look this is rare, and it is not a retrieval cause.
            absent += 1
            continue
        overlap = len(terms & tokens[gold[0]]) / max(1, len(terms))
        ties = sum(1 for t in tokens.values() if terms and terms <= t)
        if overlap < VOCABULARY_SHARE:
            cause = "vocabulary"
            detail = (f"the note holds {overlap:.0%} of the question's words, so no "
                      f"word-matching ranking can find it")
        elif ties > k:
            cause = "tie"
            detail = (f"{ties} notes contain every word of the question and only {k} fit in the "
                      f"top {k}, so the answer is a coin flip among them")
        else:
            cause = "ranking"
            if ties:
                why = f"only {ties} note(s) match all of its words and it still ranks below {k}"
            else:
                why = (f"no note holds all of its words and it still ranks below {k}, so the "
                       f"ranking is what loses it")
            detail = (f"the note holds {overlap:.0%} of the question's words, {why}: this one is "
                      f"the retriever")
        buckets[cause] += 1
        examples.setdefault(cause, {"id": q["id"], "question": q["question"], "detail": detail})

    ranked = buckets["found"] + buckets["tie"] + buckets["vocabulary"] + buckets["ranking"]
    find = findability(corpus, docs, k)
    duplicates = len(docs) - len({hashlib.sha1(d["text"].strip().encode()).hexdigest() for d in docs})
    # How many distinct documents this corpus actually holds. A note repeated thirty times is
    # one document for retrieval, and the count is what separates "dedupe the copies" from
    # "there is nothing distinct here to retrieve".
    groups = similar.clusters(docs)
    distinct = len(groups)
    largest = [len(g) for g in groups[:3]]
    recall = scored["recall@k"]
    decidable = buckets["found"] + buckets["ranking"]
    chance = round(k / len(docs), 3)
    shares = {c: (buckets[c] / ranked if ranked else 0.0)
              for c in ("found", "tie", "vocabulary", "ranking")}

    if ranked < 5 or len(docs) < 5:
        verdict = "empty"
    elif len(docs) >= 20 and distinct <= max(3, 0.25 * len(docs)):
        verdict = "consolidate"
    elif shares["tie"] >= 0.5:
        verdict = "ties"
    elif shares["vocabulary"] >= 0.4:
        verdict = "vocabulary"
    elif find["share"] is not None and find["share"] < 0.6:
        verdict = "unfindable"
    elif shares["ranking"] >= 0.4:
        verdict = "ranking"
    elif recall >= 0.8:
        verdict = "healthy"
    else:
        verdict = "mixed"

    return {
        "folder": snap["folder"], "documents": len(docs), "questions": len(questions),
        "dev": len(dev_qs), "sealed": len(sealed), "split_digest": split_digest,
        "scored": ranked, "counting": counting, "absent": absent,
        "findable": find, "recall": recall, "chance": chance,
        # every key, present even at zero: a reader (and a script) should see the whole
        # partition, because a zero is a finding
        "buckets": {c: buckets.get(c, 0) for c in ("found", "tie", "vocabulary", "ranking")},
        "shares": {c: round(v, 3) for c, v in shares.items()},
        "decidable": decidable, "ceiling": round(decidable / ranked, 3) if ranked else None,
        "duplicates": duplicates,
        "distinct": distinct,
        "distinct_share": round(distinct / len(docs), 3),
        "cluster_threshold": similar.THRESHOLD,
        "largest_clusters": largest,
        "questions_per_document": round(len(questions) / len(docs), 2),
        "median_words": int(statistics.median([len(d["text"].split()) for d in docs])),
        "verdict": verdict,
        "advice": _advice(verdict, len(docs), ranked, buckets, find, recall, chance,
                          distinct, largest),
        "sample_note": _sample_note(ranked, len(docs)), "examples": examples,
        "k": k, "digest": snap["digest"],
    }


def _verdict(shares: dict, findable: float | None, recall: float, distinct: int,
             documents: int, ranked: int) -> str:
    """One label for the state of this corpus. Order matters: the first that fits wins.

    Consolidate comes before ties because a corpus that is one note written many times is not
    a tie problem, and the two want different work: consolidate, not dedupe.
    """
    if ranked < 5 or documents < 5:
        return "empty"
    if documents >= 20 and distinct <= max(3, 0.25 * documents):
        return "consolidate"
    if shares["tie"] >= 0.5:
        return "ties"
    if shares["vocabulary"] >= 0.4:
        return "vocabulary"
    if findable is not None and findable < 0.6:
        return "unfindable"
    if shares["ranking"] >= 0.4:
        return "ranking"
    if recall >= 0.8:
        return "healthy"
    return "mixed"


def _advice(verdict: str, docs: int, ranked: int, buckets: Counter, find: dict,
            recall: float, chance: float, distinct: int = 0,
            largest: list[int] | None = None) -> list[str]:
    """What to do, per cause. One cause, one fix: that is the whole point of the partition."""
    out: list[str] = []
    if verdict == "empty":
        return [f"{docs} documents and {ranked} scored questions is not enough to measure "
                f"anything. Add the notes or documents you search, and run this again: a "
                f"corpus with one distinct question per document is where a gate starts."]
    if verdict == "consolidate":
        out.append(
            f"{docs} documents, and {distinct} distinct ones: the largest groups are "
            f"{', '.join(str(n) for n in (largest or [])[:3])} documents that say the same "
            f"thing. That is why the score is low, and deleting exact copies will not move it: "
            f"the notes that remain still say the same thing.")
        out.append(
            "Consolidate: keep one note per group and merge in whatever the others add. "
            "`trueline duplicates --folder PATH --residue` prints what each note adds once the "
            "group's shared words are taken out, which is the merge list without reading the "
            "notes; on a duplicated export it is a number per note and there is nothing to merge.")
        # where the path ends, because "consolidate" is a step and not a destination: the reader
        # who consolidates and runs init otherwise meets a thin-corpus warning and has been told
        # the truth twice and helped once
        per_note = ranked / docs if docs else 0.0
        needed = int(THIN_QUESTIONS / per_note) + 1 if per_note else 0
        out.append(
            f"Where that ends: consolidation leaves {distinct} notes, and {distinct} notes is a "
            f"corpus to write in, not to gate. A gate needs about {THIN_QUESTIONS} scored "
            f"questions before it can fail on a real change, and this corpus yields {per_note:.2f} "
            f"scored questions per note, so roughly {needed} notes is where a gate starts to mean "
            f"something. The number to watch is the scored-question count this command prints: "
            f"write until it reaches {THIN_QUESTIONS} and the verdict stops saying consolidate, "
            f"then run `trueline init`.")
    elif verdict == "ties":
        out.append(
            f"{buckets['tie']} of the {ranked} questions that were scored are in a tie: more "
            f"notes contain every word than there are places in the top {K}. That is your "
            f"notes, not your retriever, and it is why the score is low.")
        out.append(
            "Dedupe before you index, keeping the newest copy of a near-identical note, and "
            "strip the boilerplate every note repeats (tag lines, templates, chat scaffolding). "
            "Measured on this repository's own corpora, stripping scaffolding moved recall@5 "
            "from 0.066 to 0.115 on a corpus that had it.")
        out.append("Then run `trueline init` and gate the corpus you have left.")
    elif verdict == "vocabulary":
        out.append(
            f"{buckets['vocabulary']} of {ranked} misses are vocabulary: the note a question "
            f"was built from holds fewer than half of that question's words. No word-matching "
            f"ranking can find those, however it is tuned.")
        out.append(
            "Either install the dense extra (`pip install 'trueline-gate[dense]'`) and gate "
            "both arms, which can match a paraphrase, or write the notes in the words you "
            "search with. A lexical gate will keep reporting these as misses.")
    elif verdict == "unfindable":
        out.append(
            f"Only {find['found']} of {find['total']} notes come back in the top {K} for their "
            f"own title and first words. The index cannot tell your notes apart, which is "
            f"usually many notes that are nearly the same note.")
        out.append("Dedupe first, and give notes a title that says what they are. Then run "
                   "this again.")
    elif verdict == "ranking":
        out.append(
            f"{buckets['ranking']} of {ranked} misses are the ranking: the note holds the "
            f"question's words, no tie is in the way, and it still ranks below {K}. This is "
            f"the case where fixing retrieval is the right next step.")
        out.append(
            "Chunk long notes before indexing: on this repository's hardest corpus, 100-word "
            "windows moved recall@5 from 0.50 to 0.72 on the same questions. If you already "
            "have an index, pass `--retriever module:factory` and gate that instead.")
        out.append("Then run `trueline init`.")
    elif verdict == "healthy":
        out.append(f"recall@5 {recall:.2f} on {ranked} questions built from your own notes, "
                   f"against {chance:.2f} for five random notes. Nothing to fix first.")
        out.append("Run `trueline init`, commit the baseline with your corpus, and add the "
                   "action. That is the gate, and it will mean something.")
    else:
        out.append(
            f"No single cause dominates: {buckets['tie']} ties, {buckets['vocabulary']} "
            f"vocabulary gaps, {buckets['ranking']} ranking misses out of {ranked}. Start "
            f"with whichever is largest; each has its own fix, below.")
        out.append("Ties: dedupe and strip boilerplate. Vocabulary: a dense arm or rewrite the "
                   "notes. Ranking: chunk long notes or pass your own retriever.")
    # the ratchet: a gate on a weak corpus is not worthless, and saying so is what stops the
    # reader believing they have to fix everything before they can protect anything
    passing = buckets["found"]
    if passing and verdict not in ("healthy", "empty", "consolidate"):
        out.append(
            f"Gate it anyway, as a ratchet: {passing} questions pass today, and a baseline now "
            f"catches a change that breaks one of them while you do the fixing. It cannot catch "
            f"much else yet, which is what the numbers above are for.")
    return out


def _sample_note(ranked: int, docs: int) -> str:
    """What a number from this many questions can and cannot tell the reader."""
    if ranked >= THIN_QUESTIONS:
        return (f"{ranked} scored questions: one question is {1 / ranked:.1%} of the score, so a "
                f"single flipped question is not a verdict and the gate's paired test needs five "
                f"one-way flips before it fails anything.")
    if ranked:
        return (f"{ranked} scored questions is thin: one question is {1 / ranked:.0%} of the "
                f"score. That can tell you whether search is broadly broken and cannot tell you "
                f"whether a small change regressed. A gate needs about {THIN_QUESTIONS} dev "
                f"questions before it can fail on a real regression rather than on noise; this "
                f"corpus yields one question per {docs / max(1, ranked):.1f} documents.")
    return "no question was scored, so there is no number to read yet."
