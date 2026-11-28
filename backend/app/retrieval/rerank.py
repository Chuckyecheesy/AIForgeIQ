"""Standard Reranker — deterministic composite scorer for Standard RAG.

score = 0.5 * cosine(query_emb, unit_emb)
      + 0.3 * lexical_overlap(query, unit)
      + 0.2 * numeric_entity_bonus(query, unit)
      + modest locator-type weighting.

Both text sides are normalized (lowercase, diacritics stripped, numbers
preserved). The query embedding is computed once per call when not supplied
(sentence-transformers when available, otherwise a deterministic hash
embedding fallback). Pure function of its inputs: same input => same output.
"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from typing import Any

try:  # sentence-transformers is optional; degraded mode must still work
    from sentence_transformers import SentenceTransformer

    _SENTENCE_TRANSFORMERS_AVAILABLE = True
except ImportError:  # pragma: no cover - optional dependency
    SentenceTransformer = None  # type: ignore[assignment]
    _SENTENCE_TRANSFORMERS_AVAILABLE = False

_COSINE_WEIGHT = 0.5
_LEXICAL_WEIGHT = 0.3
_NUMERIC_WEIGHT = 0.2
_LOCATOR_WEIGHT = 0.05

_LOCATOR_BOOST = {
    "page": 1.0,
    "sheet": 1.0,
    "row": 1.0,
    "cell": 1.0,
    "url": 1.0,
    "line": 1.0,
}


def _normalize(text: str) -> str:
    text = text.lower()
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return text


_TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)
_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")


def _tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall(_normalize(text))


def _numbers(text: str) -> list[str]:
    return _NUMBER_RE.findall(_normalize(text))


def _cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    denom = math.sqrt(na) * math.sqrt(nb)
    if denom == 0.0:
        return 0.0
    return dot / denom


def _lexical_overlap(query: str, unit_text: str) -> float:
    qt = set(_tokens(query))
    ut = set(_tokens(unit_text))
    if not qt:
        return 0.0
    return len(qt & ut) / len(qt | ut) if (qt | ut) else 0.0


def _numeric_bonus(query: str, unit_text: str) -> float:
    qn = set(_numbers(query))
    un = set(_numbers(unit_text))
    if not qn:
        return 0.0
    return len(qn & un) / len(qn)


def _locator_factor(locator_type: str | None) -> float:
    return _LOCATOR_BOOST.get((locator_type or "").lower(), 0.5)


class StandardReranker:
    def __init__(self, model_name: str = "all-MiniLM-L6-v2") -> None:
        self.model_name = model_name
        self._model: Any = None

    def _embed_texts(self, texts: list[str]) -> list[list[float]]:
        if _SENTENCE_TRANSFORMERS_AVAILABLE:
            if self._model is None:
                self._model = SentenceTransformer(self.model_name)
            embeddings = self._model.encode(texts, normalize_embeddings=True)
            return [list(map(float, e)) for e in embeddings]
        return [self._hash_embed(text) for text in texts]

    @staticmethod
    def _hash_embed(text: str, dim: int = 64) -> list[float]:
        vec = [0.0] * dim
        for token in _tokens(text):
            digest = int.from_bytes(
                hashlib.sha256(token.encode("utf-8")).digest()[:8], "big"
            )
            vec[digest % dim] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def _query_embedding(self, query_embedding, query: str):
        if query_embedding is not None:
            return [float(x) for x in query_embedding]
        return self._embed_texts([query])[0]

    def rerank(
        self,
        query: str,
        units: list[dict],
        query_embedding: list[float] | None = None,
    ) -> list[dict]:
        qemb = self._query_embedding(query_embedding, query)
        scored: list[tuple[float, str, dict]] = []
        for unit in units:
            unit_emb = unit.get("embedding")
            if unit_emb is not None:
                unit_emb = [float(x) for x in unit_emb]
            else:
                unit_emb = self._hash_embed(unit.get("text", ""))
            cosine = _cosine(qemb, unit_emb)
            lexical = _lexical_overlap(query, unit.get("text", ""))
            numeric = _numeric_bonus(query, unit.get("text", ""))
            locator = _locator_factor(unit.get("locator_type"))
            score = (
                _COSINE_WEIGHT * cosine
                + _LEXICAL_WEIGHT * lexical
                + _NUMERIC_WEIGHT * numeric
                + _LOCATOR_WEIGHT * locator
            )
            out = dict(unit)
            out["score"] = score
            scored.append((score, str(out.get("id", "")), out))
        scored.sort(key=lambda item: (-item[0], item[1]))
        return [item[2] for item in scored]
