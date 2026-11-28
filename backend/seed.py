import secrets
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import Settings
from backend.app.db import make_engine
from backend.app.models import Base, Document, DocumentVersion, Manufacturer, Product

MANUFACTURER_NAME = "Avonbrook Precision Works (Example) Inc."
MANUFACTURER_ADDRESS = "77 Millrace Industrial Road, Stratford, ON N5A 9Z9, Canada"
PRODUCT_PART_NUMBER = "AMB-230"
PRODUCT_CUSTOMER_PART_NUMBER = "LH-SB-0230"
PRODUCT_NAME = "TIG-welded aluminium sensor bracket"

FIXTURE_DOCUMENTS = [
    (
        "supplier_declaration_v1.pdf",
        b"AIForgeIQ SYNTHETIC FIXTURE - supplier declaration v1 - recycled content 35 % "
        + b"- AT-002/007/008 fixture story - not real product data\n",
    ),
    (
        "product_spec_sheet.pdf",
        b"AIForgeIQ SYNTHETIC FIXTURE - AMB-230 product spec sheet - net mass 1.42 kg "
        + b"- placeholder for tests/fixtures/make_fixtures.py (P7)\n",
    ),
    (
        "manufacturing_record.xlsx",
        b"AIForgeIQ SYNTHETIC FIXTURE - manufacturing record - placeholder for "
        + b"tests/fixtures/make_fixtures.py (P7)\n",
    ),
]


def run_seed(settings=None):
    settings = settings or Settings()
    engine = make_engine(settings.database_path)
    Base.metadata.create_all(bind=engine)
    upload_root = Path(settings.upload_dir) / "seed"
    upload_root.mkdir(parents=True, exist_ok=True)

    with Session(engine) as session:
        manufacturer = session.scalars(select(Manufacturer)).first()
        if manufacturer is None:
            manufacturer = Manufacturer(name=MANUFACTURER_NAME, legal_address=MANUFACTURER_ADDRESS)
            session.add(manufacturer)
            session.flush()

        product = session.scalars(select(Product)).first()
        if product is None:
            product = Product(
                manufacturer_id=manufacturer.id,
                part_number=PRODUCT_PART_NUMBER,
                customer_part_number=PRODUCT_CUSTOMER_PART_NUMBER,
                name=PRODUCT_NAME,
                public_id=secrets.token_urlsafe(16),
            )
            session.add(product)
            session.flush()

        for filename, content in FIXTURE_DOCUMENTS:
            import hashlib

            sha256 = hashlib.sha256(content).hexdigest()
            existing = session.scalars(
                select(DocumentVersion).where(DocumentVersion.sha256 == sha256)
            ).first()
            if existing is not None:
                continue

            document = Document(
                product_id=product.id,
                title=Path(filename).stem,
                doc_type=None,
                relevance="relevant",
            )
            session.add(document)
            session.flush()

            version = DocumentVersion(
                document_id=document.id,
                version_no=1,
                sha256=sha256,
                storage_key=f"seed/{filename}",
                ingest_status="queued",
            )
            session.add(version)
            (upload_root / filename).write_bytes(content)

        session.commit()
    engine.dispose()


if __name__ == "__main__":
    run_seed()
