"""Reciprocal Rank Fusion (RRF) for Standard RAG candidate pool assembly.

RRF fuses existing rankings without producing its own scores; it is
deliberately score-free so it tolerates incomparable BM25 / cosine scales.

score(doc) = sum over rankings of 1 / (k + rank_of_doc_in_ranking)
where rank is 0-based. Documents absent from a ranking contribute 0.
Returns the union of all candidates, sorted by descending score. Near-tied
scores (rounded to 6 decimals) are broken by the lowest worst-rank across
rankings, then by first-seen insertion order, for full determinism.
"""

from __future__ import annotations


def rrf_fuse(rankings: list[list[str]], k: int = 60) -> list[str]:
    scores: dict[str, float] = {}
    worst_rank: dict[str, int] = {}
    first_seen: dict[str, int] = {}
    counter = 0
    for ranking in rankings:
        for rank, doc_id in enumerate(ranking):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + rank)
            if doc_id not in worst_rank:
                worst_rank[doc_id] = rank
                first_seen[doc_id] = counter
                counter += 1
            else:
                worst_rank[doc_id] = max(worst_rank[doc_id], rank)

    def sort_key(doc_id: str):
        return (-round(scores[doc_id], 6), worst_rank[doc_id], first_seen[doc_id])

    return sorted(scores, key=sort_key)
