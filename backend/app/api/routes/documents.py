from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app import tenancy
from backend.app.models import ChangeEvent, Document, DocumentVersion, Product
from backend.app.review import ReviewError

router = APIRouter()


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


def _store_version(
    request: Request,
    db: Session,
    document: Document,
    payload: bytes,
    filename: str,
    mime_type: str | None,
    version_no: int,
    sha256: str,
) -> DocumentVersion:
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
    storage_key = f"{object_prefix}/{version.id}_{filename}"
    version.storage_key = storage_key
    # The key, not a filesystem path: local UPLOAD_DIR or the private bucket,
    # chosen by configuration (D-085).
    request.app.state.storage.write(storage_key, payload)
    return version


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

    # Uploads land in one tenant's corpus: the product must be theirs, and a
    # scoped caller must name one (an unowned document could belong to nobody).
    if product_id is not None:
        try:
            tenancy.owned_product(db, principal, product_id)
        except ReviewError as exc:
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
    elif principal.scoped:
        return JSONResponse(
            {"detail": "product_id is required: uploads belong to a product"},
            status_code=400,
        )

    duplicate = select(DocumentVersion).where(DocumentVersion.sha256 == sha256)
    if principal.scoped:
        # Never answer "already ingested" for another tenant's file: that would
        # confirm their corpus exists.
        duplicate = duplicate.join(
            Document, Document.id == DocumentVersion.document_id
        ).where(Document.product_id.in_(tenancy.product_ids_for(principal)))
    existing = db.scalars(duplicate).first()
    if existing is not None:
        return JSONResponse({"result": "already_ingested"}, status_code=200)

    filename = Path(file.filename or "upload.bin").name
    title = Path(filename).stem or filename

    # A human confirms the version pairing; nothing is merged silently (R2).
    if confirm_as_new_version and same_logical_document_id is not None:
        try:
            document = tenancy.owned_document(
                db, principal, int(same_logical_document_id)
            )
        except ReviewError as exc:
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        latest = db.scalars(
            select(DocumentVersion)
            .where(DocumentVersion.document_id == document.id)
            .order_by(DocumentVersion.version_no.desc(), DocumentVersion.id.desc())
        ).first()
        version = _store_version(
            request,
            db,
            document,
            payload,
            filename,
            file.content_type,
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
        db.commit()
        return JSONResponse(
            {
                "document_id": document.id,
                "version_id": version.id,
                "version_no": version.version_no,
                "change_event_id": event.id,
            },
            status_code=201,
        )

    matches = _matching_documents(db, title, product_id)
    if matches:
        return JSONResponse(
            {
                "result": "needs_confirmation",
                "matched_documents": [_document_summary(document) for document in matches],
            },
            status_code=200,
        )

    document = Document(product_id=product_id, title=title)
    db.add(document)
    db.flush()

    version = _store_version(
        request, db, document, payload, filename, file.content_type, 1, sha256
    )
    db.commit()
    return JSONResponse(
        {"document_id": document.id, "version_id": version.id}, status_code=201
    )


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
