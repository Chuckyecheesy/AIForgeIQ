"""Postgres parity smoke: the V0 vertical slice over HTTP (V1.1b gate, D-072).

Opt-in: runs only when ``TEST_POSTGRES_URL`` is set, which the conftest fixture
uses both to migrate and to point the app at the same database. Without it the
suite stays on SQLite, so a default run needs no credentials.

Why this file exists: most V0/V1.1 suites seed through raw ``sqlite3`` helpers,
so they cannot run against Postgres by construction. This one stays on public
surfaces — the ORM for a tenant and a product, the API for everything else — and
therefore exercises the dialect on the paths that matter: JSON claim values,
server-side defaults, the publish gate and the public projection.
"""

from __future__ import annotations

import os

import pytest

from backend.app.models import Manufacturer, Product
from tests.extraction_helpers import make_client
from tests.review_helpers import approve, manual_claim, publish

pytestmark = pytest.mark.skipif(
    not os.environ.get("TEST_POSTGRES_URL"),
    reason="opt-in: set TEST_POSTGRES_URL to run against Postgres",
)

FIELDS = {
    "product_name": "TIG-welded aluminium sensor bracket",
    "net_mass_kg": "1.42",
    "country_of_manufacture": "Canada",
    "recycled_content": "30",
}


def _tenant_product(client, part_number="PG-1") -> int:
    """A manufacturer and a product through the ORM, the same rows a seed makes."""
    session = client.app.state.session_factory()
    try:
        manufacturer = Manufacturer(name="Postgres Parity Co")
        session.add(manufacturer)
        session.flush()
        product = Product(
            manufacturer_id=manufacturer.id,
            part_number=part_number,
            name="Postgres parity bracket",
            public_id="pg-parity",
        )
        session.add(product)
        session.commit()
        return int(product.id)
    finally:
        session.close()


def test_the_v0_slice_serves_on_postgres():
    with make_client() as client:
        # The guard that makes this file meaningful: if configuration fell back
        # to SQLite, the assertions below would prove nothing about Postgres.
        assert client.app.state.engine.dialect.name == "postgresql"

        product_id = _tenant_product(client)

        for field_key, value in FIELDS.items():
            claim = manual_claim(client, product_id, field_key, value)
            approve(client, claim["id"])

        published = publish(client, product_id)
        assert published.status_code in (200, 201), published.text
        body = published.json()
        public_id = body["public_id"]
        assert body["version_no"] == 1

        # The public projection reads back from Postgres JSON exactly as stored.
        passport = client.get(f"/api/passport/{public_id}")
        assert passport.status_code == 200, passport.text
        payload = passport.json()
        assert payload["product"]["part_number"] == "PG-1"
        assert payload["blocks"]["identity"]["fields"]["product_name"]["value"] == (
            FIELDS["product_name"]
        )
        # Four verified fields out of the DPP set: partial by design, and the
        # percentage has to come back from stored JSON rather than a default.
        assert 0 < payload["completeness_pct"] < 100

        # Republication keeps the stable id and increments the version, which is a
        # read-modify-write across the snapshot table.
        again = publish(client, product_id)
        assert again.status_code in (200, 201), again.text
        assert again.json()["public_id"] == public_id
        assert again.json()["version_no"] == 2
