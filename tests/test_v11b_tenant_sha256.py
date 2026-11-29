"""Version uniqueness is per tenant (AT-017, D-075).

V0's rule was "same bytes = same version" globally. That is right for one
manufacturer and wrong for several: the same supplier certificate can sit
legitimately in two corpora, while one manufacturer must not hold it twice.

The tests drive both layers on purpose — the API says "already ingested" only
inside the caller's own corpus, and the database refuses a duplicate row for the
same tenant while accepting it for another.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from backend.app.authn import TokenClaims, TokenError, build_resolver
from backend.app.config import Settings
from backend.app.main import create_app
from backend.app.models import Document, DocumentVersion, Manufacturer, Membership, Product

PDF = b"%PDF-1.4\nidentical supplier certificate bytes\n%%EOF\n"

CLAIMS = {
    "token-a": TokenClaims("subject-a", "a@example.com"),
    "token-b": TokenClaims("subject-b", "b@example.com"),
}


def _verify(token: str) -> TokenClaims:
    try:
        return CLAIMS[token]
    except KeyError:
        raise TokenError("unknown token") from None


def _auth(token: str) -> dict:
    return {"authorization": f"Bearer {token}"}


@pytest.fixture
def client():
    # Enforced mode pairs with a provider (D-100); the resolver below is local.
    app = create_app(
        Settings(
            _env_file=None,
            tenancy_mode="enforced",
            supabase_url="https://example.supabase.co",
        )
    )
    app.state.principal_resolver = build_resolver(app.state.session_factory, _verify)
    with TestClient(app) as test_client:
        yield test_client


def _seed(client) -> dict[str, tuple[int, int]]:
    """Two manufacturers, each with one membership and one product."""
    session = client.app.state.session_factory()
    try:
        owners: dict[str, tuple[int, int]] = {}
        for key, name in (("a", "Tenant Alpha"), ("b", "Tenant Beta")):
            manufacturer = Manufacturer(name=name)
            session.add(manufacturer)
            session.flush()
            session.add(
                Membership(
                    user_subject=f"subject-{key}",
                    manufacturer_id=manufacturer.id,
                    role="manufacturer-admin",
                    email=f"{key}@example.com",
                )
            )
            product = Product(
                manufacturer_id=manufacturer.id,
                part_number=f"PN-{key.upper()}",
                name=f"{name} bracket",
            )
            session.add(product)
            session.flush()
            owners[key] = (int(manufacturer.id), int(product.id))
        session.commit()
        return owners
    finally:
        session.close()


def _upload(client, token: str, product_id: int, payload: bytes = PDF):
    return client.post(
        "/api/documents/upload",
        headers=_auth(token),
        files={"file": ("supplier-certificate.pdf", payload)},
        data={"product_id": str(product_id)},
    )


def test_two_tenants_may_store_the_same_bytes(client):
    owners = _seed(client)

    first = _upload(client, "token-a", owners["a"][1])
    second = _upload(client, "token-b", owners["b"][1])

    assert first.status_code == 201, first.text
    assert second.status_code == 201, second.text
    assert first.json()["document_id"] != second.json()["document_id"]

    # Bytes are tenant-prefixed on disk (D-076): each corpus owns its prefix and
    # the same file lands in two distinct objects.
    keys = {}
    for ledger, token in ((owners["a"][0], "token-a"), (owners["b"][0], "token-b")):
        documents = client.get("/api/documents", headers=_auth(token)).json()["documents"]
        storage_key = documents[0]["versions"][0]["storage_key"]
        assert storage_key.startswith(f"{ledger}/"), storage_key
        keys[ledger] = storage_key
    assert len(set(keys.values())) == 2
    upload_dir = Path(client.app.state.upload_dir)
    assert (upload_dir / keys[owners["a"][0]]).is_file()
    assert (upload_dir / keys[owners["b"][0]]).is_file()


def test_one_tenant_cannot_store_the_same_bytes_twice(client):
    owners = _seed(client)

    first = _upload(client, "token-a", owners["a"][1])
    assert first.status_code == 201, first.text

    again = _upload(client, "token-a", owners["a"][1])
    assert again.status_code == 200, again.text
    assert again.json() == {"result": "already_ingested"}

    documents = client.get("/api/documents", headers=_auth("token-a"))
    assert documents.status_code == 200, documents.text
    versions = [
        version
        for document in documents.json()["documents"]
        for version in document["versions"]
    ]
    assert len(versions) == 1


def test_the_database_enforces_the_scoped_constraint(client):
    owners = _seed(client)
    session = client.app.state.session_factory()
    try:
        documents = {}
        for key in ("a", "b"):
            document = Document(product_id=owners[key][1], title="Same file")
            session.add(document)
            session.flush()
            documents[key] = document

        session.add(
            DocumentVersion(
                document_id=documents["a"].id,
                manufacturer_id=owners["a"][0],
                version_no=1,
                sha256="0" * 64,
                storage_key="a.pdf",
            )
        )
        session.commit()

        # Same tenant, same bytes: the row is refused by the database, not only
        # by the route's duplicate check.
        session.add(
            DocumentVersion(
                document_id=documents["a"].id,
                manufacturer_id=owners["a"][0],
                version_no=2,
                sha256="0" * 64,
                storage_key="a-again.pdf",
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()

        # Another tenant, same bytes: accepted.
        session.add(
            DocumentVersion(
                document_id=documents["b"].id,
                manufacturer_id=owners["b"][0],
                version_no=1,
                sha256="0" * 64,
                storage_key="b.pdf",
            )
        )
        session.commit()
    finally:
        session.close()
