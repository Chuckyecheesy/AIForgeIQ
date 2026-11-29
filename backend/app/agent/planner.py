"""Where the Change Impact Agent's next step comes from.

The agent is autonomous in **what to investigate**: a planner chooses the next
read-only tool from the spec's tool set, one call per iteration, observing the
result before choosing again (``specs/autonomous-change-impact-agent.md``).

It is not autonomous in **what changes**. The loop's only write is the
schema-validated report, and applying that report is
``backend/app/change_impact.py`` — deterministic code outside the agent package
(``specs/claim-lifecycle.md`` ownership rule, AT-016). ``generate_impact_report``
is therefore *not* a planner choice: the loop always performs it as its own final
iteration, so no model decision can place a write in the middle of a run.

Two planners implement the same interface:

* :class:`RulePlanner` — the reproducible policy (versions → claims → evidence).
  Used whenever no model is configured (``LLM_PROFILE=mock|off``), so the demo and
  every test stay offline and deterministic (R15).
* :class:`ModelPlanner` — asks the configured chat model which read-only tool to
  call next, bounded by the same iteration budget. A malformed, off-schema or
  failed plan falls back to the rule policy rather than aborting an investigation.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from backend.app.agent.tools import TOOL_NAMES

logger = logging.getLogger(__name__)

#: Tools the planner may choose. The report write is the loop's own final step.
READ_TOOLS = frozenset(TOOL_NAMES - {"generate_impact_report"})

DEFAULT_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_OPENROUTER_MODEL = "qwen/qwen3.8-27b"

#: How many evidence ids one read may inspect — a read, not a dump.
MAX_EVIDENCE_READS = 8


@dataclass
class InvestigationState:
    """What the planner is allowed to know, and what the loop has learned."""

    document_id: int
    product_id: int | None
    old_version_id: int | None
    new_version_id: int | None
    done: list[str] = field(default_factory=list)
    versions: list[dict] = field(default_factory=list)
    all_claims: list[dict] = field(default_factory=list)
    old_claims: list[dict] = field(default_factory=list)
    new_claims: list[dict] = field(default_factory=list)
    evidence_ids: list[int] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        """The observation the planner sees: counts and ids, never passages."""
        return {
            "document_id": self.document_id,
            "product_id": self.product_id,
            "superseded_version_id": self.old_version_id,
            "revised_version_id": self.new_version_id,
            "tools_already_used": list(self.done),
            "claims_in_superseded_version": len(self.old_claims),
            "claims_in_revised_version": len(self.new_claims),
            "evidence_ids_seen": list(self.evidence_ids),
        }


class Planner(Protocol):
    name: str

    def choose(self, state: InvestigationState) -> dict[str, Any] | None:
        """Return ``{"tool": …, "input": {…}}`` or ``None`` to stop investigating."""


def evidence_sample(state: InvestigationState) -> list[int]:
    """The revised version's evidence ids, bounded — what a default read inspects."""
    ids: list[int] = []
    for claim in state.new_claims:
        ids.extend(int(eid) for eid in claim["evidence_ids"])
        if len(ids) >= 5:
            break
    return ids[:MAX_EVIDENCE_READS]


class RulePlanner:
    """The reproducible policy: read both sides of the revision, then the evidence."""

    name = "rule"

    def choose(self, state: InvestigationState) -> dict[str, Any] | None:
        if "get_document_versions" not in state.done:
            return {
                "tool": "get_document_versions",
                "input": {"document_id": state.document_id},
            }
        if "search_claims" not in state.done:
            return {"tool": "search_claims", "input": {"product_id": state.product_id}}
        if "retrieve_evidence" not in state.done and state.old_claims and state.new_claims:
            return {
                "tool": "retrieve_evidence",
                "input": {"evidence_ids": evidence_sample(state)},
            }
        return None


class ModelPlanner:
    """A chat model chooses the next read-only tool; the rule policy is the floor."""

    name = "openrouter"

    def __init__(
        self,
        ask: Callable[[dict[str, Any]], dict[str, Any]],
        fallback: Planner | None = None,
    ) -> None:
        self._ask = ask
        self._fallback = fallback or RulePlanner()

    def choose(self, state: InvestigationState) -> dict[str, Any] | None:
        try:
            return validate_step(self._ask(state.summary()), state)
        except (ValueError, KeyError, TypeError, httpx.HTTPError) as exc:
            # A provider or schema failure degrades to the rule policy; it never
            # stops an investigation.
            logger.warning("change-impact planner fell back to the rule policy: %s", exc)
            return self._fallback.choose(state)


def normalise_input(
    tool: str, raw: Any, state: InvestigationState
) -> dict[str, Any]:
    """Clamp planner arguments to what the tool may be asked for.

    The document and product under investigation are facts of the change event,
    not choices: a plan cannot redirect the investigation to another document.
    """
    args = raw if isinstance(raw, dict) else {}
    if tool == "get_document_versions":
        return {"document_id": state.document_id}
    if tool == "search_claims":
        return {"product_id": state.product_id}
    if tool == "retrieve_evidence":
        ids: list[int] = []
        for item in args.get("evidence_ids") or []:
            try:
                ids.append(int(item))
            except (TypeError, ValueError):
                continue
        return {"evidence_ids": list(dict.fromkeys(ids))[:MAX_EVIDENCE_READS]}
    if tool == "search_documents":
        return {"query": str(args.get("query") or ""), "filters": args.get("filters")}
    if tool == "compare_claims":
        return {
            "claim_id_a": int(args["claim_id_a"]),
            "claim_id_b": int(args["claim_id_b"]),
        }
    raise ValueError(f"unknown investigation tool {tool!r}")


def validate_step(
    payload: Any, state: InvestigationState
) -> dict[str, Any] | None:
    """Accept only a read-only tool decision, or an explicit finish."""
    if not isinstance(payload, dict):
        raise TypeError("planner returned a non-object decision")
    if payload.get("decision") == "finish":
        return None
    tool = payload.get("tool")
    if tool not in READ_TOOLS:
        raise ValueError(
            f"planner chose {tool!r}; it may only choose {sorted(READ_TOOLS)}"
        )
    return {"tool": tool, "input": normalise_input(tool, payload.get("input"), state)}


PLAN_SYSTEM_PROMPT = """You plan one step of a document-revision impact investigation.

You are given what has been observed so far. Choose exactly one read-only tool to
call next, or finish when the changed values and their dependent claims are known.
You cannot approve, verify, publish or change any claim: your only output is the
next read. Never ask to write a report — that happens automatically after you finish.

Tools:
- get_document_versions(document_id): the document's version list.
- search_claims(product_id): claims for the product, both versions.
- retrieve_evidence(evidence_ids): verbatim passages for cited units.
- search_documents(query, filters): Standard RAG search over the corpus.
- compare_claims(claim_id_a, claim_id_b): value/scope diff and verdict.

Answer as JSON: {"decision": "tool", "tool": "<name>", "input": {...}, "reason": "..."}
or {"decision": "finish", "reason": "..."}."""

PLAN_SCHEMA = {
    "name": "investigation_step",
    "strict": True,
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "decision": {"type": "string", "enum": ["tool", "finish"]},
            "tool": {"type": "string", "enum": sorted(READ_TOOLS)},
            "input": {"type": "object", "additionalProperties": True},
            "reason": {"type": "string"},
        },
        "required": ["decision", "reason"],
    },
}


def _chat_json(
    *,
    api_key: str,
    base_url: str,
    model: str,
    timeout: float,
    summary: dict[str, Any],
) -> dict[str, Any]:
    """One strict-JSON planning call. Kept small: no retries, no streaming."""
    body = {
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": PLAN_SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(summary, sort_keys=True)},
        ],
        "response_format": {"type": "json_schema", "json_schema": PLAN_SCHEMA},
        "provider": {"require_parameters": True},
    }
    response = httpx.post(
        f"{base_url.rstrip('/')}/chat/completions",
        json=body,
        headers={
            "authorization": f"Bearer {api_key}",
            "content-type": "application/json",
        },
        timeout=timeout,
    )
    response.raise_for_status()
    content = response.json()["choices"][0]["message"]["content"]
    return json.loads(content)


def get_planner(settings) -> Planner:
    """The planner for the configured profile; a rule policy unless OpenRouter is on."""
    profile = (getattr(settings, "llm_profile", "mock") or "mock").strip().lower()
    if profile != "openrouter":
        return RulePlanner()
    api_key = (getattr(settings, "openrouter_api_key", None) or "").strip()
    if not api_key:
        logger.warning(
            "LLM_PROFILE=openrouter without OPENROUTER_API_KEY: the investigation "
            "plans with the rule policy"
        )
        return RulePlanner()
    base_url = (
        getattr(settings, "openrouter_base_url", None) or DEFAULT_OPENROUTER_BASE_URL
    )
    model = getattr(settings, "openrouter_model", None) or DEFAULT_OPENROUTER_MODEL
    timeout = float(getattr(settings, "openrouter_timeout_seconds", 120.0) or 120.0)
    return ModelPlanner(
        ask=lambda summary: _chat_json(
            api_key=api_key,
            base_url=base_url,
            model=model,
            timeout=timeout,
            summary=summary,
        )
    )
