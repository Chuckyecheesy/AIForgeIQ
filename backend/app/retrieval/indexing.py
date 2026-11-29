"""Candidate indexes for Standard RAG retrieval.

BM25Index — lexical (rank-bm25) over evidence unit text; supports incremental
adds (each add rebuilds the BM25 statistics over the accumulated corpus).

VectorIndex — dense embeddings in persistent Chroma with metadata filters.
NullVectorIndex — the same surface with no candidates behind it, for a
deployment that ships without Chroma at all (V1.0 Lambda, D-088).

All of them expose add(units) / search(query, top_k=..., filters=...) -> list[str]
of unit ids. The embedder is injectable (defaults to a deterministic hash
embedding) so retrieval works fully offline without sentence-transformers.
``chromadb`` is imported inside ``VectorIndex.__init__`` rather than at module
scope, so a BM25-only deployment does not need the package installed.
"""

from __future__ import annotations

import math
import os
import re
from typing import Any

from rank_bm25 import BM25Okapi

_TOKEN_RE = re.compile(r"[^a-z0-9]+")

_METADATA_TYPES = (str, int, float, bool)


def _tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN_RE.split((text or "").lower()) if t]


def _hash_embed(text: str, dim: int = 32) -> list[float]:
    import hashlib

    vec = [0.0] * dim
    for token in _tokenize(text):
        digest = int.from_bytes(
            hashlib.sha256(token.encode("utf-8")).digest()[:8], "big"
        )
        vec[digest % dim] += 1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


class BM25Index:
    def __init__(self) -> None:
        self._bm25: BM25Okapi | None = None
        self._ids: list[str] = []
        self._texts: list[str] = []
        self._known: set[str] = set()

    def add(self, units: list[dict]) -> None:
        """Append units to the index (already-known ids are ignored)."""
        added = False
        for unit in units or []:
            unit_id = str(unit.get("id", ""))
            if not unit_id or unit_id in self._known:
                continue
            self._known.add(unit_id)
            self._ids.append(unit_id)
            self._texts.append(unit.get("text", "") or "")
            added = True
        if not added:
            return
        self._bm25 = BM25Okapi([_tokenize(t) for t in self._texts])

    def search(self, query: str, top_k: int | None = 10) -> list[str]:
        if self._bm25 is None or not self._ids:
            return []
        scores = self._bm25.get_scores(_tokenize(query))
        ranked = sorted(
            zip(self._ids, scores), key=lambda item: (-item[1], item[0])
        )
        if top_k is not None:
            ranked = ranked[:top_k]
        return [doc_id for doc_id, _ in ranked]


class VectorIndex:
    def __init__(
        self,
        persist_dir: str,
        embedder: Any | None = None,
        collection_name: str = "evidence_units",
    ) -> None:
        self.persist_dir = persist_dir
        self.embedder = embedder or _hash_embed
        # Imported here rather than at module scope: a BM25-only deployment
        # (VECTOR_INDEX=off, D-088) runs without the package installed at all,
        # which is what keeps the Lambda zip under its size limit.
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        os.makedirs(persist_dir, exist_ok=True)
        self._client = chromadb.PersistentClient(
            path=persist_dir,
            settings=ChromaSettings(anonymized_telemetry=False),
        )
        self.collection_name = collection_name
        self._collection = self._client.get_or_create_collection(
            name=collection_name, metadata={"hnsw:space": "cosine"}
        )
        # One collection per tenant (D-076): a scoped query never reads, ranks or
        # even opens another manufacturer's vectors, so isolation does not rest
        # on a metadata filter that a later code path could forget to apply.
        self._tenant_views: dict[int, VectorIndex] = {}
        # Tenant views share this client; only the index that created it closes it.
        self._owns_client = True

    def for_tenant(self, tenant_id: int) -> VectorIndex:
        """This index's view of one tenant's own collection (cached per process)."""
        tenant_id = int(tenant_id)
        view = self._tenant_views.get(tenant_id)
        if view is None:
            view = VectorIndex.__new__(VectorIndex)
            view.persist_dir = self.persist_dir
            view.embedder = self.embedder
            view._client = self._client
            view._tenant_views = self._tenant_views
            view.collection_name = f"{self.collection_name}_tenant_{tenant_id}"
            view._owns_client = False
            view._collection = self._client.get_or_create_collection(
                name=view.collection_name, metadata={"hnsw:space": "cosine"}
            )
            self._tenant_views[tenant_id] = view
        return view

    def close(self) -> None:
        """Close the Chroma client and stop the system behind it.

        ``PersistentClient`` registers its system in a process-wide cache keyed
        by path, so dropping the index is not enough: the SQLite connection and
        its worker thread stay alive for the life of the process. A long-lived
        process that builds many indexes — the test suite boots the application
        hundreds of times — exhausts threads and fails with "can't start new
        thread". ``Client.close()`` decrements the shared refcount and stops the
        system when this was the last user, which is also the documented cure for
        the SQLite file-locking errors that come with unclosed clients.

        Tenant views share this client and are no-ops here; closing twice is safe.
        """
        if not getattr(self, "_owns_client", True):
            return
        client, self._client = self._client, None
        self._collection = None
        self._tenant_views.clear()
        if client is None:
            return
        client.close()

    def count(self) -> int:
        return int(self._collection.count())

    def _embed_query(self, query: str) -> list[float]:
        return [float(x) for x in self.embedder(query)]

    def _embed_one(self, text: str) -> list[float]:
        return [float(x) for x in self.embedder(text)]

    def add(self, units: list[dict]) -> None:
        if not units:
            return
        ids: list[str] = []
        documents: list[str] = []
        embeddings: list[list[float]] = []
        metadatas: list[dict] = []
        for unit in units:
            uid = str(unit.get("id", ""))
            if not uid:
                continue
            text = unit.get("text", "") or ""
            metadata = {
                key: value
                for key, value in (unit.get("metadata") or {}).items()
                if isinstance(value, _METADATA_TYPES)
            }
            metadata["text"] = text
            ids.append(uid)
            documents.append(text)
            embeddings.append(self._embed_one(text))
            metadatas.append(metadata)
        if not ids:
            return
        self._collection.upsert(
            ids=ids, documents=documents, embeddings=embeddings, metadatas=metadatas
        )

    def search(
        self,
        query: str,
        top_k: int = 10,
        filters: dict | None = None,
    ) -> list[str]:
        if top_k <= 0:
            return []
        where = dict(filters) if filters else None
        results = self._collection.query(
            query_embeddings=[self._embed_query(query)],
            n_results=top_k,
            where=where,
        )
        ids = results.get("ids", [[]])[0] if results else []
        return [str(uid) for uid in ids]


class NullVectorIndex:
    """The dense leg of Standard RAG when a deployment ships without one (D-088).

    It answers "no candidates" for every query and accepts every write, so
    ``pipeline.search`` fuses one ranking instead of two and nothing downstream
    needs to know which kind of index it holds: ingestion still records evidence
    units, BM25 still ranks them, and only the dense leg is absent. Every method
    mirrors :class:`VectorIndex` so ``app.state.vector_index`` has one surface.
    """

    persist_dir = ""

    def for_tenant(self, tenant_id: int) -> NullVectorIndex:
        return self

    def add(self, units: list[dict]) -> None:
        return None

    def search(
        self,
        query: str,
        top_k: int = 10,
        filters: dict | None = None,
    ) -> list[str]:
        return []

    def count(self) -> int:
        return 0

    def close(self) -> None:
        return None


def build_vector_index(mode: str, persist_dir: str) -> VectorIndex | NullVectorIndex:
    """Chroma when the deployment has a durable disk, nothing when it does not.

    A Lambda container's ``/tmp`` dies with the container, so a persistent
    Chroma directory there is a per-container index that silently disagrees
    with its neighbours. ``VECTOR_INDEX=off`` makes that explicit: the deployed
    package carries BM25 only and the dense leg returns when V1.3 stores vectors
    in Postgres.
    """
    if mode == "off":
        return NullVectorIndex()
    return VectorIndex(persist_dir=persist_dir)
