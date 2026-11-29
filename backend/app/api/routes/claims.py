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


def _passage_preview(text: str | None, needle: str = "") -> str:
    """Opening snippet, centred on the search hit when there is one.

    A page-sized unit can carry the match far past the preview window; the
    picker must show why a result matched, not just its first characters.
    """
    collapsed = " ".join((text or "").split())
    if not collapsed:
        return ""
    hit = collapsed.lower().find(needle.lower()) if needle else -1
    start = hit - PREVIEW_CHARS // 2 if hit > PREVIEW_CHARS // 2 else 0
    window = collapsed[start : start + PREVIEW_CHARS]
    return (
        ("…" if start > 0 else "")
        + window
        + ("…" if start + PREVIEW_CHARS < len(collapsed) else "")
    )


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
        rows = session.execute(
            statement.order_by(Evidence.id.desc()).limit(limit)
        ).all()
        return {
            "evidence_units": [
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
                    "snippet": _passage_preview(evidence.text, needle),
                    "external_research": document.doc_type
                    == EXTERNAL_RESEARCH_DOC_TYPE,
                }
                for evidence, version, document in rows
            ]
        }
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
