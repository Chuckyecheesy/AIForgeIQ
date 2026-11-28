import pytest


def _units():
    q = "typical recycled content percentage of the aluminium billet"
    a = {
        "id": "a",
        "locator_type": "page",
        "text": "catalogue content percentage appendix revisions and notes",
        "embedding": [0.0, 1.0, 0.0, 0.0],
    }
    b = {
        "id": "b",
        "locator_type": "page",
        "text": "share of secondary metal melted into each supplier lot",
        "embedding": [1.0, 0.0, 0.0, 0.0],
    }
    fillers = [
        {"id": "f%d" % i, "locator_type": "page", "text": "filler text %d" % i, "embedding": [0.0, 0.0, 1.0, 0.0]}
        for i in range(4)
    ]
    return q, a, b, fillers


def test_standard_reranker_deterministic():
    from backend.app.retrieval.rerank import StandardReranker

    units = [
        {"id": "u1", "locator_type": "page", "text": "net mass 1.42 kg", "embedding": [1.0, 0.0]},
        {"id": "u2", "locator_type": "page", "text": "filler unrelated text", "embedding": [0.0, 1.0]},
    ]
    query = "net mass of the bracket"
    qemb = [1.0, 0.0]
    first = [(u["id"], u["score"]) for u in StandardReranker().rerank(query, units, query_embedding=qemb)]
    second = [(u["id"], u["score"]) for u in StandardReranker().rerank(query, units, query_embedding=qemb)]
    assert first == second
    reversed_first = [(u["id"], u["score"]) for u in StandardReranker().rerank(query, list(reversed(units)), query_embedding=qemb)]
    assert reversed_first == first


def test_fusion_vs_rerank_separation():
    from backend.app.retrieval.fusion import rrf_fuse
    from backend.app.retrieval.rerank import StandardReranker

    query, a, b, fillers = _units()
    bm25_ranking = [a["id"], fillers[0]["id"], fillers[1]["id"], fillers[2]["id"], b["id"]]
    vector_ranking = [b["id"], fillers[0]["id"], fillers[1]["id"], a["id"], fillers[2]["id"]]
    fused = rrf_fuse([bm25_ranking, vector_ranking])
    assert fused.index(a["id"]) < fused.index(b["id"])

    units = [a, b] + fillers
    reranked = StandardReranker().rerank(query, units, query_embedding=[1.0, 0.0, 0.0, 0.0])
    reranked_ids = [u["id"] for u in reranked]
    assert reranked_ids.index(b["id"]) < reranked_ids.index(a["id"])


def test_standard_reranker_returns_scored_units_in_relevance_order():
    from backend.app.retrieval.rerank import StandardReranker

    units = [
        {"id": "u1", "locator_type": "page", "text": "net mass 1.42 kg", "embedding": [1.0, 0.0]},
        {"id": "u2", "locator_type": "page", "text": "filler unrelated text", "embedding": [0.0, 1.0]},
    ]
    result = StandardReranker().rerank("net mass of the bracket", units, query_embedding=[1.0, 0.0])
    assert all("score" in u and isinstance(u["score"], (int, float)) for u in result)
    assert [u["id"] for u in result] == sorted(result, key=lambda u: -u["score"]) and [u["id"] for u in result] == [u["id"] for u in sorted(result, key=lambda u: -u["score"])]
    assert result[0]["id"] == "u1"
