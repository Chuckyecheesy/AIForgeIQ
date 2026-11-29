from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app import tenancy
from backend.app.models import ChangeEvent, Document, DocumentVersion, Product
from backend.app.review import ReviewError

router = APIRouter()

HEX_DIGITS = frozenset("0123456789abcdef")


def get_db(request: Request):
    session = request.app.state.session_factory()
    try:
        yield session
    finally:
        session.close()


def _iso(value):
    return value.isoformat() if value is not None else None


def _version_payload(version):
    return {
        "id": version.id,
        "version_no": version.version_no,
        "sha256": version.sha256,
        "storage_key": version.storage_key,
        "mime_type": version.mime_type,
        "page_count": version.page_count,
        "uploaded_at": _iso(version.uploaded_at),
        "ingest_status": version.ingest_status,
        "ingest_error": version.ingest_error,
    }


def _normalized_title(title: str) -> str:
    """Logical identity key: ``normalized(title)`` (``specs/document-ingestion.md``).

    ``doc_type`` and ``counterparty`` are unknown before classification, so the
    upload-time probe compares the title and, when the operator supplied one, the
    product scope.
    """
    return " ".join((title or "").lower().split())


def _matching_documents(db: Session, title: str, product_id: int | None) -> list[Document]:
    statement = select(Document).order_by(Document.id)
    if product_id is not None:
        statement = statement.where(Document.product_id == int(product_id))
    normalized = _normalized_title(title)
    return [
        document
        for document in db.scalars(statement).all()
        if _normalized_title(document.title) == normalized and document.versions
    ]


def _document_summary(document: Document) -> dict:
    return {
        "document_id": document.id,
        "title": document.title,
        "doc_type": document.doc_type,
        "counterparty": document.counterparty,
        "product_id": document.product_id,
        "versions": [
            {
                "version_id": version.id,
                "version_no": version.version_no,
                "uploaded_at": _iso(version.uploaded_at),
            }
            for version in document.versions
        ],
    }


def _require_product_for_upload(db: Session, principal, product_id: int | None) -> None:
    """Uploads land in one tenant's corpus, so the product must be theirs.

    A scoped caller must name one: an unowned document could belong to nobody,
    and no client-supplied value decides which tenant it lands in.
    """
    if product_id is not None:
        tenancy.owned_product(db, principal, product_id)
    elif principal.scoped:
        raise ReviewError(400, "product_id is required: uploads belong to a product")


def _allocate_version(
    db: Session,
    document: Document,
    filename: str,
    mime_type: str | None,
    version_no: int,
    sha256: str,
) -> DocumentVersion:
    """Create the immutable version row and its object key. Writes no bytes.

    Split from the write so a presigned upload can decide the key before the
    browser has sent anything (D-087): the row is the record, and bytes that
    arrive later cannot change which tenant the key belongs to.
    """
    # The tenant is denormalized onto the version because the uniqueness rule is
    # per tenant and a constraint can only see its own row (D-075).
    manufacturer_id = None
    if document.product_id is not None:
        owner = db.scalar(
            select(Product.manufacturer_id).where(Product.id == int(document.product_id))
        )
        manufacturer_id = int(owner) if owner is not None else None
    version = DocumentVersion(
        document_id=document.id,
        manufacturer_id=manufacturer_id,
        version_no=version_no,
        sha256=sha256,
        storage_key="",
        mime_type=mime_type,
        ingest_status="queued",
        original_filename=filename,
    )
    db.add(version)
    db.flush()

    # Tenant-prefixed object key (D-076): a guessed path stays inside the
    # caller's own prefix, and a bucket listing groups by manufacturer. Unowned
    # (V0 demo) uploads land under "unowned/".
    object_prefix = manufacturer_id if manufacturer_id is not None else "unowned"
    version.storage_key = f"{object_prefix}/{version.id}_{filename}"
    return version


@dataclass
class _Plan:
    """What a set of already-hashed bytes resolves to, before any write.

    ``already_ingested`` and ``needs_confirmation`` require a human decision or
    are a no-op; only ``created`` has a version row to keep.
    """

    kind: str  # "created" | "already_ingested" | "needs_confirmation"
    document: Document | None = None
    version: DocumentVersion | None = None
    event: ChangeEvent | None = None
    matches: list[Document] = field(default_factory=list)


def _plan_upload(
    db: Session,
    principal,
    *,
    product_id: int | None,
    filename: str,
    sha256: str,
    mime_type: str | None,
    same_logical_document_id: int | None,
    confirm_as_new_version: bool,
) -> _Plan:
    """Decide what the bytes become, in the one order both upload paths use.

    Shared by the multipart upload and the presigned one so the three answers —
    already ingested, needs confirmation, created — cannot drift apart. It writes
    no bytes and commits nothing; the route owns both.
    """
    duplicate = select(DocumentVersion).where(DocumentVersion.sha256 == sha256)
    if principal.scoped:
        # Never answer "already ingested" for another tenant's file: that would
        # confirm their corpus exists.
        duplicate = duplicate.join(
            Document, Document.id == DocumentVersion.document_id
        ).where(Document.product_id.in_(tenancy.product_ids_for(principal)))
    if db.scalars(duplicate).first() is not None:
        return _Plan("already_ingested")

    title = Path(filename).stem or filename

    # A human confirms the version pairing; nothing is merged silently (R2).
    if confirm_as_new_version and same_logical_document_id is not None:
        document = tenancy.owned_document(db, principal, int(same_logical_document_id))
        latest = db.scalars(
            select(DocumentVersion)
            .where(DocumentVersion.document_id == document.id)
            .order_by(DocumentVersion.version_no.desc(), DocumentVersion.id.desc())
        ).first()
        version = _allocate_version(
            db,
            document,
            filename,
            mime_type,
            (latest.version_no if latest is not None else 0) + 1,
            sha256,
        )
        event = ChangeEvent(
            document_id=document.id,
            old_version_id=latest.id if latest is not None else None,
            new_version_id=version.id,
            status="pending_confirmation",
        )
        db.add(event)
        db.flush()
        return _Plan("created", document=document, version=version, event=event)

    matches = _matching_documents(db, title, product_id)
    if matches:
        return _Plan("needs_confirmation", matches=matches)

    document = Document(product_id=product_id, title=title)
    db.add(document)
    db.flush()
    version = _allocate_version(db, document, filename, mime_type, 1, sha256)
    return _Plan("created", document=document, version=version)


def _plan_response(plan: _Plan) -> JSONResponse:
    """The two answers that store nothing, in the shape the dashboard already reads."""
    if plan.kind == "already_ingested":
        return JSONResponse({"result": "already_ingested"}, status_code=200)
    return JSONResponse(
        {
            "result": "needs_confirmation",
            "matched_documents": [_document_summary(d) for d in plan.matches],
        },
        status_code=200,
    )


@router.post("/api/documents/upload")
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    product_id: int | None = Form(None),
    same_logical_document_id: int | None = Form(None),
    confirm_as_new_version: bool = Form(False),
    db: Session = Depends(get_db),
):
    payload = await file.read()
    sha256 = hashlib.sha256(payload).hexdigest()
    principal = tenancy.get_principal(request, db)
    try:
        tenancy.require_write(principal)
    except ReviewError as exc:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

    filename = Path(file.filename or "upload.bin").name
    try:
        _require_product_for_upload(db, principal, product_id)
        plan = _plan_upload(
            db,
            principal,
            product_id=product_id,
            filename=filename,
            sha256=sha256,
            mime_type=file.content_type,
            same_logical_document_id=same_logical_document_id,
            confirm_as_new_version=confirm_as_new_version,
        )
    except ReviewError as exc:
        db.rollback()
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

    if plan.kind != "created":
        db.rollback()
        return _plan_response(plan)

    # The bytes arrived with this request, so the write follows the key and the
    # row: a failed write leaves nothing committed.
    request.app.state.storage.write(plan.version.storage_key, payload)
    db.commit()
    body = {"document_id": plan.document.id, "version_id": plan.version.id}
    if plan.event is not None:
        body["version_no"] = plan.version.version_no
        body["change_event_id"] = plan.event.id
    return JSONResponse(body, status_code=201)


class PresignRequest(BaseModel):
    """A direct-to-storage upload, hashed by the dashboard before it asks.

    ``sha256`` is what the browser computed; the server does not take its word
    for it — ingest recomputes the digest over the stored bytes and refuses a
    mismatch (D-087).
    """

    filename: str
    sha256: str
    size_bytes: int
    product_id: int | None = None
    mime_type: str | None = None
    same_logical_document_id: int | None = None
    confirm_as_new_version: bool = False


@router.post("/api/documents/presign")
def presign_upload(
    request: Request, body: PresignRequest, db: Session = Depends(get_db)
):
    """Allocate the version and hand back a time-limited PUT URL for its key.

    The row is created before the bytes exist, so the object key is decided by
    the server and not by the browser. Nothing is parsed here; the S3
    ``ObjectCreated`` notification runs the ingest function, which recomputes
    sha256 before anything becomes evidence.
    """
    # Auth first: whether a bucket is configured is not something an
    # unauthenticated caller should be able to probe.
    principal = tenancy.get_principal(request, db)
    try:
        tenancy.require_write(principal)
    except ReviewError as exc:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

    settings = request.app.state.settings
    storage = request.app.state.storage
    presign = getattr(storage, "presign_put", None)
    if not callable(presign):
        # V0's local tree (and the whole test suite) has no URL to hand out.
        # The dashboard falls back to the multipart route rather than guessing.
        return JSONResponse(
            {
                "detail": "presigned uploads need object storage "
                "(S3_BUCKET is not configured)"
            },
            status_code=503,
        )

    digest = (body.sha256 or "").strip().lower()
    if len(digest) != 64 or any(char not in HEX_DIGITS for char in digest):
        return JSONResponse(
            {"detail": "sha256 must be 64 hexadecimal characters"}, status_code=400
        )
    if body.size_bytes <= 0:
        return JSONResponse({"detail": "size_bytes must be positive"}, status_code=400)
    if body.size_bytes > settings.max_upload_bytes:
        return JSONResponse(
            {
                "detail": f"file exceeds the {settings.max_upload_bytes} byte "
                "upload limit"
            },
            status_code=413,
        )

    filename = Path(body.filename or "upload.bin").name
    try:
        _require_product_for_upload(db, principal, body.product_id)
        plan = _plan_upload(
            db,
            principal,
            product_id=body.product_id,
            filename=filename,
            sha256=digest,
            mime_type=body.mime_type,
            same_logical_document_id=body.same_logical_document_id,
            confirm_as_new_version=body.confirm_as_new_version,
        )
    except ReviewError as exc:
        db.rollback()
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)

    if plan.kind != "created":
        db.rollback()
        return _plan_response(plan)

    url = presign(plan.version.storage_key, expires_in=settings.presign_expires_seconds)
    db.commit()
    payload = {
        "document_id": plan.document.id,
        "version_id": plan.version.id,
        "version_no": plan.version.version_no,
        "storage_key": plan.version.storage_key,
        "sha256": digest,
        "upload": {
            "method": "PUT",
            "url": url,
            "headers": {},
            "expires_in": settings.presign_expires_seconds,
        },
    }
    if plan.event is not None:
        payload["change_event_id"] = plan.event.id
    return JSONResponse(payload, status_code=201)


@router.get("/api/documents")
def list_documents(request: Request, db: Session = Depends(get_db)):
    principal = tenancy.get_principal(request, db)
    statement = select(Document).order_by(Document.id)
    if principal.scoped:
        statement = statement.where(
            Document.product_id.in_(tenancy.product_ids_for(principal))
        )
    documents = db.scalars(statement).all()
    return {
        "documents": [
            {
                "id": document.id,
                "product_id": document.product_id,
                "title": document.title,
                "doc_type": document.doc_type,
                "counterparty": document.counterparty,
                "relevance": document.relevance,
                "parked_reason": document.parked_reason,
                "language": document.language,
                "created_at": _iso(document.created_at),
                "versions": [_version_payload(version) for version in document.versions],
            }
            for document in documents
        ]
    }
