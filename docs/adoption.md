# Adopting this on a repository that is not ours

Written 27 December 2026, while adopting the action on FastAPI's own documentation.

The point of the exercise: a gate that only works on its author's demo corpus is a
demonstration. What makes it a tool is somebody else's repository, somebody else's history,
and a person who has never read the paper. So this page is the record of doing that, in the
order it happened, including the parts that were awkward and what was changed because of
them.

The repository: `fastapi/fastapi` at `0ec24097`, 8,263 commits, and `docs/en/docs` as the
corpus. 163 documents, real history, a tree that changes every week. Nothing in it was built
for this tool.

## What the first baseline cost

```
$ trueline init --folder docs/en/docs
  163 documents, 126 questions (100 dev, 26 sealed, split bd5fed0fdd11)
  arm C  recall@5 0.93   53/57 pass
```

13.7 s wall, and a state directory of 1.8 MB. Of that, 1.7 MB was a copy of the corpus that
`gate` rewrites from the folder on every run: a cache, committed for nothing. That was the
first thing to change. `init` now writes a `.gitignore` into the state directory, so
`git add .trueline` stages 110 KB: the baseline, the question set, and the config.

Every later gate on the same tree: 0.5 s.

## What a contributor's change does

Nine changes, made on copies of that tree, gated against the baseline above. This is the
part the README could not have told us.

| change | what the gate said | exit |
|---|---|---|
| nothing | no question changed state | 0 |
| every page moved one directory deeper | digest identical, nothing moved | 0 |
| seven near-identical pages added | nothing moved | 0 |
| one page renamed | `1 document(s) were renamed rather than removed`, nothing moved | 0 |
| one page deleted | 2 counting questions flipped, p=0.250, warning | 0 |
| one page rewritten | 2 counting questions flipped, p=0.250, warning | 0 |
| six pages rewritten, each the source of a dev question | recall 0.93 to 0.82, 13 of 100 dev questions regressed, p=0.000 | 1 |
| the baseline committed without its corpus snapshot | gates normally; the snapshot is a cache | 0 |
| `--exclude` patterns that differ from the baseline's | refused, and the message names the `init` command that fixes it | 2 |

Two things stand out, and both are about sensitivity rather than correctness.

**One page is below the resolution of the guard.** The paired test needs five one-way flips
before it can fail anything, which is what keeps it quiet on noise. On this corpus no page
sources more than one dev question, so no single page can ever produce five. A rewritten
page is a warning that names the question, not a failed build. That is the documented
blind spot, met on a real corpus for the first time, and it is the wrong default for a
documentation tree where every page matters. Hence `--strict`, which fails on any question
that regresses and says in the verdict that the statistics disagree with it rather than
pretending they agree.

**The commonest change had no name.** Six rewritten pages produced `unclear` for six of the
thirteen regressions, because the note was still in the corpus under the same path and the
mechanism table had no entry for "the text the question was built out of has changed". It
does now: `note rewritten`, with the fix being either re-baseline or restore the text. A
cause named `unclear` is honest, and it is also the least useful line in a build log.

## What was awkward, and what changed

**The first pull request had nowhere to stand.** A repository that has never committed a
baseline has none on its base branch, so the first pull request anyone opens stops with exit
3 and an instruction to go and make one. That is a dead end at the exact moment the tool is
supposed to prove itself. The action now builds the baseline from the base branch's own
corpus when it finds none, grades the branch against it, and says so. The cost is the `init`
above, per run, which is the honest reason to commit the baseline afterwards. `bootstrap:
false` keeps the old fail-closed behaviour.

**The settings were in the workflow.** The folder to index, the exclusions, the tolerance:
all of them were YAML inputs, which meant the definition of the corpus lived in a file that
has nothing to do with the corpus, and every repository that copied the snippet could drift
from the baseline it was comparing against. They now live in `.trueline/config.json`,
committed with the baseline and read by both the CLI and the action, so the workflow is
three lines. A flag still wins over the file. A key this version does not read is an error
that lists the keys it does read, because a typo that is silently ignored is worse than one
that is missing.

**Every refusal now names the command that fixes it.** The exclude mismatch prints the
`init --force` invocation with the patterns you asked for. The `k` mismatch names the flag
that works. A missing baseline says what writes one and what CI does instead. A missing
folder says where the config file goes.

## What this adoption does not prove

Nobody at FastAPI asked for this, and no pull request was opened against their repository:
the changes above were made on copies of their tree, which is enough to test the tool and
not enough to claim a maintainer adopted it. A real stranger's five minutes were simulated
by reading the README in order and fixing what stopped us, not by watching someone else do
it. Both are worth saying out loud, because "adopted by a team" is a stronger claim than
"works on a team's corpus", and only the second one was measured here.
