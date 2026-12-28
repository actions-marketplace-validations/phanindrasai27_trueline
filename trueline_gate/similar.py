"""Which documents in a corpus are the same document, or near enough to be a tie.

A corpus that says the same thing 290 times has nothing to retrieve, and no ranking fixes it.
The cheap measurement of that is grouping documents whose word sets overlap by at least
`threshold` (Jaccard), because two documents at 0.8 are, for retrieval, the same document.

The prefilter is a length window rather than minhash. For Jaccard >= t, the smaller set has to
be at least t times the larger, so a pair whose sizes are further apart than 1/t cannot match
and is never compared. That is exact, it is four lines, and it removes most pairs on a corpus
whose documents vary in length. It does nothing when every document is the same length, which
is why the cost is stated rather than hidden: at 4,000 documents of near-identical length the
pass takes about five seconds, and a corpus that size with that shape is one document repeated.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from .bm25 import tokenize

THRESHOLD = 0.8


def word_set(doc: dict) -> set[str]:
    return set(tokenize(f"{doc['title']} {doc['text']}"))


def exact_groups(docs: list[dict]) -> list[list[str]]:
    """Documents whose text is byte-for-byte the same, ignoring leading and trailing space."""
    groups: dict[str, list[str]] = {}
    for d in docs:
        key = hashlib.sha1(d["text"].strip().encode("utf-8")).hexdigest()
        groups.setdefault(key, []).append(d["path"])
    # the first path in a group is the one to keep: the shortest, which is the original rather
    # than a copy of it, and then alphabetically so the answer does not move between runs
    return sorted((sorted(v, key=lambda p: (len(p), p)) for v in groups.values() if len(v) > 1),
                  key=lambda g: -len(g))


def report(folder: str, state=None, exclude=(), threshold: float = THRESHOLD) -> dict:
    """Everything the `duplicates` verb prints: exact groups, then near-duplicate groups."""
    from . import regress
    snap = regress.snapshot(folder, Path(state) if state else regress.STATE, exclude=exclude)
    docs = snap["docs"]
    path_of = {d["id"]: d["path"] for d in docs}
    near = clusters(docs, threshold)
    return {
        "folder": snap["folder"], "documents": len(docs),
        "distinct": len(near), "threshold": threshold,
        "distinct_texts": len({hashlib.sha1(d["text"].strip().encode()).hexdigest() for d in docs}),
        "exact": exact_groups(docs),
        "near": [sorted(path_of[i] for i in group) for group in near if len(group) > 1],
        "near_largest": [len(g) for g in near[:3]],
        "digest": snap["digest"],
    }


def clusters(docs: list[dict], threshold: float = THRESHOLD) -> list[list[str]]:
    """Groups of document ids that overlap by at least `threshold`, largest group first.

    Documents with no words at all are left out: an empty note is not a duplicate of another
    empty note in any sense that matters to retrieval, and grouping them would say it was.
    """
    items = [(d["id"], word_set(d)) for d in docs]
    items = [(i, s) for i, s in items if s]
    order = sorted(range(len(items)), key=lambda i: len(items[i][1]))
    sizes = [len(items[i][1]) for i in order]
    parent = list(range(len(items)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a_pos, i in enumerate(order):
        a = items[i][1]
        la = sizes[a_pos]
        j_pos = a_pos + 1
        # the window: a partner smaller than la * t cannot reach the threshold
        while j_pos < len(order) and sizes[j_pos] <= la / threshold:
            j = order[j_pos]
            b = items[j][1]
            inter = len(a & b)
            if inter and inter / (la + len(b) - inter) >= threshold:
                ra, rb = find(i), find(j)
                if ra != rb:
                    parent[rb] = ra
            j_pos += 1

    groups: dict[int, list[str]] = {}
    for pos, i in enumerate(range(len(items))):
        groups.setdefault(find(i), []).append(items[i][0])
    return sorted((sorted(v) for v in groups.values()), key=lambda g: -len(g))
