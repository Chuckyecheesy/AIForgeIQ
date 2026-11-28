"""ContextSelector — deterministic whole-unit context assembly for Standard RAG.

Greedily selects whole units (never truncated) in reranked order until the
token budget is exhausted. The top-1 unit is always kept even if it exceeds
the budget. A unit count cap (~40) guards against very large result sets.

Token estimator: ceil(chars / 4) + 30 wrapper tokens per unit. No tokenizer
dependency.

Budget: RAG_CONTEXT_TOKEN_BUDGET environment variable (default 6000), read
through the project Settings.
"""

from __future__ import annotations

import math

from backend.app.config import Settings


def _token_cost(text: str) -> int:
    return math.ceil(len(text) / 4) + 30


UNIT_CAP = 40


class ContextSelector:
    def __init__(self, token_budget: int | None = None) -> None:
        if token_budget is not None:
            self.token_budget = int(token_budget)
        else:
            self.token_budget = Settings(_env_file=None).rag_context_token_budget

    def select(self, units: list[dict]) -> list[dict]:
        selected: list[dict] = []
        budget = self.token_budget
        for index, unit in enumerate(units):
            if index >= UNIT_CAP:
                break
            cost = _token_cost(unit.get("text", ""))
            if index == 0:
                # Top-1 unit is always kept (clamp; budget cannot shrink below it).
                selected.append(unit)
                budget -= cost
                continue
            if cost <= budget:
                selected.append(unit)
                budget -= cost
            else:
                break
        return selected
