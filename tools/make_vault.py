"""The shape of a real arrival: a notes export that has been imported twice.

Every other corpus in this repository was built to make one point. This one is built to look
like the folder a reader actually points the tool at, and it is the corpus behind the numbers
in docs/first-look.md: 250 dated standup notes that all carry the same eight tag words, and
ten of them copied four times each, which is what a second import leaves behind.

    python -m tools.make_vault --out /tmp/vault/notes
    trueline check --folder /tmp/vault/notes

Deterministic: no randomness, no clock, the same bytes every run, so the numbers in the docs
can be re-derived instead of trusted.
"""
from __future__ import annotations

import argparse
from pathlib import Path

TAG = "Tags: #work #standup #daily #team #notes #update #sync #planning\n"
TEMPLATE = "Standup notes. Blockers: none. Notes: {n}. Talked about {topic} again. "
TOPICS = ["the dashboard migration", "the pricing page copy", "the retry policy", "vendor review",
          "the hiring loop", "the search index", "the on-call rota", "the release checklist"]


def build(out: Path, notes: int = 250, copies: int = 4) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for i in range(notes):
        day = f"2026-{1 + i // 28:02d}-{1 + i % 28:02d}"
        body = TEMPLATE.format(n=i, topic=TOPICS[i % len(TOPICS)]) + TAG
        (out / f"{day} standup.md").write_text(body, encoding="utf-8")
    # the second import: ten notes, copied again each time it ran
    for i, src in enumerate(sorted(out.glob("*.md"))[:10]):
        for copy in range(copies):
            (out / f"{src.stem} (copy {copy + 1}).md").write_text(
                src.read_text(encoding="utf-8"), encoding="utf-8")
    files = sorted(out.glob("*.md"))
    return {"out": str(out), "documents": len(files),
            "unique_texts": len({p.read_text(encoding="utf-8") for p in files})}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", required=True, help="where to write the notes")
    ap.add_argument("--notes", type=int, default=250, help="how many dated notes to write")
    ap.add_argument("--copies", type=int, default=4, help="how many copies of each of the first ten")
    a = ap.parse_args()
    summary = build(Path(a.out), a.notes, a.copies)
    print(f"{summary['documents']} notes in {summary['out']}, "
          f"{summary['documents'] - summary['unique_texts']} of them duplicates")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
