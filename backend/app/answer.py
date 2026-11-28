"""Grounded-answer assembly for ``POST /api/ask`` (R16).

Standard RAG owns everything that makes an answer checkable: retrieval, rerank,
token-budget context selection, and — after the provider speaks — the citation
guard. The provider only writes prose over the whole units it was handed, so:

* the context set is fixed before the provider sees anything;
* a citation naming an evidence id **outside** that set is stripped from the
  answer and reported in ``stripped_citations`` — a fabricated citation never
  reaches the operator (``specs/api-specification.md``);
* ``LLM_PROFILE=off`` returns **search parity**: the retrieval results and no
  prose, because an invented summary is worse than no summary (R12).

Internal operator endpoint only: never part of the public passport URL space.
"""

from __future__ import annotations

import re

from sqlalchemy.orm import Session

from backend.app.models import Product
from backend.app.retrieval.pipeline import search
from backend.app.retrieval.rerank import StandardReranker

#: ``[evidence:42]`` — the citation marker the provider is asked to emit.
CITATION_RE = re.compile(r"\[evidence:(\d+)\]")

MAX_QUESTION_CHARS = 1000
MAX_TOP_K = 50
#: Quote length. Short enough to read as an answer, long enough to keep the
#: value and its qualifier ("20 % (supplier typical value)") in one piece.
EXCERPT_CHARS = 200

#: Segment boundaries: lines, sentence/colon ends, and the dash separators long
#: extracted lines use ("HEADER - value"). A quote is one whole segment.
#: A colon is *not* a boundary: "Recycled content: 20 %" must stay one piece.
SEGMENT_SPLIT_RE = re.compile(r"\n+|\s+[–—-]\s+|(?<=[.;])\s+(?=[A-Z])")

_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "did", "do", "does",
    "for", "from", "how", "in", "is", "it", "of", "on", "or", "that", "the",
    "this", "to", "was", "we", "what", "when", "where", "which", "who", "why",
    "with",
}


class AskError(Exception):
    """Endpoint-visible failure (carries the HTTP status)."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _tokens(text: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9]+", (text or "").lower())
        if len(token) > 1 and token not in _STOPWORDS
    }


def best_segment(text: str, query_tokens: set[str] | None = None) -> str:
    """The passage segment that shares the most terms with the question.

    A passage quoted from character 0 answers with the document header instead
    of the value. Splitting on lines, sentence ends and dash separators and
    keeping the best-matching segment quotes what was asked for — verbatim, one
    whole segment, never a paraphrase and never a re-assembled sentence.
    """
    segments = [
        segment.strip()
        for segment in SEGMENT_SPLIT_RE.split(text or "")
        if segment and segment.strip()
    ]
    if not segments:
        return ""
    tokens = query_tokens or set()
    best, best_score = segments[0], -1
    for segment in segments:
        score = len(tokens & _tokens(segment))
        if score > best_score:
            best, best_score = segment, score
    return best


def _excerpt(text: str, query_tokens: set[str] | None = None, limit: int = EXCERPT_CHARS) -> str:
    """The best-matching segment, whitespace-normalised and length-capped."""
    normalised = " ".join(best_segment(text, query_tokens).split())
    if len(normalised) <= limit:
        return normalised
    clipped = normalised[:limit]
    if " " in clipped:
        clipped = clipped[: clipped.rfind(" ")]
    return clipped.rstrip() + "…"


def best_supported_unit(question: str, units: list[dict]) -> dict | None:
    """The unit whose text shares the most query terms (ties keep retrieval order)."""
    query = _tokens(question)
    best: dict | None = None
    best_score = -1
    for unit in units:
        score = len(query & _tokens(str(unit.get("text") or "")))
        if score > best_score:
            best, best_score = unit, score
    return best


def deterministic_answer(question: str, units: list[dict]) -> dict:
    """Quote the best-supported whole unit with its evidence id (no LLM involved)."""
    unit = best_supported_unit(question, units)
    if unit is None or unit.get("id") is None:
        return {"answer": None, "cited_evidence_ids": []}
    excerpt = _excerpt(str(unit.get("text") or ""), _tokens(question))
    if not excerpt:
        return {"answer": None, "cited_evidence_ids": []}
    evidence_id = int(unit["id"])
    return {
        "answer": f"{excerpt} [evidence:{evidence_id}]",
        "cited_evidence_ids": [evidence_id],
    }


def citation_guard(produced: dict | None, results: list[dict]) -> dict:
    """Strip and report any citation naming an id outside the selected context."""
    context_ids = {int(item["evidence_id"]) for item in results}
    produced = produced or {}

    stripped: set[int] = set()
    raw_answer = produced.get("answer")
    answer: str | None = None
    if raw_answer is not None:
        answer = str(raw_answer)

        def _keep_or_strip(match: re.Match) -> str:
            cited = int(match.group(1))
            if cited in context_ids:
                return match.group(0)
            stripped.add(cited)
            return ""

        answer = CITATION_RE.sub(_keep_or_strip, answer)
        answer = re.sub(r"\s+([.,;:!?])", r"\1", answer)
        answer = " ".join(answer.split()).strip()
        if not answer:
            answer = None

    claimed: set[int] = set()
    for value in produced.get("cited_evidence_ids") or []:
        try:
            claimed.add(int(value))
        except (TypeError, ValueError):
            continue
    stripped |= claimed - context_ids

    citations = claimed & context_ids
    citations |= {int(match) for match in CITATION_RE.findall(answer or "")} & context_ids

    return {
        "answer": answer,
        "citations": sorted(citations),
        "stripped_citations": sorted(stripped),
    }


def provider_status(provider, judge) -> dict:
    """The profiles actually active for this answer (not merely requested).

    Jev is never constructed (its contract is unverified), so the judge is the
    deterministic RuleGrader and the status says ``rule`` — the same wording the
    degraded ladder uses.
    """
    jev = "rule" if getattr(judge, "name", "") == "rulegrader" else getattr(judge, "name", "rule")
    return {"llm": getattr(provider, "name", "off"), "jev": jev}


def answer_question(
    session: Session,
    *,
    product_id: int,
    question: str,
    provider,
    judge,
    settings,
    bm25_index,
    vector_index,
    doc_type: str | None = None,
    top_k: int = 20,
) -> dict:
    """Retrieve → select context → answer → guard citations."""
    product = session.get(Product, int(product_id))
    if product is None:
        raise AskError(404, "product not found")

    question = " ".join((question or "").split())
    if not question:
        raise AskError(400, "question is required")
    if len(question) > MAX_QUESTION_CHARS:
        raise AskError(400, f"question must be at most {MAX_QUESTION_CHARS} characters")

    top_k = max(1, min(int(top_k or 20), MAX_TOP_K))
    results = search(
        question,
        bm25_index=bm25_index,
        vector_index=vector_index,
        db=session,
        product_id=product.id,
        doc_type=doc_type,
        top_k=top_k,
        reranker=StandardReranker(),
        token_budget=getattr(settings, "rag_context_token_budget", None),
        apply_context=True,
    )

    payload = {
        "provider": getattr(provider, "name", "off"),
        "provider_status": provider_status(provider, judge),
    }

    if not results:
        return {
            **payload,
            "answer": None,
            "result": "no_results",
            "evidence": [],
            "citations": [],
            "stripped_citations": [],
        }

    units = [
        {
            "id": int(item["evidence_id"]),
            "text": item.get("text") or "",
            "locator": item.get("locator") or {},
            "locator_type": item.get("locator_type"),
        }
        for item in results
    ]

    if not getattr(provider, "available", True):
        # Search parity: the same retrieval the search panel shows, no prose.
        return {
            **payload,
            "answer": None,
            "result": "provider_off",
            "evidence": results,
            "citations": [],
            "stripped_citations": [],
        }

    produced = provider.answer(question, units)
    return {
        **payload,
        "result": "ok",
        "evidence": results,
        **citation_guard(produced, results),
    }
