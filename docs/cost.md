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

## The cost axis cannot separate two runs at this size

Measured on the machine described in `docs/benchmarks.md` (1 vCPU, Xeon 8375C, 2 GB RAM,
Python 3.10.12), on this repository's demo corpora: `trueline gate` over the 110-document
corpus took 18.9 ms of wall time and 4.8 ms of scoring, and the baseline `trueline init` took
203.0 ms. Both bill one runner minute.

That is the finding, and it is a fact about the scale rather than about this implementation.
The billed unit is 60 seconds and the work is milliseconds, so the denominator is quantised to
something roughly two hundred times larger than the thing being measured. The per-dollar
ratios that come out, 4,166 and 3,166 questions per dollar, are both printed with
`informative: false`, because a number like that is a measurement of GitHub's rounding.

The number a reader needs is where that stops being true. At 4,000 documents a gate is about
2 s on this machine; at 50,000 it is 34.5 s (`docs/benchmarks.md`, same machine). Extrapolating
that curve, a gate fills a billed minute somewhere around 85,000 documents. That figure is the
one number in this note that is not measured, and it is labelled as such: it is an
extrapolation between two measured points, not a run. Below it, a per-dollar comparison
between two configurations is arithmetic on a unit neither of them reached.

## The cost that scales is attention

If dollars cannot discriminate at any realistic size for a tool that makes no metered call,
the axis that separates two configurations is the time a person spends on the result. So
`review_minutes` is the first ratio this record prints, not the third of five, and its
provenance gets the same treatment as the tokens:

- estimated, always, with the reason kept beside it. `--review-minutes 12` records that the
  operator said twelve, not that twelve was measured: review minutes are a fact about what a
  person typed, not a fact about how long anything took, and nobody can check a person's clock.
  `--estimate-review-minutes` with `--estimate-because` does the same with the operator's own
  reason;
- absent otherwise, with the reason printed and the ratio left out rather than set to zero.

A count that describes the run may trace to the record, and a count that describes the world must
trace outside it. Review minutes are neither, which is why they are not marked counted: a reader
who saw a counted twelve would believe the twelve was measured, and nothing measured it. The
vocabulary has a word for exactly this case and it is `estimated`.

So the ratio that leads is the one axis where a human is the instrument, and that is exactly why
it leads: the axis that cannot be automated is the one that decides, and the rung's job is to make
that visible rather than bury it under a dollar figure that measures GitHub's rounding. The
record says which of its ratios are counted and which are not in three keys near the top,
`ratios_counted`, `ratios_estimated` and `ratios_not_measured`, so a reader deciding whether to
trust the page sees it in one glance.

Which makes this rung's honest headline a strange sentence: **its leading number is an estimate,
and the counted numbers it carries are the ones that turned out not to discriminate.** The dollars
axis is counted when a price row could have priced the run and the table holds the runner, and it
is estimated or not measured otherwise; the review axis is always a person's report and therefore
always estimated, because a person's time is a fact about what somebody typed rather than about how
long anything took.

That last case is the common one, and it is deliberate. A rung whose honest centre is a
number only a human can supply is more useful than one that multiplies a count by a price and
calls the product a measurement.

## A ratio under a cent is arithmetic, not a result

The rule is mechanical: a per-unit figure carries `informative: true` or `false`, and below a
cent it is printed with `informative: false` and the reason. The number stays on the page
because a reader may want to divide it themselves; what it loses is the status of a result.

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

The paired test the comparison reuses is McNemar's exact test, whose null is a coin per flip
under a corpus change. Comparing two retrievers over one corpus is a related claim and not the
same one; the comparison reports the p-value and does not claim the corpus-change reading.

Two records are only compared when they measured the same question set. If the split digests
differ, the comparison refuses (C7): different questions are different measurements, and
dividing one quality by another's cost is the arithmetic-dressed-as-evaluation mistake with
extra steps. A comparison also says when fewer than five questions flipped one way, because
on a set that small the paired test cannot separate a real change from a coin.

## A sampled run says so

`gate --sample N` scores a subset of the dev questions for time. A sampled run priced as if it
had scored everything is wrong in the flattering direction: the quality side shrinks and
nothing on the record says why. So the gate record carries `sampled`, and `trueline cost`
repeats it beside the quality and beside every ratio that rests on it.

## The record is emitted in basis's schema

`basis` is the family's format standard: a stranger can implement it from `SPEC.md` alone, which
is the whole argument for having one. So the emitter conforms rather than asking every reader to
translate. `trueline cost` writes `basis/cost/1` by default; `--format trueline` writes
`trueline-cost/1`, the schema the numbers in this note were computed with, and keeps a reader for
it so those numbers stay reproducible after the change.

Four things make the translation honest rather than a near neighbour of the schema:

- **`not_measured` is a first-class provenance**, with a `why`, never a null and never a zero. It
  is the honest answer for most of a keyless run.
- **Every counted quantity names the field that carries it.** `wall_ms` and `metered_calls` trace
  to the run record the basis record embeds under `source_record`, and the derived quantities
  trace to the trueline record embedded under `trueline`. A reader can dig for the number instead
  of trusting the label, which is the difference between a count and a constant with a label on
  it.
- **The price rows travel with the record**, each dated and sourced, and the record says the day
  it priced the run. A row read after the run makes the dollars an estimate with the reason
  attached, which is the mirror rule above, now checked from the outside.
- **The ratios name their inputs**, so a guard can see which side made a ratio estimated.

One choice worth stating because it is not obvious: in the basis record, `quality.value` is the
count of dev questions passing, not the recall rate, and `quality.of` is the denominator beside
it. A count with its denominator is more honest than a rate, because a rate hides n and a reader
cannot tell 25 of 27 from 250 of 270. The rate travels beside both as `quality.rate`.

That choice has a consequence, and it is printed with the ratio rather than left to be
discovered: a per-dollar figure computed from a count only compares runs that scored the same
number of questions. Two runs of different sizes produce two numbers that look comparable and are
not, which is exactly the trap this rung exists to expose, so the record carries the caveat in
`per_dollar.comparable_only_with` in the same breath as the number.

And the sentence this section exists for: this is the first cost record in the family with **no
person in the middle**. trueline emits basis's schema, basis's guard reads it, and the figure a
stranger gets is the figure the emitter produced.

The guard in `basis/cost.py` reports zero problems on this emitter's output for the four cases
that matter: a counted record, a record whose price row postdates the run, a record with counted
review minutes, and a record with an estimated review minute.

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
- **A price read after the run.** A row whose `checked_on` is later than the record's own date
  prices dollars as an estimate for that run, whatever the row's age: nobody could have known
  that price when the run happened. The fixture baseline in this repository runs on 2026-12-18
  and the price rows were read on 2026-12-28, so its dollars are an estimate for that reason
  and say so.
- **Prices after the day they were checked.** A row older than 90 days turns dollars into an
  estimate and names the row. That is a mitigation, not a check: a price that changed
  yesterday is still printed as counted today, because nothing here fetches the pricing page.
- **Whether the quality number is stable.** `passed` is a point count over the ranked
  questions, so on the demo corpus one flipped question is 3.7% of the score and no interval
  travels with it. The denominator is printed; the interval is not computed.

## The price table

A row read after the run is an estimate for that run, which is the mirror of the staleness
rule and the case a reader will not notice: ten days is small, and a dollar figure that could
not have been known at the time is still a dollar figure a reader will trust. A record is
priced against its own date, not against today: a record is a claim about a run
and a run has a date. `--priced-on` overrides that when the question you are asking is "is
this price current now", which is a different question and now has a different flag value
rather than sharing one default.

`trueline_gate/prices.json` holds one row per thing a run can consume. A row has a `sku`, a
unit, a price, the page it was read from, the day it was read, and a `falsifier`: the
observation that would make the row wrong. `trueline cost --prices PATH` reads a table of
your own, which is the supported way to price a runner this table does not know.

Adding a row is a pull request with the page you read it from and the day you read it. A row
without a source, a date, or a falsifier is a configuration error and the command refuses to
run, because a price that cannot be checked is a guess wearing a currency symbol.
