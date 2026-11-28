from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import Document, DocumentVersion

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


@router.post("/api/documents/upload")
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    product_id: int | None = Form(None),
    db: Session = Depends(get_db),
):
    payload = await file.read()
    sha256 = hashlib.sha256(payload).hexdigest()

    existing = db.scalars(
        select(DocumentVersion).where(DocumentVersion.sha256 == sha256)
    ).first()
    if existing is not None:
        return JSONResponse({"result": "already_ingested"}, status_code=200)

    filename = Path(file.filename or "upload.bin").name
    title = Path(filename).stem or filename

    document = Document(product_id=product_id, title=title)
    db.add(document)
    db.flush()

    version = DocumentVersion(
        document_id=document.id,
        version_no=1,
        sha256=sha256,
        storage_key="",
        mime_type=file.content_type,
        ingest_status="queued",
    )
    db.add(version)
    db.flush()

    storage_key = f"{version.id}_{filename}"
    version.storage_key = storage_key
    storage_path = Path(request.app.state.upload_dir) / storage_key
    storage_path.parent.mkdir(parents=True, exist_ok=True)
    storage_path.write_bytes(payload)

    db.commit()
    return JSONResponse(
        {"document_id": document.id, "version_id": version.id}, status_code=201
    )


@router.get("/api/documents")
def list_documents(db: Session = Depends(get_db)):
    documents = db.scalars(select(Document).order_by(Document.id)).all()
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
