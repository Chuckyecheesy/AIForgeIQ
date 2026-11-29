"""Claims & evidence API (internal operator surface).

``GET /api/products/{id}/claims`` lists candidate claims with their evidence
ids, and ``GET /api/claims/{id}/evidence`` returns the linked immutable
evidence units with provenance and the deterministic support assessment
(``specs/api-specification.md``).
"""

from __future__ import annotations

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from backend.app import tenancy
from backend.app.models import Claim, ClaimEvidence, Document, DocumentVersion, Evidence
from backend.app.review import (
    EXTERNAL_RESEARCH_DOC_TYPE,
    ReviewError,
    has_document_conflict,
)

router = APIRouter()

# How much of each cited passage the review surface shows next to a claim.
PREVIEW_CHARS = 160
# A unit at or under this length is a line or a cell, not a page.
SHORT_UNIT_CHARS = 120
# The picker ranks a bounded window of matches, not the whole corpus.
_SORT_WINDOW_FACTOR = 5
_SORT_WINDOW_CAP = 200


def _iso(value):
    return value.isoformat() if value is not None else None


def _evidence_previews(session: Session, claim_ids: list[int]) -> dict[int, list[dict]]:
    """The cited passages themselves: opening snippet, source host and url.

    A claim that came from external research should be readable in the review
    surface — which page, which passage — without a second request per claim.
    """
    if not claim_ids:
        return {}
    rows = session.execute(
        select(
            ClaimEvidence.claim_id,
            Evidence.id,
            Evidence.text,
            Evidence.locator,
            Document.doc_type,
        )
        .join(Evidence, ClaimEvidence.evidence_id == Evidence.id)
        .join(DocumentVersion, DocumentVersion.id == Evidence.document_version_id)
        .join(Document, Document.id == DocumentVersion.document_id)
        .where(ClaimEvidence.claim_id.in_(claim_ids))
        .order_by(ClaimEvidence.id)
    ).all()
    previews: dict[int, list[dict]] = {}
    for claim_id, evidence_id, text, locator, doc_type in rows:
        loc = locator if isinstance(locator, dict) else {}
        normalised = " ".join((text or "").split())
        snippet = normalised[:PREVIEW_CHARS]
        if len(normalised) > PREVIEW_CHARS:
            snippet += "\u2026"
        previews.setdefault(int(claim_id), []).append(
            {
                "evidence_id": int(evidence_id),
                "snippet": snippet,
                "host": loc.get("host"),
                "url": loc.get("url"),
                "doc_type": doc_type,
                "external_research": doc_type == EXTERNAL_RESEARCH_DOC_TYPE,
            }
        )
    return previews


def _flip_events(session: Session, claim_ids: list[int]) -> dict[int, dict]:
    """The change event that last moved each claim, when that move was a flip.

    Only the **latest** transition counts: once the operator re-decides the claim,
    the newest history row is a human decision and the claim stops claiming it was
    flagged by a revision (D-045). A claim nobody flipped gets no entry.
    """
    from backend.app.models import ClaimStatusHistory

    if not claim_ids:
        return {}
    rows = (
        session.execute(
            select(ClaimStatusHistory)
            .where(ClaimStatusHistory.claim_id.in_(claim_ids))
            .order_by(ClaimStatusHistory.id.desc())
        )
        .scalars()
        .all()
    )
    found: dict[int, dict] = {}
    seen: set[int] = set()
    for row in rows:
        claim_id = int(row.claim_id)
        if claim_id in seen:
            continue
        # The newest row decides the answer — including when it is *not* a flip.
        seen.add(claim_id)
        reason = row.reason if isinstance(row.reason, dict) else {}
        if reason.get("code") == "change_event_impact" and reason.get("change_event_id") is not None:
            found[claim_id] = {
                "change_event_id": int(reason["change_event_id"]),
                "from_status": row.from_status,
                "to_status": row.to_status,
                "at": _iso(row.at),
            }
    return found


def _claim_payload(
    claim: Claim,
    evidence_ids: list[int],
    previews: list[dict] | None = None,
    flip: dict | None = None,
    override_allowed: bool = False,
) -> dict:
    return {
        "id": claim.id,
        "product_id": claim.product_id,
        "field_key": claim.field_key,
        "value": claim.value,
        "unit": claim.unit,
        "evidence_scope": claim.evidence_scope,
        "status": claim.status,
        "origin": claim.origin,
        "edited_by_operator": bool(claim.edited_by_operator),
        "extraction_meta": claim.extraction_meta or {},
        "source_document_version_id": claim.source_document_version_id,
        "evidence_ids": evidence_ids,
        "evidence_previews": previews or [],
        "created_at": _iso(claim.created_at),
        "updated_at": _iso(claim.updated_at),
        "flagged_by_change_event": flip,
        # The same predicate the override endpoint enforces (D-053), so the
        # button cannot drift from the server's rule.
        "override_allowed": override_allowed,
    }


def _collapse(text: str | None) -> str:
    return " ".join((text or "").split())


# Sentence and line boundaries: the unit to cite is the one that holds the hit.
_BOUNDARIES = ".\n!?;"


def _is_boundary(raw: str, index: int) -> bool:
    """A sentence terminator, not the dot inside a number like ``1.0``."""
    return raw[index] in _BOUNDARIES and (
        index + 1 >= len(raw) or raw[index + 1].isspace()
    )


def _line_bounds(raw: str, hit: int) -> tuple[int, int]:
    """The sentence (or line) around ``hit``, in the stored text's own offsets."""
    start = hit
    while start > 0 and raw[start - 1] != "\n" and not _is_boundary(raw, start - 1):
        start -= 1
    end = hit
    while end < len(raw):
        if raw[end] == "\n":
            end += 1
            break
        if _is_boundary(raw, end):
            end += 1  # keep the terminator
            break
        end += 1
    return start, end


def _word_start(raw: str, index: int) -> int:
    """Step back to a word boundary, so an excerpt never opens mid-word.

    Only whitespace ends a word here: ``0.5`` and ``(Quebec)`` are tokens, so a
    period inside a number is not a place to start a citation.
    """
    index = max(0, min(index, len(raw)))
    while index > 0 and not raw[index - 1].isspace():
        index -= 1
    return index


def _word_end(raw: str, index: int) -> int:
    index = max(0, min(index, len(raw)))
    while index < len(raw) and not raw[index].isspace():
        index += 1
    return index


def _passage_excerpt(text: str | None, needle: str = "") -> str:
    """The line or sentence carrying the match — the part worth citing.

    A page-sized unit spends most of its text on the rest of the page, so a
    window panned over the whole unit pasted boilerplate into the citation
    (D-106). The excerpt is a contiguous slice of the stored passage, cut at
    the sentence or line that holds the hit and trimmed at a word boundary only
    when that is still longer than ``PREVIEW_CHARS``. It is never reworded;
    ``…`` marks a slice that continues.
    """
    raw = text or ""
    collapsed = _collapse(raw)
    if not collapsed:
        return ""
    hit = raw.lower().find(needle.lower()) if needle else -1
    if hit < 0:
        # No query, or no hit in this unit: the opening is all there is to show.
        return collapsed[:PREVIEW_CHARS] + ("…" if len(collapsed) > PREVIEW_CHARS else "")
    start, end = _line_bounds(raw, hit)
    if len(_collapse(raw[start:end])) > PREVIEW_CHARS:
        # The sentence itself is a page: keep the window around the hit, but
        # land on word boundaries.
        half = PREVIEW_CHARS // 2
        start = _word_start(raw, hit - half)
        end = _word_end(raw, hit + len(needle) + half)
    return ("…" if start > 0 else "") + _collapse(raw[start:end]) + (
        "…" if end < len(raw) else ""
    )


def _match_order(text: str | None, needle: str, evidence_id: int) -> tuple[int, int, int]:
    """Which candidate is the stronger citation, deterministically (D-106).

    0 the unit *is* the value (a spreadsheet cell), 1 a unit that opens with it
    (a labelled line), 2 a short line that contains it, 3 a page or drawing
    that merely contains it, 4 no hit at all. Shorter units win inside a tier,
    and the newest id breaks the remaining ties — so an exact cell is offered
    before the page that happens to mention it.
    """
    body = _collapse(text)
    low = body.lower()
    hit = low.find(needle.lower()) if needle else -1
    if hit < 0:
        tier = 4
    elif hit == 0 and low.strip(" .:;,") == needle.lower().strip(" .:;,"):
        tier = 0
    elif hit == 0:
        tier = 1
    elif len(body) <= SHORT_UNIT_CHARS:
        tier = 2
    else:
        tier = 3
    return (tier, len(body), -evidence_id)


@router.get("/api/evidence")
def pick_product_evidence(
    request: Request,
    product_id: int | None = Query(default=None),
    q: str = Query(default=""),
    limit: int = Query(default=20, ge=1, le=100),
):
    """Evidence units a manual claim may cite (D-051).

    Scope is the product's own corpus: its ingested documents **and** the
    web-research documents stored for it. Both are immutable evidence rows, so
    a manual claim cites a passage either way; ``external_research`` tells the
    reviewer that a block cannot publish on that support alone.
    """
    session: Session = request.app.state.session_factory()
    try:
        principal = tenancy.get_principal(request, session)
        statement = (
            select(Evidence, DocumentVersion, Document)
            .join(DocumentVersion, Evidence.document_version_id == DocumentVersion.id)
            .join(Document, DocumentVersion.document_id == Document.id)
        )
        if product_id is not None:
            # Another tenant's product is a 404, not an empty list.
            try:
                tenancy.owned_product(session, principal, product_id)
            except ReviewError as exc:
                return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
            statement = statement.where(Document.product_id == int(product_id))
        elif principal.scoped:
            statement = statement.where(
                Document.product_id.in_(tenancy.product_ids_for(principal))
            )
        needle = q.strip()
        if needle:
            statement = statement.where(Evidence.text.ilike(f"%{needle}%"))
        window = min(limit * _SORT_WINDOW_FACTOR, _SORT_WINDOW_CAP)
        rows = session.execute(
            statement.order_by(Evidence.id.desc()).limit(window)
        ).all()
        # No query means browsing, not matching: newest first stays the order.
        ranked = (
            sorted(rows, key=lambda row: _match_order(row[0].text, needle, row[0].id))
            if needle
            else rows
        )
        units: list[dict] = []
        seen: set[tuple[int, str]] = set()
        for evidence, version, document in ranked:
            snippet = _passage_excerpt(evidence.text, needle)
            # The same sentence from another version of the same document is not
            # a second choice: the ranked order already put the newest first.
            key = (document.id, snippet.strip("…").strip().lower())
            if key in seen:
                continue
            seen.add(key)
            units.append(
                {
                    "evidence_id": evidence.id,
                    "document_id": document.id,
                    "document_title": document.title,
                    "doc_type": document.doc_type,
                    "version_id": version.id,
                    "version_no": version.version_no,
                    "locator_type": evidence.locator_type,
                    "locator": evidence.locator
                    if isinstance(evidence.locator, dict)
                    else {},
                    "snippet": snippet,
                    "external_research": document.doc_type
                    == EXTERNAL_RESEARCH_DOC_TYPE,
                }
            )
            if len(units) >= limit:
                break
        return {"evidence_units": units}
    finally:
        session.close()


@router.get("/api/products/{product_id}/claims")
def list_claims(
    request: Request,
    product_id: int,
    field_key: str | None = Query(default=None),
    status: str | None = Query(default=None),
    include_rejected: bool = Query(default=False),
):
    """Claims in the operator's working set.

    A rejected claim has left the working set: it is no longer returned unless
    the caller asks for it explicitly (``status=rejected`` for the audit trail,
    or ``include_rejected=true``). Its history stays readable; nothing is
    deleted.
    """
    session: Session = request.app.state.session_factory()
    try:
        try:
            tenancy.owned_product(
                session, tenancy.get_principal(request, session), product_id
            )
        except ReviewError as exc:
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        statement = select(Claim).where(Claim.product_id == product_id)
        if field_key:
            statement = statement.where(Claim.field_key == field_key)
        if status:
            statement = statement.where(Claim.status.in_([status]))
        elif not include_rejected:
            statement = statement.where(
                or_(Claim.status.is_(None), Claim.status != "rejected")
            )
        claims = session.scalars(statement.order_by(Claim.id)).all()

        links = session.execute(
            select(ClaimEvidence.claim_id, ClaimEvidence.evidence_id).order_by(
                ClaimEvidence.id
            )
        ).all()
        evidence_ids: dict[int, list[int]] = {}
        for claim_id, evidence_id in links:
            evidence_ids.setdefault(int(claim_id), []).append(int(evidence_id))

        previews = _evidence_previews(session, [int(claim.id) for claim in claims])
        flips = _flip_events(session, [int(claim.id) for claim in claims])
        return {
            "claims": [
                _claim_payload(
                    claim,
                    evidence_ids.get(int(claim.id), []),
                    previews.get(int(claim.id), []),
                    flips.get(int(claim.id)),
                    has_document_conflict(session, claim),
                )
                for claim in claims
            ]
        }
    finally:
        session.close()


@router.get("/api/claims/{claim_id}/evidence")
def claim_evidence(request: Request, claim_id: int):
    session: Session = request.app.state.session_factory()
    try:
        try:
            claim = tenancy.owned_claim(
                session, tenancy.get_principal(request, session), claim_id
            )
        except ReviewError as exc:
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

        rows = session.execute(
            select(ClaimEvidence, Evidence, Document, DocumentVersion)
            .join(Evidence, ClaimEvidence.evidence_id == Evidence.id)
            .join(DocumentVersion, DocumentVersion.id == Evidence.document_version_id)
            .join(Document, Document.id == DocumentVersion.document_id)
            .where(ClaimEvidence.claim_id == claim_id)
            .order_by(ClaimEvidence.id)
        ).all()

        # The review surface has to say *which* document, version and position a
        # passage came from, not only its text: a verified value is traceable or
        # it is an assertion (``docs/decisions-log.md`` D-038).
        return {
            "claim_id": claim.id,
            "field_key": claim.field_key,
            "value": claim.value,
            "unit": claim.unit,
            "status": claim.status,
            "evidence": [
                {
                    "evidence_id": evidence.id,
                    "locator_type": evidence.locator_type,
                    "locator": evidence.locator or {},
                    "char_start": evidence.char_start,
                    "char_end": evidence.char_end,
                    "verbatim_text": evidence.text or "",
                    "text_en": evidence.text_en,
                    "unit_hash": evidence.unit_hash,
                    "document_version_id": evidence.document_version_id,
                    "version_no": version.version_no,
                    "document_id": document.id,
                    "document_title": document.title,
                    "doc_type": document.doc_type,
                    "assessment": link.assessment,
                    "assessed_by": link.assessed_by,
                    "assessment_meta": link.assessment_meta or {},
                }
                for link, evidence, document, version in rows
            ],
        }
    finally:
        session.close()
