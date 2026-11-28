"""Provider JSIs (env-switched): the LLM provider and the judge.

The judge is always the deterministic RuleGrader — network-free support
assessment, no remote client (``specs/rag-pipeline.md``). The generative
provider is selected by ``LLM_PROFILE``.
"""

from __future__ import annotations

from backend.app.providers.judge import RuleGrader, get_judge
from backend.app.providers.llm import (
    MockLLM,
    OffLLM,
    OpenRouterLLM,
    get_llm_provider,
)

__all__ = [
    "MockLLM",
    "OffLLM",
    "OpenRouterLLM",
    "RuleGrader",
    "get_judge",
    "get_llm_provider",
]
