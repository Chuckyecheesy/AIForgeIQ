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

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from backend.app.models import Evidence, Product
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


def _segments(text: str) -> list[str]:
    return [
        segment.strip()
        for segment in SEGMENT_SPLIT_RE.split(text or "")
        if segment and segment.strip()
    ]


def _clip(text: str, limit: int = EXCERPT_CHARS) -> str:
    normalised = " ".join(text.split())
    if len(normalised) <= limit:
        return normalised
    clipped = normalised[:limit]
    if " " in clipped:
        clipped = clipped[: clipped.rfind(" ")]
    return clipped.rstrip() + "…"


def _best_quote(question: str, units: list[dict]) -> tuple[int, str] | None:
    """The evidence id and the one passage segment that best answers the question.

    Quoting a passage from character 0 answers with the document header instead
    of the value, so the quote is the line/sentence (one whole segment) sharing
    the most terms with the question — verbatim, never a re-assembled sentence.
    """
    query = _tokens(question)
    best: tuple[int, int, str] | None = None
    for unit in units:
        if unit.get("id") is None:
            continue
        for segment in _segments(str(unit.get("text") or "")):
            score = len(query & _tokens(segment))
            if best is None or score > best[0]:
                best = (score, int(unit["id"]), segment)
    if best is None:
        return None
    return best[1], _clip(best[2])


def _column_index(col) -> int:
    """Spreadsheet column letters → ordinal (A=1, B=2, … AA=27)."""
    index = 0
    for char in str(col or ""):
        if not char.isalpha():
            break
        index = index * 26 + (ord(char.upper()) - 64)
    return index


def _row_contexts(session: Session, results: list[dict]) -> dict[int, str]:
    """The whole spreadsheet row behind each retrieved cell.

    A DPP draft sheet keeps its label and its value in separate one-cell units
    (``Recycled content`` | ``30``), and the value shares no words with the
    question, so retrieval returns the label alone — a quote that answers
    nothing. A cell is therefore quoted with its row in reading order. The text
    stays verbatim and the citation stays the cell retrieval actually returned.
    """
    cell_ids = [
        int(item["evidence_id"])
        for item in results
        if item.get("locator_type") == "cell" and isinstance(item.get("locator"), dict)
    ]
    if not cell_ids:
        return {}
    anchors = session.scalars(select(Evidence).where(Evidence.id.in_(cell_ids))).all()
    matched: set[tuple[int, str, int]] = set()
    for anchor in anchors:
        locator = anchor.locator if isinstance(anchor.locator, dict) else {}
        if not locator.get("sheet"):
            continue
        try:
            matched.add((int(anchor.document_version_id), str(locator["sheet"]), int(locator["row"])))
        except (KeyError, TypeError, ValueError):
            continue
    if not matched:
        return {}

    # Only the matched sheet and row: a large workbook must never be pulled into
    # the answer context cell by cell on every ask.
    scope = or_(
        *(
            and_(
                Evidence.document_version_id == version_id,
                Evidence.locator["sheet"].as_string() == sheet,
                Evidence.locator["row"].as_integer() == row,
            )
            for version_id, sheet, row in sorted(matched)
        )
    )
    cells = session.scalars(select(Evidence).where(Evidence.locator_type == "cell", scope))
    rows: dict[tuple[int, str, int], list[Evidence]] = {}
    for cell in cells:
        locator = cell.locator if isinstance(cell.locator, dict) else {}
        try:
            key = (int(cell.document_version_id), str(locator["sheet"]), int(locator["row"]))
        except (KeyError, TypeError, ValueError):
            continue
        rows.setdefault(key, []).append(cell)

    contexts: dict[int, str] = {}
    for anchor in anchors:
        locator = anchor.locator if isinstance(anchor.locator, dict) else {}
        try:
            peers = rows.get(
                (int(anchor.document_version_id), str(locator["sheet"]), int(locator["row"])), []
            )
        except (KeyError, TypeError, ValueError):
            continue
        ordered = sorted(peers, key=lambda cell: _column_index((cell.locator or {}).get("col")))
        # Read from the matched cell onward: the columns before it hold the row's
        # key (a field number, an id), which is not part of the answer.
        start = next((index for index, cell in enumerate(ordered) if cell.id == anchor.id), 0)
        text = " · ".join(
            value
            for value in (" ".join(str(cell.text or "").split()) for cell in ordered[start:])
            if value
        )
        if text:
            contexts[int(anchor.id)] = text
    return contexts


def deterministic_answer(question: str, units: list[dict]) -> dict:
    """Quote the best-matching passage segment with its evidence id (no LLM)."""
    quote = _best_quote(question, units)
    if quote is None:
        return {"answer": None, "cited_evidence_ids": []}
    evidence_id, excerpt = quote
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

    row_contexts = _row_contexts(session, results)
    units = [
        {
            "id": int(item["evidence_id"]),
            "text": row_contexts.get(int(item["evidence_id"])) or item.get("text") or "",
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
