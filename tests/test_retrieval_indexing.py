import hashlib
import math


def _hash_embed(text, dim=32):
    tokens = sorted({t.strip(".,:;!?").lower() for t in text.split() if t.strip(".,:;!?")})
    vec = [0.0] * dim
    for token in tokens:
        digest = int.from_bytes(hashlib.sha256(token.encode("utf-8")).digest()[:8], "big")
        vec[digest % dim] += 1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def test_bm25_index_ranks_exact_lexical_match_first():
    from backend.app.retrieval.indexing import BM25Index

    units = [
        {"id": "e1", "text": "net mass 1.42 kg of the bracket"},
        {"id": "e2", "text": "filler unrelated text"},
        {"id": "e3", "text": "welding certification notes"},
    ]
    index = BM25Index()
    index.add(units)
    result = index.search("welding certification", top_k=2)
    assert result and result[0] == "e3"
    assert result == index.search("welding certification", top_k=2)


def test_bm25_index_empty_search_returns_empty():
    from backend.app.retrieval.indexing import BM25Index

    index = BM25Index()
    assert index.search("anything", top_k=5) == []


def test_vector_index_upsert_search_and_metadata_filter(tmp_path):
    from backend.app.retrieval.indexing import VectorIndex

    index = VectorIndex(persist_dir=str(tmp_path / "chroma"), embedder=_hash_embed)
    index.add(
        [
            {"id": "e1", "text": "net mass 1.42 kg", "metadata": {"product_id": 1}},
            {"id": "e2", "text": "bracket adjustment jig", "metadata": {"product_id": 2}},
        ]
    )
    unfiltered = index.search("net mass", top_k=5)
    assert "e1" in unfiltered
    filtered = index.search("net mass", filters={"product_id": 1}, top_k=5)
    assert "e1" in filtered
    assert "e2" not in filtered


def test_vector_index_tenant_views_are_separate_collections(tmp_path):
    """A tenant view never reads another tenant's collection (D-077)."""
    from backend.app.retrieval.indexing import VectorIndex

    shared = VectorIndex(
        persist_dir=str(tmp_path / "chroma"), embedder=_hash_embed
    )
    shared.for_tenant(1).add(
        [{"id": "e1", "text": "net mass 1.42 kg", "metadata": {"product_id": 1}}]
    )
    shared.for_tenant(2).add(
        [{"id": "e2", "text": "bracket adjustment jig", "metadata": {"product_id": 2}}]
    )

    # Chroma answers with the nearest rows in *its* collection, so the test is
    # about membership, not relevance: neither tenant can ever see the other's id.
    tenant_one = shared.for_tenant(1).search("net mass", top_k=5)
    tenant_two = shared.for_tenant(2).search("net mass", top_k=5)
    assert tenant_one == ["e1"]
    assert "e1" not in tenant_two and "e2" in tenant_two
    # The unscoped demo collection is untouched by tenant writes.
    assert shared.search("net mass", top_k=5) == []


def test_vector_index_persists_across_instances(tmp_path):
    from backend.app.retrieval.indexing import VectorIndex

    persist = str(tmp_path / "chroma")
    first = VectorIndex(persist_dir=persist, embedder=_hash_embed)
    first.add([{"id": "e1", "text": "net mass 1.42 kg", "metadata": {"product_id": 1}}])
    reopened = VectorIndex(persist_dir=persist, embedder=_hash_embed)
    assert "e1" in reopened.search("net mass", top_k=5)
