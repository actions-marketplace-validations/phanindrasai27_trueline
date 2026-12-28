# What a run cost, and what quality that bought

The question behind this note is the second rung of an evaluation ladder: can a cheaper
model do the same job? It has two halves, and the tool already answers one of them. `gate`
says how good a run was: recall@k over the dev questions, the number that passed, the paired
test over the questions that changed state. It says nothing about what that quality cost, so
a reader cannot tell a cheap improvement from an expensive one, and cannot ask whether a
cheaper arm would have done the same job for less.

`trueline cost` adds the second half. It reads a run that already happened, prices it, and
puts cost and quality side by side. It runs nothing, needs no key, and its output is
re-checkable by re-running the command the record came from.

## A cost is a claim, and the same rules apply

A number about money has the same shape as a number about quality: it can be true of what
was measured while saying something wider. Three ways that happens here, and each one is a
rule in `trueline_gate/cost.py`:

1. **A guessed number under a measured one.** A ratio of a measured quality to an estimated
   cost is a guess with a decimal point. So every quantity carries how it is known, and a
   ratio is counted only when every input under it is counted (C1).
2. **A zero standing in for an unknown.** A run that made no model call costs zero tokens,
   and that is a fact worth printing. A record that never captured tokens also prints zero
   if you are careless, and that is a lie. So absent is `not_measured`, never `0` (C2).
3. **A price with no date.** Prices come from outside the repository and change without
   telling anyone. A price row carries the day it was checked, the page it was read from,
   and the observation that would make it wrong. A row the table does not hold is not
   guessed; the quantity becomes `not_measured` and names the missing row (C3, C4).

## Four quantities, three states

| quantity | how it is known | why |
|---|---|---|
| tokens | counted | the record names the metered model calls it made; the lexical path makes none |
| dollars | counted | a counted quantity times a dated price row, with the row named |
| latency | counted | seconds of this machine, and the record names the machine |
| review minutes | not measured, unless a person records them | no run can know how long someone spent reading the verdict |

Each quantity is `counted`, `estimated`, or `not_measured`. The third state is the one that
keeps the other two honest: it is the difference between "this was free" and "nobody
counted". A gap is named in the record's `not_measured` list rather than dropped, because a
report that silently omits the quantity nobody captured reads as a report where it was zero.

`review_minutes` is the interesting case. It is the only cost that scales with how often a
gate fails, and it is the one a machine cannot see. Pass `--review-minutes N` and the record
treats it as counted, because a person recorded it. Pass `--estimate-review-minutes N` with
`--estimate-because "..."` and the record marks it estimated and keeps the reason. Pass
neither and the record says it was not measured, and the per-review-minute ratio does not
appear at all.

## Quality comes from the grader

The quality side is read from the record the gate already produced: `recall@k`, the number of
dev questions that pass, and the paired test. This module computes no score of its own,
because a second score is a second thing to argue with, and the point of the family is that
there is one.

What it does compute is arithmetic on the grader's own numbers, and it says so. `passed`
times `k`-style derivations are not invented rates; `recall@k` is `passed / n` by
construction, and a record that carries only the rate is read as the rate.

A quality over zero questions is not a quality. If the record has no dev questions, the
record's verdict is `unproven` and no ratio is emitted from it (C5), which is the same rule
`basis` applies to a rate over nothing.

## A ratio under a cent is arithmetic, not a result

Measured on the machine described in `docs/benchmarks.md` (1 vCPU, Xeon 8375C, 2 GB RAM,
Python 3.10.12), on this repository's demo corpora: `trueline gate` over the 110-document
corpus took 18.9 ms of wall time and 4.8 ms of scoring, and 19 of the 27 ranked dev questions
passed.

Billed by the minute, as a hosted CI runner bills, that is one minute: $0.006 on a standard
two-core Linux runner (price read 2026-12-28), and $0 on a public repository. Divide the 19
passing questions by $0.006 and you get 3,166 questions per dollar, a number with a decimal
point and no meaning, because the denominator is smaller than the smallest bill anyone can
pay. The same gate on a laptop costs nothing metered and still takes the same 19 ms.

So a per-unit figure carries `informative: true` or `false`. Below a cent the number is
printed with `informative: false` and the reason, rather than presented as a result. The cost
that actually scales for a tool like this is the minute a person spends when it fails, and
that is why `review_minutes` is in the record at all.

## What the two records here say

The baseline run (`trueline init`, 61 documents, 203.0 ms of wall time, 3.3 ms of scoring,
25 of 27 ranked questions passing) and the gate run above cost the same one billed minute and
differ by 0.23 in recall@5. On a hosted runner the cost side cannot see the difference: the
billing unit is the minute and both runs fit inside one. That is the honest answer to "can a
cheaper arm do the same job" for the keyless path: the arms do not differ in metered money,
they differ in seconds and in attention, and those are the two axes the record carries
separately.

Comparing the two as if they were the same measurement is refused, and the refusal is the
feature. They were scored over different question sets (61 documents and 110 documents build
different questions), so one quality divided by the other's cost would be arithmetic dressed
as evaluation. The gate already owns that comparison, and it owns it with the paired test.

## One run is one run

A cost is a property of a run, not of a tool. The record therefore names the run it priced:
the command and its exit code, the corpus digest, the baseline's creation time and digest,
the dev and sealed question counts, `k`, the arm and retriever, and the machine (python,
platform, CPU count). A cost quoted without those is a cost of nothing in particular, and it
will be quoted as a property of the tool the first time someone repeats it.

Latency deserves its own sentence. It is counted, and it is as much a property of the
machine as of the code: the same gate takes 0.5 s on a laptop and 9.4 s cold on 50,000
documents on a small VM (`docs/benchmarks.md`). The record says which machine, and a
comparison between two records from different machines says so in the comparison's own
`cannot_see`.

## The comparison is the actual output

The rung's question is comparative: can a cheaper arm do the same job? So `trueline cost`
takes a second record, `--against`, and answers with three things side by side:

- the cost delta on each axis (dollars, scoring seconds, review minutes),
- the quality delta from the graders (recall@k, questions passing),
- the questions that flipped, by id, in both directions, with the paired test's p over them.

The last one is the part a table of averages cannot give you: an arm that is 11 times slower
and 0.03 better has bought three named questions, and a reader can go and read those three.

Two records are only compared when they measured the same question set. If the split digests
differ, the comparison refuses (C7): different questions are different measurements, and
dividing one quality by another's cost is the arithmetic-dressed-as-evaluation mistake with
extra steps. A comparison also says when fewer than five questions flipped one way, because
on a set that small the paired test cannot separate a real change from a coin.

## What this cannot see

- **The price of the machine you already own.** A local run is priced at zero metered
  dollars because no service is metered, not because the machine is free. The row says so.
- **The cost of the corpus.** Ingest, parsing and indexing are counted as part of wall time
  and nothing else. What it cost to write the notes is not in any record.
- **The cost of a wrong verdict.** A gate that passes a regression costs more than any run
  in this table, and no record in this repository can price it.
- **Anything the record did not capture.** An older record has no wall time and no
  metered-call count; both are `not_measured` and the record says which version records
  them.
- **Prices after the day they were checked.** A row older than 90 days turns dollars into an
  estimate and names the row. The table is not a subscription; re-check it.

## The price table

`trueline_gate/prices.json` holds one row per thing a run can consume. A row has a `sku`, a
unit, a price, the page it was read from, the day it was read, and a `falsifier`: the
observation that would make the row wrong. `trueline cost --prices PATH` reads a table of
your own, which is the supported way to price a runner this table does not know.

Adding a row is a pull request with the page you read it from and the day you read it. A row
without a source, a date, or a falsifier is a configuration error and the command refuses to
run, because a price that cannot be checked is a guess wearing a currency symbol.
