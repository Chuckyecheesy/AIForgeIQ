"""Provider JSIs (env-switched): the LLM provider and the judge.

Jev sits behind the same ``judge`` interface but is never initialized here:
the TypeSafe AI contract is unverified, so ``JEV_PROFILE=jev`` degrades to the
deterministic RuleGrader (``specs/rag-pipeline.md``, ``docs/decisions-log.md``
D-010/D-013). ``JEV_PROFILE=rule`` or the whole ``JEV_*`` family unset always
yields RuleGrader with no remote client constructed.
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
