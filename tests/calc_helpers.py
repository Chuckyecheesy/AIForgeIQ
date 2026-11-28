"""Shared helpers for the reconciliation + calculation suites (AT-020…AT-032).

Service-level helpers talk to the same on-disk SQLite the TestClient uses, so a
test can create claims directly and then exercise the deterministic services
(``reconciliation.assess_new_claim``, ``calculations.recalculate_product``)
without going through the ingestion graph.
"""

from __future__ import annotations

import os

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.models import (
    Claim,
    ClaimEvidence,
    ClaimStatusHistory,
    Document,
    DocumentVersion,
    Product,
)


def db_session():
    engine = create_engine("sqlite:///" + os.environ["DATABASE_PATH"])
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    return factory()


def ensure_schema():
    from backend.app.models import Base

    engine = create_engine("sqlite:///" + os.environ["DATABASE_PATH"])
    Base.metadata.create_all(engine)


def _product(session) -> Product:
    return session.get(Product, 1)


def add_claim(
    session,
    product_id: int,
    field_key: str,
    value,
    *,
    unit: str | None = None,
    scope: str = "product_level",
    status: str = "extracted",
    origin: str = "llm",
    currency: str | None = None,
    country: str | None = None,
    doc_type: str | None = None,
    version_id: int | None = None,
) -> Claim:
    claim = Claim(
        product_id=product_id,
        field_key=field_key,
        value=value,
        unit=unit,
        evidence_scope=scope,
        status=status,
        verification_status=status,
        origin=origin,
        edited_by_operator=False,
        currency=currency,
        country=country,
        extraction_meta={"doc_type": doc_type} if doc_type else {},
        source_document_version_id=version_id,
    )
    session.add(claim)
    session.flush()
    session.add(
        ClaimStatusHistory(
            claim_id=claim.id,
            from_status=None,
            to_status=status,
            reason={"code": "test_seed"},
        )
    )
    session.commit()
    return claim


def add_document_version(session, product_id: int, title: str, *, created=None, received=None):
    document = Document(product_id=product_id, title=title)
    session.add(document)
    session.flush()
    version = DocumentVersion(
        document_id=document.id,
        version_no=1,
        sha256=(title + str(id(document))).encode().hex()[:64].ljust(64, "0"),
        storage_key=f"test_{document.id}.pdf",
        ingest_status="complete",
        doc_creation_date=created,
        doc_received_date=received,
        original_filename=f"{title}.pdf",
    )
    session.add(version)
    session.commit()
    return version