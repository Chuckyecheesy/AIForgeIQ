"""OpenRouter structured extraction behind the ``LLMProvider`` interface.

Covers the provider contract (request shape, strict schema, provenance binding,
field allow-list, gap handling, outage fallback), settings resolution, parity
with the deterministic extractor, and one end-to-end ingestion through the real
pipeline with a mocked HTTP transport (``docs/decisions-log.md`` D-021).
"""

from __future__ import annotations

import json

import httpx
import pytest

from tests.extraction_helpers import (
    claims,
    create_product,
    make_client,
    process,
    upload,
    wait_for_claims,
    wait_for_versions,
)

UNITS = [
    {
        "id": 7,
        "text": "Product specification\nMass: 1.42 kg\nRecycled content (typical): 30 %",
        "locator_type": "page",
        "locator": {"page": 1},
    },
    {
        "id": 9,
        "text": "Contenu recyclé / typique / 30 %",
        "locator_type": "page",
        "locator": {"page": 1},
    },
]


def _provider(handler, *, model="openai/gpt-6-luna"):
    from backend.app.providers.llm import OpenRouterLLM

    captured: dict = {}

    def wrapped(request):
        captured["request"] = request
        captured["body"] = json.loads(request.content)
        return handler(request)

    client = httpx.Client(transport=httpx.MockTransport(wrapped))
    provider = OpenRouterLLM(
        api_key="test-key", model=model, base_url="https://openrouter.test/api/v1", client=client
    )
    return provider, captured


def _completion(payload: dict) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": json.dumps(payload)}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20},
        },
    )


def test_fractional_recycled_content_is_normalized_to_percent():
    """The draft's 0.3 must become 30, exactly as the rule extractor does."""
    provider, _ = _provider(
        lambda request: _completion(
            {
                "claims": [
                    {
                        "field_key": "recycled_content",
                        "value": 0.3,
                        "unit": None,
                        "evidence_scope": "supplier_typical",
                        "evidence_unit_id": 9,
                        "raw_value": "0.3",
                        "is_gap": False,
                        "gap_reason": None,
                    },
                    {
                        "field_key": "recycled_content",
                        "value": 30,
                        "unit": "%",
                        "evidence_scope": "supplier_typical",
                        "evidence_unit_id": 7,
                        "raw_value": "Recycled content (typical): 30 %",
                        "is_gap": False,
                        "gap_reason": None,
                    },
                ]
            }
        )
    )

    candidates = provider.extract_claims(UNITS, part_number="AMB-230")

    assert [candidate["value"] for candidate in candidates] == [30, 30]
    assert {candidate["unit"] for candidate in candidates} == {"%"}
    assert all(candidate["raw_value"] for candidate in candidates)


def test_requests_a_strict_schema_over_the_dpp_fields():
    provider, captured = _provider(
        lambda request: _completion(
            {
                "claims": [
                    {
                        "field_key": "net_mass_kg",
                        "value": 1.42,
                        "unit": "kg",
                        "evidence_scope": "product_level",
                        "evidence_unit_id": 7,
                        "raw_value": "Mass: 1.42 kg",
                        "is_gap": False,
                        "gap_reason": None,
                    }
                ]
            }
        )
    )

    candidates = provider.extract_claims(UNITS, part_number="AMB-230", doc_type="spec_sheet")

    body = captured["body"]
    assert captured["request"].url.path.endswith("/chat/completions")
    assert captured["request"].headers["authorization"] == "Bearer test-key"
    assert body["model"] == "openai/gpt-6-luna"
    assert body["temperature"] == 0
    schema = body["response_format"]["json_schema"]
    assert body["response_format"]["type"] == "json_schema"
    assert schema["strict"] is True
    assert "net_mass_kg" in schema["schema"]["properties"]["claims"]["items"]["properties"][
        "field_key"
    ]["enum"]
    assert body["provider"] == {"require_parameters": True}
    # Extraction is transcription-shaped: reasoning is off unless asked for.
    assert body["reasoning"] == {"enabled": False}
    # Evidence travels as data, and the part number scopes the extraction.
    user_content = body["messages"][1]["content"]
    assert "<evidence_units>" in user_content
    assert "AMB-230" in user_content
    assert "1.42 kg" in user_content

    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate["field_key"] == "net_mass_kg"
    assert candidate["value"] == 1.42
    assert candidate["unit"] == "kg"
    assert candidate["evidence_scope"] == "product_level"
    assert candidate["evidence_unit"]["id"] == 7
    assert candidate["is_gap"] is False
    assert provider.degraded is False
    assert provider.last_usage == {"prompt_tokens": 100, "completion_tokens": 20}


def test_drops_unknown_fields_and_evidence_units_it_was_not_given():
    provider, _ = _provider(
        lambda request: _completion(
            {
                "claims": [
                    {
                        "field_key": "made_up_field",
                        "value": "invented",
                        "unit": None,
                        "evidence_scope": "product_level",
                        "evidence_unit_id": 7,
                        "raw_value": "invented",
                        "is_gap": False,
                        "gap_reason": None,
                    },
                    {
                        "field_key": "net_mass_kg",
                        "value": 9.99,
                        "unit": "kg",
                        "evidence_scope": "product_level",
                        "evidence_unit_id": 999,
                        "raw_value": "9.99 kg",
                        "is_gap": False,
                        "gap_reason": None,
                    },
                    {
                        "field_key": "recycled_content",
                        "value": 30,
                        "unit": "%",
                        "evidence_scope": "supplier_typical",
                        "evidence_unit_id": 9,
                        "raw_value": "Contenu recyclé / typique / 30 %",
                        "is_gap": False,
                        "gap_reason": None,
                    },
                ]
            }
        )
    )

    candidates = provider.extract_claims(UNITS, part_number="AMB-230")

    assert [c["field_key"] for c in candidates] == ["recycled_content"]
    assert candidates[0]["evidence_unit"]["id"] == 9
    assert candidates[0]["evidence_scope"] == "supplier_typical"


def test_gap_signal_is_never_a_claim_value():
    provider, _ = _provider(
        lambda request: _completion(
            {
                "claims": [
                    {
                        "field_key": "carbon_footprint_per_part",
                        "value": None,
                        "unit": None,
                        "evidence_scope": "unknown",
                        "evidence_unit_id": 7,
                        "raw_value": "[TBD]",
                        "is_gap": True,
                        "gap_reason": "placeholder value: '[TBD]'",
                    }
                ]
            }
        )
    )

    candidates = provider.extract_claims(UNITS, part_number="AMB-230")

    assert len(candidates) == 1
    assert candidates[0]["is_gap"] is True
    assert candidates[0]["value"] is None
    assert candidates[0]["evidence_scope"] == "unknown"


def test_a_null_value_without_the_gap_flag_still_becomes_a_gap():
    provider, _ = _provider(
        lambda request: _completion(
            {
                "claims": [
                    {
                        "field_key": "substances_of_concern",
                        "value": None,
                        "unit": None,
                        "evidence_scope": "product_level",
                        "evidence_unit_id": 7,
                        "raw_value": "",
                        "is_gap": False,
                        "gap_reason": None,
                    }
                ]
            }
        )
    )

    candidates = provider.extract_claims(UNITS, part_number="AMB-230")

    assert candidates[0]["is_gap"] is True
    assert candidates[0]["value"] is None


def test_retries_without_require_parameters_when_no_host_advertises_the_schema():
    bodies: list[dict] = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        if len(bodies) == 1:
            return httpx.Response(
                404,
                json={
                    "error": {
                        "message": "No endpoints found that can handle the requested parameters.",
                        "code": 404,
                    }
                },
            )
        return _completion(
            {
                "claims": [
                    {
                        "field_key": "net_mass_kg",
                        "value": 1.42,
                        "unit": "kg",
                        "evidence_scope": "product_level",
                        "evidence_unit_id": 7,
                        "raw_value": "Mass: 1.42 kg",
                        "is_gap": False,
                        "gap_reason": None,
                    }
                ]
            }
        )

    provider, _ = _provider(handler)
    candidates = provider.extract_claims(UNITS, part_number="AMB-230")

    assert len(bodies) == 2, "one guarded retry, not a silent fallback"
    assert bodies[0].get("provider") == {"require_parameters": True}
    assert "provider" not in bodies[1]
    assert provider.degraded is False
    assert [c["field_key"] for c in candidates] == ["net_mass_kg"]


def test_provider_outage_falls_back_to_the_deterministic_extractor():
    provider, _ = _provider(lambda request: httpx.Response(503, text="upstream down"))

    candidates = provider.extract_claims(UNITS, part_number="AMB-230", doc_type="spec_sheet")

    assert provider.degraded is True
    assert "503" in (provider.last_error or "")
    fields = {candidate["field_key"] for candidate in candidates}
    assert "net_mass_kg" in fields, "the offline extractor keeps ingestion usable"
    assert "recycled_content" in fields


def test_non_json_completion_falls_back_instead_of_fabricating_claims():
    provider, _ = _provider(
        lambda request: httpx.Response(
            200, json={"choices": [{"message": {"content": "```json\n{}\n```"}}]}
        )
    )

    candidates = provider.extract_claims(UNITS, part_number="AMB-230")

    assert provider.degraded is True
    assert candidates, "fallback still yields the deterministic candidates"
    assert all(c["evidence_unit"]["id"] in {7, 9} for c in candidates)


def test_candidate_shape_matches_the_deterministic_provider():
    from backend.app.providers.llm import MockLLM

    provider, _ = _provider(
        lambda request: _completion(
            {
                "claims": [
                    {
                        "field_key": "net_mass_kg",
                        "value": 1.42,
                        "unit": "kg",
                        "evidence_scope": "product_level",
                        "evidence_unit_id": 7,
                        "raw_value": "Mass: 1.42 kg",
                        "is_gap": False,
                        "gap_reason": None,
                    }
                ]
            }
        )
    )

    remote = provider.extract_claims(UNITS, part_number="AMB-230")
    local = MockLLM().extract_claims(UNITS, part_number="AMB-230")

    assert remote and local
    assert set(remote[0]) == set(local[0]), "both providers must satisfy linking.create_claims"
    # The provider returns the claim it was told to return; the deterministic
    # extractor finds the same field in the same text.
    assert {c["field_key"] for c in remote} <= {c["field_key"] for c in local}


def test_field_glossary_matches_the_dpp_field_set():
    from backend.app.providers.llm import FIELD_KEYS
    from backend.app.review import FIELD_BLOCKS

    assert set(FIELD_KEYS) == set(FIELD_BLOCKS)


def test_openrouter_profile_without_a_key_skips_extraction():
    from backend.app.config import Settings
    from backend.app.providers.llm import OffLLM, get_llm_provider

    settings = Settings(_env_file=None, llm_profile="openrouter", openrouter_api_key=None)
    assert isinstance(get_llm_provider(settings), OffLLM)


def test_reasoning_can_be_enabled_by_configuration():
    from backend.app.config import Settings
    from backend.app.providers.llm import OpenRouterLLM

    provider = OpenRouterLLM(
        api_key="k", model="qwen/qwen3.8-27b", reasoning_enabled=True
    )
    body = provider._request_body(UNITS, "AMB-230", "spec_sheet")
    assert body["reasoning"] == {"enabled": True}

    settings = Settings(
        _env_file=None,
        llm_profile="openrouter",
        openrouter_api_key="k",
        openrouter_reasoning_enabled=True,
    )
    from backend.app.providers.llm import get_llm_provider

    assert get_llm_provider(settings).reasoning_enabled is True


def test_openrouter_profile_uses_the_configured_model():
    from backend.app.config import Settings
    from backend.app.providers.llm import OpenRouterLLM, get_llm_provider

    settings = Settings(
        _env_file=None,
        llm_profile="openrouter",
        openrouter_api_key="k",
        openrouter_model="anthropic/claude-haiku-5.5",
        openrouter_reasoning_enabled=False,
    )
    provider = get_llm_provider(settings)
    assert isinstance(provider, OpenRouterLLM)
    assert provider.model == "anthropic/claude-haiku-5.5"


def test_mock_and_off_profiles_are_unchanged():
    from backend.app.config import Settings
    from backend.app.providers.llm import MockLLM, OffLLM, get_llm_provider

    assert isinstance(get_llm_provider(Settings(_env_file=None, llm_profile="mock")), MockLLM)
    assert isinstance(get_llm_provider(Settings(_env_file=None, llm_profile="off")), OffLLM)


def test_ingestion_uses_the_openrouter_provider_end_to_end(isolated_env):
    """The pipeline carries real provider output into claims, with provenance."""
    from fastapi.testclient import TestClient

    from backend.app.config import Settings
    from backend.app.main import create_app
    from backend.app.providers.llm import OpenRouterLLM
    from tests.fixtures.make_fixtures import make_all

    make_all(isolated_env / "fixtures")

    app = create_app(
        Settings(_env_file=None, llm_profile="openrouter", openrouter_api_key="test-key")
    )
    provider = app.state.llm_provider
    assert isinstance(provider, OpenRouterLLM)

    seen: dict = {}

    def handler(request):
        body = json.loads(request.content)
        content = body["messages"][1]["content"]
        units = json.loads(content.split("<evidence_units>\n", 1)[1].split("\n</evidence_units>")[0])
        unit = units[0]
        seen["unit_id"] = unit["id"]
        return _completion(
            {
                "claims": [
                    {
                        "field_key": "net_mass_kg",
                        "value": 1.42,
                        "unit": "kg",
                        "evidence_scope": "product_level",
                        "evidence_unit_id": unit["id"],
                        "raw_value": "Mass: 1.42 kg",
                        "is_gap": False,
                        "gap_reason": None,
                    }
                ]
            }
        )

    provider.client = httpx.Client(transport=httpx.MockTransport(handler))

    with TestClient(app) as client:
        product_id = create_product()
        upload(client, isolated_env / "fixtures" / "product_spec_sheet.pdf", product_id)
        queued = process(client, product_id)
        wait_for_versions(client, queued)
        found = wait_for_claims(client, product_id)

    assert provider.degraded is False
    mass = [claim for claim in found if claim["field_key"] == "net_mass_kg"]
    assert mass, "the provider's claim must reach the review queue"
    claim = mass[0]
    assert claim["origin"] == "llm"
    assert claim["status"] == "extracted", "extraction never produces a verified claim"
    assert claim["extraction_meta"]["evidence_unit_id"] == seen["unit_id"]
    assert claim["evidence_ids"], "the claim links the evidence unit it came from"
