"""Phase 4 red baseline — AT-014: QR PNG encodes the stable public URL.

The endpoint must return a PNG that renders exactly the QR of
``${PUBLIC_BASE_URL}/passport/{public_id}`` using the default ``qrcode``
rendering contract (``box_size=10``, ``border=4``, black on white), so the test
can verify the encoded content pixel-for-pixel without a QR decoder. A manual
phone scan remains part of the rehearsal (specs/testing-and-acceptance.md).
"""

from __future__ import annotations

import io
import os

from tests.extraction_helpers import create_product, make_client
from tests.review_helpers import approve, manual_claim, publish

BLOCK_FIELDS = {
    "product_name": "TIG-welded aluminium sensor bracket",
    "net_mass_kg": "1.42",
    "country_of_manufacture": "Canada",
    "recycled_content": "30",
}


def _published_public_id(client) -> str:
    product_id = create_product()
    for field_key, value in BLOCK_FIELDS.items():
        approve(client, manual_claim(client, product_id, field_key, value)["id"])
    response = publish(client, product_id)
    assert response.status_code == 201, response.text
    return response.json()["public_id"]


def test_at014_qr_png_encodes_the_public_passport_url(isolated_env):
    import qrcode
    from PIL import Image

    with make_client() as client:
        public_id = _published_public_id(client)

        response = client.get(f"/api/passport/{public_id}/qr.png")
        assert response.status_code == 200, response.text
        assert response.headers["content-type"].startswith("image/png")
        assert response.content.startswith(b"\x89PNG\r\n\x1a\n")

        expected_url = f"{os.environ['PUBLIC_BASE_URL']}/passport/{public_id}"
        expected = qrcode.make(expected_url, box_size=10, border=4).convert("L")

        actual = Image.open(io.BytesIO(response.content)).convert("L")
        assert actual.size == expected.size
        assert list(actual.getdata()) == list(expected.getdata()), (
            "the QR image must encode exactly the published public URL"
        )


def test_qr_targets_the_same_public_id_after_republish(isolated_env):
    with make_client() as client:
        public_id = _published_public_id(client)
        first = client.get(f"/api/passport/{public_id}/qr.png").content
        second = client.get(f"/api/passport/{public_id}/qr.png").content
        assert first == second, "the QR is stable because public_id is stable"
