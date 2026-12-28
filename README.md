# trueline

You change a chunker, re-import a folder, or add a week of meeting notes, and search gets quietly worse. No error, no failing test, nothing in the logs. The first you hear about it is someone who could not find a note they know exists.

**Trueline answers "did my last change make retrieval worse", not "how good is my retrieval".** It records a baseline of the questions your corpus can answer, re-runs the same questions on every change, and exits 1 with the cause and the fix when one stops working. No key, no model, no network.

trueline is one of eight repositories that come at the same question from different sides. If you are not certain this is the one you need, [Where to start](https://github.com/phanindrasai27/evidence) sets out what each one answers and what it cannot see.

```bash
make demo-gate      # from a clone: the first gate passes, the second must fail
```

It needs Python 3.10 and nothing else. That command builds two small corpora, gates both, and prints the reason the second one failed.

If search is bad **today**, a gate is not what you need first, and `trueline check --folder notes` is: it measures the folder you have, before any baseline, and says whether a low score is your retrieval or your notes. That is [the next section but one](#the-first-ten-minutes-measure-before-you-gate).

## What it solves, and what it needs from you

One failure, and only one: a change to your documents or your index that makes retrieval
worse without making anything else fail. A chunker edit, a re-import, a folder of meeting
notes added, a page rewritten. Nothing throws, the tests still pass, and a week later
someone cannot find a note you know is in there.

What it needs from you is a folder and one small file:

- **the folder** your documents live in, Markdown, text, HTML, docx, PDF, source code or
  transcripts. Not a notes app, not an index: the files;
- **`.trueline/config.json`**, committed next to the baseline, naming that folder. Three
  lines of JSON, described in [the three steps](#put-it-in-your-ci-in-three-steps). It is a
  file so that the corpus scope is reviewed with the corpus, and so the workflow does not
  repeat it.

What it needs from the machine is Python 3.10 and nothing else. No key, no model, no
network, no GPU. The fast gate is a BM25 index over your documents: measured at 50,000
documents in 9.4 s cold and 5.4 s warm ([docs/benchmarks.md](docs/benchmarks.md)), and
half a second on a 163-page documentation tree.

What the first baseline costs, measured on a repository that is not this one: FastAPI's own
documentation, 163 pages and 8,263 commits of history, `trueline init` took 13.7 s and wrote
a 110 KB baseline. That is the one-off. Every later gate on the same tree took 0.5 s.

What happens when it fails is the rest of this page, and it is the part that matters: an
exit code, the questions that broke, the mechanism, and the fix, in the build log where the
person who broke it is already looking.

## What it prints when a change regresses retrieval

Real output, from the command `make demo-gate` runs. Nothing is edited for length: the
latency line and the `auto` line are part of it.

```console
$ trueline --state .trueline-demo gate --folder demo/corpus-v2
trueline gate  demo/corpus-v2
  baseline 2026-12-20T19:26  61 docs  digest 61b4aec97a42
  now      110 docs  digest c21d92dc7c2e  (+50, -1)

  arm C  bm25           recall@5 0.93 -> 0.70   -0.22   FAIL
  latency  median 0.05 ms -> 0.06 ms  1.19x  (reported only)

  paired  arm C  6 broke, 0 recovered of 6 questions that changed state  p=0.016 (alpha 0.05)  distinguishable from noise
  auto  lexical only: no embedding backend installed, so the dense arms are not gated. the `dense` extra (`pip install .[dense]`) adds them, offline after the first download

  10 counting answer(s) moved because the corpus grew, which is arithmetic, not a regression: 3 to 9 (6 added notes mention it), 4 to 24 (20 added notes mention it), 4 to 24 (20 added notes mention it)
  re-baseline deliberately if the new counts are the ones you want to hold

  6 of 46 dev questions regressed, 2 causes:
     2  near-duplicate dilution    6 documents added since the baseline sit above the gold note and share 58%, 58%, 58% of their words with it
     4  term flood                 12 added notes contain 71%, 71%, 71% of the question's words and answer none of it; the gold note is now at rank 18

  first failure:
    q-lexical-010  What did I write about legal and wants?
    6 documents added since the baseline sit above the gold note and share 58%, 58%, 58% of their words with it
    fix: dedupe on ingest, keeping the newest copy of a near-identical note
    basis: measured (a negative result from building this tool: collapsing near-identical threads after ranking did not recover recall)

  exit 1: retrieval regressed against the stored baseline. `trueline explain <id>` for one question.
```

One question, taken apart. The cause is named, the fix is named, and the fix says what it is based on:

```console
$ trueline --state .trueline-demo explain q-lexical-010 --folder demo/corpus-v2
trueline explain  q-lexical-010
  question  What did I write about legal and wants?
  answer    Log retention is 30 days, and legal wants 90.
  gold      d47be4111b3  'Log retention notes' (2024-02-27)
  baseline  pass  rank 1
  now       rank 7

  cause     near-duplicate dilution
  6 documents added since the baseline sit above the gold note and share 58%, 58%, 58% of their words with it
  fix       dedupe on ingest, keeping the newest copy of a near-identical note
  basis     measured: the ranking-time version of this fix was tried and failed: collapsing near-identical threads after ranking did not recover recall, so the fix has to happen before indexing
  source    a negative result from building this tool: collapsing near-identical threads after ranking did not recover recall

  ranked above the gold note:
    new  2026-12-19  Log retention notes
    new  2026-12-20  Log retention notes
    new  2026-12-21  Log retention notes
    new  2026-12-22  Log retention notes
    new  2026-12-23  Log retention notes
```

## The first ten minutes: measure before you gate

`init` records whatever your retrieval scores, and `gate` can then only tell you it can catch a
fall from a pass. That message arrives after you have built the gate, and its advice can be
wrong. On a notes export that had been imported twice (250 dated standups that share eight tag
words, ten of them copied four times each, `python -m tools.make_vault`):

```console
$ python -m tools.make_vault --out vault/notes      # the corpus above, reproduced
$ trueline check --folder vault/notes
trueline check  vault/notes
  290 documents, 148 questions built from them (0.51 per document, median 21 words)

  your index, on your own notes
    findable    290/290 notes come back in the top 5 for their own title and first words (1.00)
    recall@5    0.04   4 of 99 questions answered from the note they were built from
                five random notes would score 0.02

  why the other 95 miss
      95  tie         more notes contain every word than fit in the top 5, so the top 5 is a coin flip among them
          e.g. What did I write about daily and notes?
               290 notes contain every word of the question and only 5 fit in the top 5, so the answer is a coin flip among them
       0  vocabulary  the note does not hold the question's words, so no word-matching ranking can find it
       0  ranking     the note has the words and no tie is in the way, and it still ranks below the cut: this one is the retriever

  a ranking can decide 4 of the 99 questions (0.04). The other 95 measure your notes, not your retriever.
  distinct    8 of 290 documents say something the others do not (grouped at 0.80 word overlap)
  40 of them are exact copies of another document.
  (12 counting question(s) are answered by arithmetic and 3 have no note in the corpus; neither is a ranking result.)

  99 scored questions: one question is 1.0% of the score, so a single flipped question is not a verdict and the gate's paired test needs five one-way flips before it fails anything.

  what to do
    - 290 documents, and 8 distinct ones: the largest groups are 40, 40, 35 documents that say the same thing. That is why the score is low, and deleting exact copies will not move it: the notes that remain still say the same thing.
    - Consolidate: keep one note per group and merge in whatever the others add. `trueline duplicates --folder PATH --residue` prints what each note adds once the group's shared words are taken out, which is the merge list without reading the notes; on a duplicated export it is a number per note and there is nothing to merge.
    - Where that ends: consolidation leaves 8 notes, and 8 notes is a corpus to write in, not to gate. A gate needs about 40 scored questions before it can fail on a real change, and this corpus yields 0.34 scored questions per note, so roughly 118 notes is where a gate starts to mean something. The number to watch is the scored-question count this command prints: write until it reaches 40 and the verdict stops saying consolidate, then run `trueline init`.
```

Two numbers do the work. **Findability** asks whether the index can find a note from the note's
own title and first words, with no questions and no labels: 1.00 here, so the index is fine.
**Recall** is what a gate would record: 0.04. And every miss is sorted into exactly one cause,
because the causes want opposite work:

| cause | what it means | what fixes it |
|---|---|---|
| tie | more notes contain every content word of the question than there are places in the top k | dedupe, strip the boilerplate |
| vocabulary | the note a question was built from holds under half of that question's words | a dense arm, or write the notes in the words you search with |
| ranking | the note has the words, no tie is in the way, and it still ranks below the cut | chunk long notes, or pass your own retriever |

Only the last one is about the retriever, which is why "fix retrieval first" was the wrong
sentence for this corpus. And the last line of the numbers is the one that decides the advice:
290 notes holding 8 distinct documents is not a corpus to dedupe, it is a corpus to consolidate,
because deleting the copies leaves the same eight things written 250 times. `trueline duplicates
--folder notes` prints the groups, exact copies first and then near-duplicates with paths, and
`--residue` adds what each note in a group contributes once the group's shared words are taken
out: on this corpus that is one number per note, so the group is one note and forty numbers and
the merge needs no reading at all. It lists; it never deletes.

`check` ends with what to do about the cause it found, and on a corpus that is weak but not
hopeless it adds the thing the old message missed: a baseline recorded now is still worth having
as a ratchet, because it catches a change that breaks one of the few questions that pass while
you do the fixing.

The scored-question line in the block is the other thing worth reading before trusting any of
this: it says what a question set that size can and cannot tell you, with your own arithmetic
rather than a fixed warning. The reasoning, the thresholds and what this cannot do are in
[docs/first-look.md](docs/first-look.md).

## Put it in your CI in three steps

**1. Commit one file.** The settings live with the corpus, not in the workflow:

```json
{
  "folder": "notes"
}
```

`.trueline/config.json`. It can also hold `exclude` (a list of glob patterns), `tolerance`,
`k`, `alpha`, `latency_factor`, `full`, `strict` and `retriever`, and every one of them is a
flag too. A flag on the command line wins over the file. A key this version does not read is
an error that names the keys it does read, because a setting that is silently ignored is
worse than one that is missing.

`strict` is the one to read about before you set it. By default a single question that
regresses is a warning, because the paired test needs five one-way flips before it can tell a
change from noise. On a documentation tree no single page sources more than one question, so
no single rewritten page can ever fail a build. `strict` fails on any question that
regresses, and says in the verdict that the statistics disagree with it. Measured on both
paths in [docs/adoption.md](docs/adoption.md).

**2. Add the workflow.** The action reads that file, so there is nothing to configure here:

```yaml
- uses: actions/checkout@v4
  with: { fetch-depth: 0 }     # the baseline is read from the base branch
- uses: actions/setup-python@v5
  with: { python-version: "3.11" }
- uses: phanindrasai27/trueline@v1
```

**3. Open a pull request.** The first one in a repository has no baseline on the base branch,
because nobody has run `init` yet, and refusing to gate there would be a dead end. So the
gate builds one from the base branch's own corpus for that run, grades the branch against it,
and says so in the log. Same corpus, same questions, same retriever: the only difference from
a committed baseline is that it is rebuilt instead of read, which costs the `init` above
(13.7 s on those 163 pages).

To stop rebuilding it, commit the baseline on the branch you merge into:

```bash
trueline init --folder notes
git add .trueline && git commit -m "retrieval baseline"
```

That is 110 KB: `baseline.json`, `questions.jsonl` and a `.gitignore` that keeps the corpus
snapshot, which every gate run rebuilds, out of the commit. From then on the gate reads it,
and the question set stops moving under you. What the awkward parts actually cost, measured
while adopting this on a repository that is not this one, is in
[docs/adoption.md](docs/adoption.md).

The config file and the first-baseline behaviour need 0.5.0 or later. The action always runs
its own tag, so CI gets them either way; if `pip install trueline-gate` gives you 0.4.x, use
`pip install .` from a clone for the local commands until the next release.

What a contributor sees when their pull request regresses is the block above this section:
the exit code, the questions, the cause, the fix, and the note that says which baseline it
compared against. Nothing to install, nothing to run locally.

## Why a percentage threshold is not enough

4,000 notes, 364 questions of which 291 are dev, 138 with an answer that currently comes back. Five notes get flooded with short notes repeating their words, the shape an index dump leaves behind. Six questions stop working. Recall falls 2.0%.

A 5% threshold passes that change. It is under tolerance, and the average moved by less than the number someone picked. `python -m tools.show_gap` reproduces it, and prints both verdicts:

```console
6 of 291 dev questions regressed, 1 causes:
   6  tag list    8 added notes are shorter than half the gold note and carry 2 of the question's terms, ...

aggregate guard (5% tolerance): drop +0.020 -> pass
paired test (alpha 0.05):       p=0.016 -> FAIL
```

The decision is two guards, and either one fails the build:

- **the paired test**: McNemar's exact test on the questions that changed state. If the change were noise, each flip would be a coin, so six flips one way and none the other is not noise;
- **the aggregate**: a drop in recall beyond `--tolerance` (5% by default), which catches a broad shallow slide that never reaches significance on any single question.

A question that flips is evidence, not a verdict. If neither guard fires, the gate passes and prints a warning naming what flipped, because one flip out of twenty is exactly what noise looks like. That is the whole idea: a threshold asks whether the average moved enough, a test asks whether the change is distinguishable from chance on the same questions, and the gate uses both.

The corpus generator behind that example is in the repo (`tools/make_wide.py`): synthetic, fixed seed, a stated model of what a corpus is. The numbers above are from a run.

## Commands

```console
$ trueline check --folder notes         # before any baseline: is a low score retrieval or notes
$ trueline duplicates --folder notes    # which documents are the same document
$ trueline init --folder notes          # build the question set, store a baseline
$ trueline gate --folder notes          # compare, name the cause, exit 1 on a regression
$ trueline run --folder notes           # every arm this machine can run, one verdict
$ trueline cost                         # what the recorded run cost, and what that bought
```

The fourth verb is `explain`. When a question breaks, the gate prints its id, and
`trueline explain <id> --folder notes` takes that one apart. The ids are derived from your
corpus, so the id to paste is the one the gate printed rather than one from this page.

Every verb takes `--json` and then prints one object instead of the human table: the same
numbers, keyed, with nothing else on stdout. An error (a folder with no readable documents,
a baseline built with different `--exclude` patterns) still exits non-zero and still writes
its message to stderr, so a script reads the object when the exit code is 0 and the message
when it is not. `run`'s exit code is 0 whatever the verdict, with or without `--json`; `gate`
is the verb that fails a build.

```bash
pip install trueline-gate
```

The package name is **`trueline-gate`, not `trueline`**: there is
an unrelated, dormant `trueline` on PyPI (a spec-driven-development tool for Claude Code),
and `pip install trueline` gets you that one, along with a `trueline` command of its own.
The name is the only route this page gives. A release-asset URL is a second copy of the
version, and 0.3.0 is what that cost: one number, two wheels, two different builds, and no way
for a reader to tell which one they had. See
[the troubleshooting note](#pip-install-trueline-installed-something-else).

To leave out archives and drafts, pass `--exclude 'archive/*' --exclude '*/drafts/*'`
to `init`, `run`, `gate` and `answers`. Quote the patterns so your shell leaves them
intact. Matching is case-sensitive against the whole relative path with forward
slashes. A star can span directories. Use the same set of patterns when gating
the baseline. Unmatched patterns produce a warning and appear in
`unmatched_excludes` in JSON output.

## What the numbers are, from runs in this repo

Demo corpora, `python demo/make_demo.py`: 61 dated notes, then the same journal six weeks later after an import added 50 documents and deleted one.

| corpus | documents | recall@5 | gate | what it named |
|---|---|---|---|---|
| `demo/corpus-v1`, the baseline | 61 | 0.93 | exit 0 | nothing moved |
| `demo/corpus-v2`, after the bad import | 110 | 0.93 → 0.70 | exit 1 | 6 of 46 dev questions regressed, causes near-duplicate dilution and term flood. Six one-way flips give p=0.016, so the paired test is what fails this one |
| `fixtures/quotes` → `fixtures/quotes-imported`, a second corpus shape | 24 → 72 | 1.00 → 1.00 | exit 0 | nothing: the import adds 49 noise documents and no dev question loses its note |

`fixtures/quotes` is 24 short notes with no identifiers and no dates, 21 questions (17 dev, 4 sealed), recall@5 1.00. The imported variant adds one tag note and one summary note per source note. It used to report two regressions there, and both were a defect in the tokenizer rather than the import, which is in the CHANGELOG; it is now the one measured case of the gate staying quiet on a change that regresses nothing.

Four arms, one corpus, one question set: `trueline run --folder <corpus> --full` prints the table for
whatever corpus you point it at, and that is the only place those numbers live. There is no committed
full-arm table in this README because the corpus it would describe is not in the repo, and a number
without its corpus is not a measurement.

## Point it at your own notes

Four steps, no key:

```bash
pip install ".[docs]"     # the [docs] extra adds pypdf, for PDF input only
trueline --state .trueline init --folder ~/notes
trueline --state .trueline gate --folder ~/notes     # exits 1 when it regressed
git add .trueline && git commit -m "retrieval baseline"
```

It reads Markdown, plain text, HTML, `.docx`, PDF, source code and transcripts (`.vtt`, `.srt`). HTML and docx are parsed with the standard library; PDF needs the extra. The folder can be anything you keep notes or documents in, not just an Obsidian vault. Code files over 400 KB are reported as too big rather than indexed.

Two things to know before you trust it on your own corpus:

- **Commit `.trueline/` with the corpus.** The comparison only means something if the baseline is stored next to the notes it was built from. In CI the action reads the baseline from the base branch, so a pull request is compared against what is on `main`, not against a baseline the branch just regenerated.
- **A very small or very uniform corpus yields few questions.** `init` derives them from the notes, and a folder of near-identical notes yields few distinct ones. That is not a failure, it is the tool telling you there is little to test.

## What it can catch, and what it cannot

How small a change the gate can see is arithmetic on the question count, and the two guards count differently. Both rows are corpora this repository rebuilds: the demo from `demo/make_demo.py`, the large one from `tools/make_wide.py`.

| dev questions the lexical arm scores | one broken question | the aggregate guard (5%) fires at | the paired test fires at |
|---|---|---|---|
| 27 (61-note demo) | 3.7% | 2 questions | 5 one-way flips, p=0.031 |
| 242 (4,000 notes) | 0.4% | 13 questions | 5 one-way flips, p=0.031 |

One flip is p=0.500 whatever the size of the set, because the paired test asks only whether the
questions that changed state could be coin flips: it needs five one-way flips (p=0.031) before
it can fail anything, and no corpus size changes that. The aggregate guard moves with the size
instead, which is why `tools.show_gap` fails on the paired test at p=0.016 while the aggregate
passes at 2.0%.

The question set scales with the corpus: `regress.default_questions()` asks for one and a half questions per document, floored at 40 and capped at 1,000, so a 200-note corpus yields 148 questions and the 61-note demo 56 (46 dev, 10 sealed). 56 questions on 61 notes is a smoke test sized to run on every push, not a benchmark.

Read this before you rely on it:

- It scores **retrieval**, not answers. A passing gate says the right notes still surface, not that a generated answer would be good.
- The default gates **every arm the machine can run**: lexical plus dense and hybrid when an embedding backend is installed, lexical alone with a printed note when it is not. On a machine without one, a regression that only hurts the dense path still passes.
- The lexical gate is fast at scale. Measured here: 50,000 documents gate in 9.4 s cold and 5.4 s warm. The numbers and the profile are in [docs/benchmarks.md](docs/benchmarks.md).
- Counting questions are answered by **arithmetic** over the corpus, so when the corpus grows the counts move. The gate tells a count that moved because documents were added from one that moved for another reason, and only the second fails the build.
- When it cannot name a mechanism it prints `cause unclear` and the checks it ran, rather than inventing one.
- It says nothing about **latency, cost, or memory** except the median retrieval time it reports.
- **False alarms and the blind spot are measured.** Over 40 corpora and 240 benign edits, plus
  40 untouched controls, no corpus produced a false alarm (0 of 40, 95% upper bound 8.8%), and a
  change that breaks one to four of 291 questions passes: the paired test needs five one-way
  flips before it can fail anything. Both numbers, the guard-by-guard comparison and the raw
  records are in [docs/precision.md](docs/precision.md).
- Sometimes the move is correct. Then you re-baseline on purpose with `init --force`, and the diff of the baseline is the record of what changed.
- Where it sits next to existing tools, and what it will never catch, is in [docs/positioning.md](docs/positioning.md).

## What the recall number can reach

A recall number can only reach as far as its question set allows. When more notes contain every word of a question than there are places in the top five, the right note is in a tie, and no ranking can pick it: the retriever returns five of the tied notes and the question is a coin flip.

`python -m tools.ceiling --folder <corpus>` counts those questions, and [docs/ceiling.md](docs/ceiling.md) has the numbers for every corpus here. On the demo, 22 of the 27 scored questions can be decided by ranking and all 22 pass; the other five are ties among 12 notes that share a sentence. On the 4,000-note synthetic corpus, 204 of 242 are ties, because that generator reuses two-word subject names. So the low recall of the large corpora measures their question sets, not the retriever.

## Can it tell a good retriever from a bad one?

On the corpora above it cannot: every question a ranking can decide already passes, so the number moves with the question set rather than with the retriever. `tools/make_hard.py` builds a corpus where it does move. Forty projects, one long note per project holding that project's answer among nine hundred words of ordinary project notes, and one to six short notes per project that name the same project and field and answer nothing. Same forty questions, k=5:

| retriever | recall@5 |
|---|---|
| five notes at random | 0.03 |
| BM25 over whole notes, which is the gate's arm C | 0.60 |
| BM25 over 100-word windows of each note | 0.93 |

So the number separates a retriever from chance by 0.57, and it prices the "chunk long notes before indexing" rule at +0.33 on the same questions. `python -m tools.chunk_ablation --folder /tmp/hard` reproduces it, and the model behind the corpus is in [docs/ceiling.md](docs/ceiling.md).

## Answer quality, if you want it

Retrieval is what the gate decides. Whether the answer *reads* well is a different question, and it is a separate verb that the gate never calls:

```bash
trueline init --folder notes
trueline answers --folder notes --limit 40          # no model, no key
```

Without a model it reports three numbers from the retrieved context: how many questions it answered rather than refused, how many cited the note the answer came from, and how many contained the expected answer verbatim. On the demo corpus, the first forty dev questions, arm C:

```console
  40 dev questions, arm C, k=5
  answered rather than refused:   20/40
  cited the note the answer came from: 15/40  (0.38)
  answer text present verbatim:   17/40  (0.42)
```

`--judge` adds a model grading each answer against its context. It asks the endpoint at `TRUELINE_LLM_URL` whether a model answers there, defaulting to a local server; if none does, it refuses and names the variable in the error. That refusal is the point: the no-key promise belongs to the gate, and nothing in `init`, `run`, `gate` or `explain` can reach a model.

## What a run cost, and what that quality bought

`gate` says how good a run was. It says nothing about what that quality cost, so a reader
cannot tell a cheap improvement from an expensive one, and cannot ask whether a cheaper arm
would have done the same job. `trueline cost` prices a run that already happened: it reads a
record, computes nothing about your corpus, and runs no retrieval at all.

```console
$ trueline --state .trueline-demo cost --runner github-actions/linux-2-core
trueline cost  .trueline-demo/baseline.json  (baseline record)
  run      trueline --state .trueline-demo init --folder demo/corpus-v1 --force
           61 documents, corpus digest 61b4aec97a42, 46 dev questions, k=5, arm C, bm25, recorded 2026-12-28T13:26
           Linux-7.3.4-x86_64-with-glibc2.35, python 3.10.12, 1 cpus

  cost
    tokens                   0  counted      the record names 0 metered model calls
    dollars            $0.0060  counted      1 billed minute(s) at $0.006/minute, row github-actions/linux-2-core, price read 2026-12-28
    scoring              3.3 ms  counted      median 0.033 ms per question
    wall               229.3 ms  counted      the whole command
    review                   -  not measured no run record can know the minutes a person spent reading the verdict. Pass --review-minutes N to record them, or --estimate-review-minutes N --estimate-because "..." to mark an estimate as one

  attention  not measured, and it is the cost that scales: at this size the billed minute cannot separate two runs, and the minutes a person spends when it fails can. --review-minutes N records them.

  quality
    recall@5              0.93  counted      25 of 27 scored questions pass; the record's own baseline: arms.C, over the 27 of 46 dev questions that are ranked; the rest are counting questions, answered by arithmetic

  per unit
    questions passing per dollar            4166.6667 questions/USD    counted       (not informative)
                                           the metered cost of this run is $0.006000, under a cent: a per-dollar ratio here is arithmetic on a denominator smaller than the smallest bill, not a result
    dollars per question                       0.0002 USD/question     counted     
    questions passing per second of scoring  7509.7627 questions/s      counted     
    seconds of scoring per question            0.0001 s/question       counted     
    questions passing per review minute             -                  not measured
                                           no run record can know the minutes a person spent reading the verdict. Pass --review-minutes N to record them, or --estimate-review-minutes N --estimate-because "..." to mark an estimate as one

  cannot see
    - the price of the machine you already own: a local run is priced at zero metered dollars because no service is metered, not because the machine is free
    - what it cost to write the corpus, or to run the pipeline that produced it
    - the cost of a wrong verdict: a gate that passes a regression costs more than any number in this record, and nothing here prices it
    - any quantity this record did not capture; those are listed in `not_measured` rather than estimated
    - prices after the day the row was checked; a stale row turns dollars into an estimate

  falsifier  re-run the command in run.command on this corpus with this baseline, price the same seconds with the same row, and read the same grader: if the recall, the seconds or the price differ, this record is wrong
```

**The cost axis cannot separate two runs at this size, and that is the finding.** One billed
runner minute is 60 seconds. The gate on the demo corpus is 18.9 ms, and the baseline run is
203 ms, so both bill the same minute and a per-dollar comparison comes out 4,166 against
3,166 questions per dollar, both printed with `informative: false`. Two runs that differ by a
factor of ten in work are identical in dollars until one of them fills a minute. On the
machine in `docs/benchmarks.md` a 50,000-document gate takes 34.5 s of that minute, so a gate
starts to cross the billing boundary somewhere around 85,000 documents, which is the one
figure on this page that is extrapolated rather than measured. Below that, a per-dollar ratio
is a measurement of GitHub's rounding, not of your tool.

The honest headline of this rung is a strange sentence: **its leading number is an estimate, and
the counted numbers it carries are the ones that turned out not to discriminate.** The record
says which is which in `ratios_counted`, `ratios_estimated` and `ratios_not_measured`, near the
top, so a reader deciding whether to trust the page sees it in one glance.

**The cost that scales is a person's attention.** The minute someone spends reading a failing
verdict is the axis that actually separates two configurations, so `review_minutes` is the
first ratio rather than the third of five. It is always **estimated**, never counted: `--review-minutes 12` records that the operator
said twelve, not that twelve was measured, and nobody can check a person's clock. Without it the
figure is absent, and absent is not zero.

Four quantities, and each one says how it is known. Tokens, dollars and latency are
**counted**: the token count comes from a counter at the one place a model call can happen,
the billed minutes from a price row with the day it was read, and the seconds from this
machine's clock. Review minutes are **not measured** unless a person records them. A quantity
nobody captured is printed as not measured rather than as a zero, and named in `not_measured`
instead of being dropped.

The quality is read from the grader the record already ran, never recomputed, so the record
cannot disagree with the gate that produced it. A ratio is counted only when every input
under it is counted. A gate run with `--sample` says `sampled: true` and the record repeats
it beside the quality, because a sampled run priced as if it scored everything is wrong in
the flattering direction.

Two records over the same questions answer the rung's real question:
`trueline cost --record a.json --against b.json` prints the cost delta, the quality delta and
the questions that flipped. The comparison names the questions that changed state, by id, in
both directions, and runs the gate's own paired test over them. That test's null is a coin
per flip under a corpus change; comparing two retrievers over one corpus is a related claim,
not the same one, and the page says so rather than borrowing the authority. Two records that
did not measure the same question set are refused.

The record is emitted in `basis`'s cost schema, because that repository is where the shape is
specified and a stranger can implement it from the spec alone. This is the first cost record in
the family with no person in the middle: the emitter writes the schema, the guard in `basis`
reads it, and the figure a stranger gets is the figure the emitter produced. Quality is carried
as a count with its denominator (`value` and `of`), not a rate, and the per-dollar ratio says in
the same breath that it only compares runs that scored the same number of questions. `--format trueline` writes the
earlier `trueline-cost/1` instead, so the figures this page states stay reproducible.

Prices come from outside the repository and go stale, so `trueline_gate/prices.json` carries
a row per thing a run can consume, each with the page it was read from, the day it was read,
and the observation that would make it wrong. A row older than 90 days turns dollars into an
estimate and names itself, and a record is priced against its own date rather than against
today, because a record is a claim about a run and a run has a date. That rule is a
mitigation, not a check: **a price that changed yesterday is still printed as counted today**,
because nothing in this repository fetches the pricing page. A runner the table does not hold
is not priced at all. `--prices PATH` reads a table of your own. The full argument, including
what this cannot see, is [docs/cost.md](docs/cost.md).

## Gate your own retriever

The built-in BM25 is the fast path, not the point. If you already have an index, point the gate at it and keep the diagnosis:

```bash
trueline init --folder notes --retriever mypkg.index:make_retriever
trueline gate --folder notes --retriever mypkg.index:make_retriever
```

`module:factory` is imported and called once; it returns any object with `search(query, k) -> [(doc_id, score), ...]`. The baseline records which retriever built it. A run with a different one stops before grading anything and exits 2 with the two names, because two retrievers are two instruments and their numbers are not comparable; exit 1 is kept for a corpus that actually moved. Two adapters are included and neither adds a dependency:

```python
from trueline_gate.retrievers import from_langchain, from_llamaindex

def make_retriever():
    return from_langchain(vectorstore.as_retriever(), id_of=lambda doc: doc.metadata["id"])

def make_retriever():
    return from_llamaindex(index.as_retriever(similarity_top_k=10))
```

They cannot know your corpus ids. If your documents carry no `id` or `source` in their metadata, pass `id_of` that maps back to the ids the gate's corpus uses, or every question will look like a miss.

The baseline records the median retrieval time per question and every gate prints the ratio. It is reported, not enforced, unless you ask: `trueline gate --folder notes --latency-factor 3` fails when the median triples. The default is advisory because timing on a shared runner is noisy, and a check that flaps is worse than no check.

## What the action does with your baseline

`action.yml` is a composite action. It installs the package from its own checkout, runs the
gate, and exposes `verdict` and `exit-code`. Everything in `.trueline/config.json` is read
here, so the workflow stays three lines; the inputs below are for the cases where the
workflow does need a say.

`fetch-depth: 0` is recommended. On a pull request the action reads the baseline from
`origin/<base>` and fetches that ref itself when it is not already in the checkout, so a
shallow clone will usually still work. The recommendation is about the failure mode when
that fetch does not succeed: the action stops with exit 3 and says which ref it could not
get, rather than grading the branch against itself.

Exclusions go in the same config file, so the baseline and the gate cannot disagree about
which files are in the corpus:

```json
{
  "folder": "notes",
  "exclude": ["archive/*", "*/drafts/*"]
}
```

Matching is case-sensitive against the whole relative path. If the patterns on a run differ
from the ones the baseline was built with, the gate stops with exit code 2 and prints the
`init` command that would rebuild the baseline with the ones you asked for, even when
`fail-on-regression` is false. Two different sets of patterns index two different corpora,
and their numbers are not comparable.

`verdict` is `pass`, `fail` or `error`, and it is written even when the step fails, so you can comment on a pull request instead of only blocking it. `error` means the gate could not run, which is not a regression: `exit-code` is `2` when the tool refuses a configuration (the `--exclude` patterns differ from the ones the baseline was built with, or the run's `k` differs from the baseline's), `3` when the base ref, or its `state/baseline.json`, is not in the checkout, and the tool's own exit code for anything else. The baseline is a file, and committing it is what makes the comparison mean anything.

On a branch the checkout contains the corpus change, so a baseline the branch regenerated would compare the corpus against itself and pass, which is the tool failing in its primary use case. The baseline has to come from the branch the change is going into:

```bash
trueline gate --folder notes --baseline-ref origin/main
```

The action passes `origin/<base branch>` automatically on pull requests. When that ref is not
in the checkout at all it fails closed, with exit 3 and the ref it could not read, rather than
grading the branch against itself. When the ref is there but carries no baseline, it builds
one from that ref's corpus and says so, which is what makes a repository's first pull request
gate anything. `tests/test_pr_baseline.py` builds a real repository and asserts every one of
those paths.

The action also takes `bootstrap: false`, which turns the first-baseline behaviour into a
failure instead: the step stops with exit 3 and says the base branch has no baseline. Use it
when you want a repository that has not committed a baseline to be visibly wrong rather than
quietly bootstrapped.

## Let the agent gate itself

<!-- mcp-name: io.github.phanindrasai27/trueline (the official MCP Registry reads this line to prove the PyPI package is ours) -->

The natural user of this is a coding agent: it changes a chunker and has no way to know whether that made retrieval worse. So four of the five verbs are MCP tools, and an agent can check before it opens a pull request.

```bash
pip install '.[mcp]'     # from the clone, for the MCP server
trueline-mcp          # MCP over stdio, four tools, no model
```

Each tool shells out to the same CLI, so the MCP answer is the CLI answer; there is no second implementation to drift. Client configuration for Claude Code and Cursor, and a worked run where an agent gates a corpus, sees the failure and reads the cause, are in [docs/mcp.md](docs/mcp.md).

The server is listed in the official MCP Registry as `io.github.phanindrasai27/trueline`, and on [Glama](https://glama.ai/mcp/servers/phanindrasai27/trueline), where the tool definitions can be read and the server tried in a browser before installing anything.

The verdict also goes where the reviewer is:

```bash
trueline init --folder notes
trueline gate --folder notes --report gate.md     # a pull request comment
trueline gate --folder notes --report gate.html   # a dark page, one file, no scripts
```

Both are written from the same run as the terminal output, so they cannot disagree. [docs/ci-report.md](docs/ci-report.md) has the workflow that posts the comment and keeps the page as an artifact.

## pip install trueline installed something else

That is the other project. `trueline` on PyPI is a dormant spec-driven-development tool for Claude Code, published since July 2026, and it also ships a `trueline` command. This package is **`trueline-gate`**, so the install is by that name:

```bash
pip uninstall trueline
# then install this package with the command in the install section at the top of this page
trueline --version
```

If `trueline --version` prints a version and `trueline gate --help` lists the gate, you have the right one. If it offers to initialise a spec directory, you have the other one.

## What this is not

It is not a new retrieval method, and it is not a paper. While building it, four of the ideas it started
from turned out to be already published: a cross-encoder's bias toward older passages, the tax that
reciprocal-rank fusion pays on a corpus with one dominant arm, the difficulty of routing between
retrievers, and temporal drift in a fixed question set. What is left is a harness, an audit of what was
already known, and two negative results worth keeping: collapsing near-identical threads after ranking
does not recover recall, and a percentage threshold does not catch a change that breaks a handful of
questions.
