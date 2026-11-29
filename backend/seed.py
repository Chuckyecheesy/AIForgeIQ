"""Seed the demo tenant: one manufacturer and one product — no documents.

Documents are never fabricated here. The demo corpus arrives through
``POST /api/documents/upload``, and a seeded stand-in that shares a real corpus
file's logical title would make that very first upload answer
``needs_confirmation`` — asking the operator to pair two versions of a document
they never uploaded twice (``docs/decisions-log.md`` D-020).
"""

import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import Settings
from backend.app.db import make_engine
from backend.app.models import Manufacturer, Product
from backend.app.schema import upgrade_to_head

MANUFACTURER_NAME = "Avonbrook Precision Works (Example) Inc."
MANUFACTURER_ADDRESS = "77 Millrace Industrial Road, Stratford, ON N5A 9Z9, Canada"
PRODUCT_PART_NUMBER = "AMB-230"
PRODUCT_CUSTOMER_PART_NUMBER = "LH-SB-0230"
PRODUCT_NAME = "TIG-welded aluminium sensor bracket"


def run_seed(settings=None):
    settings = settings or Settings()
    upgrade_to_head(settings.database_path)
    engine = make_engine(settings.database_path, database_url=settings.database_url)

    with Session(engine) as session:
        manufacturer = session.scalars(select(Manufacturer)).first()
        if manufacturer is None:
            manufacturer = Manufacturer(
                name=MANUFACTURER_NAME, legal_address=MANUFACTURER_ADDRESS
            )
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

        session.commit()
    engine.dispose()


if __name__ == "__main__":
    run_seed()
