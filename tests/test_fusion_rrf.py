import pytest


def test_rrf_fusion_known_order():
    from backend.app.retrieval.fusion import rrf_fuse

    rankings = [["a", "b"], ["b", "c", "d"]]
    assert rrf_fuse(rankings) == ["b", "a", "c", "d"]


def test_rrf_fusion_unites_candidates_from_both_lists():
    from backend.app.retrieval.fusion import rrf_fuse

    fused = rrf_fuse([["a"], ["b"]])
    assert "a" in fused and "b" in fused
    assert fused[0] == "a"


def test_rrf_fusion_respects_k_parameter_reciprocal_formula():
    from backend.app.retrieval.fusion import rrf_fuse

    rankings = [["x", "y", "f", "g", "h"], ["z", "w", "y", "x", "q"]]
    assert rrf_fuse(rankings, k=60)[0:2] == ["x", "y"]
    assert rrf_fuse(rankings, k=1000)[0:2] == ["y", "x"]


def test_rrf_fusion_of_empty_rankings_returns_empty():
    from backend.app.retrieval.fusion import rrf_fuse

    assert rrf_fuse([[], []]) == []
    assert rrf_fuse([]) == []
