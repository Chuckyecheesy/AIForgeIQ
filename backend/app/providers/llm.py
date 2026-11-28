"""LLM provider in the ``LLMProvider`` position (env-switched).

``mock`` (default) is deterministic and offline: it produces candidate claims
from labelled evidence text via the rule-based extractor, so the whole
ingestion graph is testable without a network. ``off`` skips auto-extraction;
the manual claim-entry path owns that degraded mode.

``openrouter`` is not wired yet: P3 ships the deterministic profile and the
contract-tested pipeline. Selecting OpenRouter logs a warning and degrades to
``off`` rather than silently fabricating claims with a stub model.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


class MockLLM:
    """Deterministic structured extraction (offline, same input ⇒ same output)."""

    name = "mock"
    available = True

    def extract_claims(self, units, *, part_number=None, doc_type=None):
        from backend.app.ingestion.extraction import extract_candidates

        return extract_candidates(
            units, product_part_number=part_number, doc_type=doc_type
        )


class OffLLM:
    """No generative provider: auto-extraction is skipped (manual entry path)."""

    name = "off"
    available = False

    def extract_claims(self, units, *, part_number=None, doc_type=None):
        return []


def get_llm_provider(settings):
    profile = getattr(settings, "llm_profile", "mock")
    if profile == "mock":
        return MockLLM()
    if profile == "openrouter":
        logger.warning(
            "LLM_PROFILE=openrouter: OpenRouter structured extraction is not wired "
            "in this phase; skipping auto-extraction (manual claim entry remains available)"
        )
        return OffLLM()
    return OffLLM()
