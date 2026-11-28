"""External web research layer (Nimbleway WebRouter).

``WebResearchService`` acquires external sources (regulations, tariff/origin
guidance, environmental and DPP rules) and stores each page as immutable
evidence with its URL, retrieval timestamp, content hash and char offsets. It
never writes a claim, approves one, or publishes anything.

Default profile is ``WEB_RESEARCH_PROFILE=off``: no ``web_router`` import, no
HTTP client, no remote call. ``webrouter`` enables the live provider.
See ``specs/web-research.md`` and ``docs/decisions-log.md`` D-027.
"""

from __future__ import annotations

from backend.app.research.claims import create_claim_from_source, research_source_for
from backend.app.research.providers import (
    ExtractOutcome,
    OffWebResearchProvider,
    ResearchDocument,
    ResearchProviderError,
    ResearchProviderUnavailable,
    SearchHit,
    WebResearchProvider,
    WebRouterResearchProvider,
    get_web_research_provider,
    selectable_backends,
)
from backend.app.research.service import (
    MAX_RESULTS_LIMIT,
    TOPICS,
    WEB_DOC_TYPE,
    WebResearchService,
    build_index_units,
    iter_chunks,
)

__all__ = [
    "MAX_RESULTS_LIMIT",
    "TOPICS",
    "WEB_DOC_TYPE",
    "ExtractOutcome",
    "OffWebResearchProvider",
    "ResearchDocument",
    "ResearchProviderError",
    "ResearchProviderUnavailable",
    "SearchHit",
    "WebResearchProvider",
    "WebResearchService",
    "WebRouterResearchProvider",
    "build_index_units",
    "create_claim_from_source",
    "get_web_research_provider",
    "iter_chunks",
    "research_source_for",
    "selectable_backends",
]
