# The first ten minutes, before there is a baseline

Decided 28 December 2026, before building it. This is the argument, so the next person can
disagree with it.

## The arrival

Nobody comes looking for a regression gate because their retrieval works. They come because
search is bad: they cannot find a note they know exists, or an import made it worse. So the
first thing they do is the thing the README tells them to do, and this is what they get.

A 290-note export, the shape of a vault that has been imported twice: 250 dated standup notes
that share eight tag words, and ten notes copied four times each. It is reproducible:
`python -m tools.make_vault --out /tmp/vault/notes`.

```
$ trueline init --folder /tmp/vault/notes
  290 documents, 148 questions (111 dev, 37 sealed, split ...)
  arm C  recall@5 0.04   4/99 pass
  this baseline scores 0.04 on its own questions, so a gate built on it can only catch a
  fall from a pass. `trueline check --folder ...` says whether that is your retrieval or
  your notes ...

$ trueline gate --folder /tmp/vault/notes
  warning: the baseline itself scores 0.04 recall@5, so most questions already fail and the
  gate can only catch a fall from a pass.
```

Two things are wrong with that, and only one of them is about wording.

The honest message arrives **after** the gate exists. The reader has spent their first ten
minutes building a gate that cannot fail on their corpus, and only then is told it cannot.

And the advice is **wrong for this corpus**. All 95 misses are ties: more notes contain every
content word of the question than there are places in the top five, and the index finds every
one of the 290 notes from its own title and first words. The notes are near copies of each
other and every one carries the same tag line. No retriever fixes that. Dedupe and stripping
the boilerplate do. "Fix retrieval first" sends that reader to tune BM25, which is the one
thing that cannot help.

## The decision

A sixth verb, `trueline check --folder PATH`, that runs before any baseline exists and
answers two questions with two numbers about the reader's own folder.

**1. Findability.** For every document, query the index with its own title and its first
twenty words. Does the document come back in the top five? This needs no questions, no
labels and no model, and it measures the one thing a first arrival needs to know: can this
index find a note from the note's own words at all.

**2. What a gate would measure.** Questions built from the reader's own notes, the same
generator `init` uses, so the number is what a baseline would record. Then every miss is
sorted into exactly one of three causes, and the causes are the point:

| cause | test | what it means | what fixes it |
|---|---|---|---|
| tie | more than k documents contain every content word of the question | the top k is a coin flip among near copies | dedupe, strip boilerplate |
| vocabulary | the note the question was built from holds fewer than half the question's content words | no word-matching ranking can find it | a dense arm, or write the notes in the words you search with |
| ranking | the note has the words, is not in a tie, and still ranks below k | this one is the retriever | chunk long notes, or plug in your own |

Measured on four corpora, the same code, to show the two numbers separating the cases:

| corpus | documents | findable | recall@5 | tie | vocabulary | ranking | what it is |
|---|---|---|---|---|---|---|---|
| the 290-note export above | 290 | 1.00 | 0.04 | 95 | 0 | 0 | redundant notes, index fine |
| synthetic wide corpus | 4,000 | 1.00 | 0.57 | 104 | 0 | 0 | ties by construction |
| this repo's team notes | 12 | 1.00 | 1.00 | 0 | 0 | 0 | healthy, too small to gate |
| FastAPI's documentation | 163 | 1.00 | 0.93 | 1 | 2 | 1 | healthy |

The first two rows are the reason this verb exists. Both score badly. Neither is a retrieval
problem. The tool could not tell them apart from a real ranking problem, and a reader cannot
either, which is why "your retrieval is bad" and "your corpus has nothing to retrieve" have
to be different outputs and not different paragraphs.

## Why these definitions

They are not new. `tools/ceiling.py` already counts ties with exactly this rule, and
`tools/question_margin.py` already measures how much of a question's vocabulary the gold note
holds. Both are developer tools that shell out to `init` in a temporary directory, so a reader
who has not cloned the repo cannot run them. The decision is to move the definitions into the
package and give them a verb, not to invent a second definition that could drift from the
first. The thresholds are the ones those files already use: k=5 for the tie, one half for the
vocabulary share.

## The route to a baseline

The verb ends with what to do, and the answer is different per cause:

- **healthy**: `init` now, commit the baseline, add the action. Nothing to fix.
- **tie** dominates: dedupe and strip the boilerplate first, then `init`. A baseline recorded
  now holds a coin flip in most of its question set, and a coin flip cannot regress.
- **vocabulary** dominates: the notes do not use the words the questions do, so a lexical
  gate will not see them. Either install the dense extra and gate both arms, or accept that
  the gate covers the questions the notes can answer.
- **ranking** dominates: this is the case "fix retrieval first" was written for. Chunk long
  notes, or pass `--retriever` for your own index, then `init`.

And one thing the current message gets wrong even when it is right: a baseline recorded on a
weak corpus is not worthless. It is a ratchet. It catches a fall on the subset that passes,
which is exactly what someone needs while they fix retrieval, because that work is the kind
that silently breaks the three things that did work. So `check` says "gate it anyway, as a
ratchet" rather than "fix retrieval first", and names the subset size.

## Small numbers, said plainly

When the corpus yields few questions, the number is thin and the reader has to be told what
it can and cannot support. With 21 questions one question is 4.8%, so the number can say
whether search is broadly broken and cannot say whether a 5% change is real. `check` prints
that sentence whenever the question count is under 40, with the arithmetic for the corpus in
front of the reader rather than a fixed warning.

## What was rejected

- **Requiring the reader to write questions.** They do not have them. That is why they are
  here. Generating them from their own notes is the only version that costs them nothing, and
  the limitation it buys (the questions reuse the notes' vocabulary) is stated rather than
  hidden.
- **One 0 to 100 score.** No decision follows from a number that is not attached to a cause.
  The two numbers and the three causes are the smallest set that ends in an action.
- **Corpus statistics alone, with no questions.** Counting duplicates and boilerplate cannot
  say whether retrieval finds anything, which is the question the reader actually has.
- **A model to judge the answers.** It would break the keyless, offline, no-network promise
  that makes the gate runnable in CI, and the gate is the product.

## What this got wrong on the day it shipped

`check` went out on the morning of 28 December telling a reader whose corpus scored 0.04 to
"dedupe before you index, keeping the newest copy of a near-identical note, and strip the
boilerplate every note repeats". Both halves of that were wrong for the corpus it was measured
on, and it took one walk to find out.

Deleting every exact copy, all 40 of them, and re-running: recall went from 0.040 to 0.035, the
ties from 95 to 82, and the verdict did not change. Stripping every line that appears in 90% or
more of the notes removed nothing, because the shared text sits inside the sentence ("Standup
notes. Blockers: none. Notes: 118. Talked about the daily standup again. Tags: #work #standup
...") rather than on a line of its own, so a line-based tool cannot see it at all.

The reason is the number the command did not compute. That corpus holds 290 notes and **8
distinct documents**: grouped at 0.80 word overlap, they are eight clusters of 30 to 40 notes
each. There is nothing to retrieve because the same eight things are written 290 times, and the
honest sentence is "consolidate this to eight notes, or accept that a gate here measures almost
nothing". "Dedupe" was a confident diagnosis of the wrong cause, which is the exact defect this
family of tools exists to catch, found here in the tool itself.

So the verdict now carries the distinct-document count, says **consolidate** rather than dedupe
when the groups are large, and `trueline duplicates` prints the groups with paths so the work is
mechanical instead of an afternoon. `tests/test_duplicates.py` asserts the finding rather than
the fix: removing the exact copies must leave the verdict where it was, because that is what
proves the number is doing the work and the duplicate count was not.

The same statistic separates cleanly elsewhere, which is why it is worth having: FastAPI's 163
pages are 163 distinct documents, all singletons, and this repository's own team notes are 12 of
12. The command only says consolidate when the corpus is genuinely one note written many times.

### The prefilter, and what it does not buy

Grouping is a pairwise comparison, and the only pairs that can reach 0.80 overlap are those
whose word counts are within 1/0.80 of each other, so the pass sorts by length and compares
inside that window. That is exact, it is four lines, and it removes most pairs on a corpus whose
documents vary in length. It buys nothing when every document is the same length: at 4,000
documents of near-identical length the pass takes about five seconds, and a corpus that size
with that shape is one document repeated, which the distinct count then says. Minhash would be
the next step if a real corpus shows the window is not enough; it has not, so it is not here.

## Where consolidation ends

"Consolidate" was a step presented as a destination. Merging that corpus's eight groups gives
eight notes, and `check` on the result says: 8 documents, 13 questions, 7 scored, recall 0.71,
and a corpus that is thin. All true, and a reader who was told only "consolidate" then meets a
thin-corpus warning having been given two accurate sentences and an afternoon.

So the advice now carries the end of the path: consolidation leaves 8 notes, a gate needs about
40 scored questions before it can fail on a real change, this corpus yields 0.34 scored
questions per note, so roughly 118 notes is where a gate starts to mean something, and the
number to watch is the scored-question count the command already prints. `tests/test_duplicates.py`
tests that sequence rather than the sentence: consolidate the export, check it, and the output
has to say what the corpus is at the end of the path, not what to do at the start.

## The residue, and why a line diff is the wrong tool

`duplicates` lists groups, which makes finding the work mechanical and leaves the merging to the
reader. The obvious fix is a line diff inside a group, and it is wrong, measurably: in a group
of 40 notes, only two lines are shared and thirty of the forty look like they add a line,
because every line carries its own date and index number. A diff would send someone to read
thirty contributions that are all the number 118.

What works is the residue after removing the words the whole group uses. Seventeen words appear
in 90% or more of that group's notes, and each note's residue is then exactly one token, its
index number, so the honest sentence is "this group is one note and 40 numbers, keep one" and
nobody reads anything. `duplicates --residue` prints that per group, over the body of each note
rather than its title, because a different name for the same note is not a different note.

## What this cannot do

It cannot say whether an answer would be good, only whether the note surfaces. It cannot see
the dense path when no embedding backend is installed, and says so. Its questions are built
from the notes, so they measure the vocabulary the notes already use; a corpus that is all
code or all tables yields few questions and a thin number, and the small-sample block is the
honest answer rather than a bigger number. It does not fix anything: it says which of four
things is wrong and what to do about that one.

## What does not change

`init`, `run`, `gate`, `answers` and the action keep their behaviour and their exit codes, so
anyone whose corpus already works is unaffected, and the self-test keeps proving both
directions. `check` writes the same corpus cache the other verbs write and never a baseline.
