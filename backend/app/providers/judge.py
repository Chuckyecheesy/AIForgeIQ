"""RuleGrader — deterministic judge in the ``JevProvider`` position.

Implements the support assessment of ``specs/rag-pipeline.md`` (§RuleGrader):
a pure, network-free scoring of a candidate claim value against an evidence
passage, mapped onto ``supports | contradicts | insufficient`` by fixed cut
lines. It is the default judge; the optional Jev provider would return the same
shape (Choice/Score/Noul semantics) once its contract is verified.
"""

from __future__ import annotations

import logging
import re
import unicodedata

logger = logging.getLogger(__name__)

SUPPORTS_CUT = 0.6
CONTRADICTS_CUT = 0.25

_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _numbers(text: str) -> set[str]:
    return set(_NUMBER_RE.findall(_normalize(text)))


def _tokens(text: str) -> set[str]:
    return set(_TOKEN_RE.findall(_normalize(text)))


def _probabilities(score: float) -> list[dict]:
    return [
        {"choice": "supports", "prob": round(score, 4)},
        {"choice": "contradicts", "prob": 0.0},
        {"choice": "insufficient", "prob": round(max(0.0, 1.0 - score), 4)},
    ]


class RuleGrader:
    """Deterministic support assessment (``assessed_by="rulegrader"``)."""

    name = "rulegrader"

    def assess_support(self, question: str, unit_text: str, candidate_value) -> dict:
        candidate = "" if candidate_value is None else str(candidate_value)
        candidate_numbers = _numbers(candidate)
        unit_numbers = _numbers(unit_text)

        if candidate_numbers:
            if candidate_numbers & unit_numbers:
                score = 0.9
            elif unit_numbers:
                # Same slot, different quantity: the unit contradicts the value.
                score = 0.2
            else:
                score = 0.0
        else:
            candidate_tokens = _tokens(candidate)
            if not candidate_tokens:
                score = 0.0
            else:
                coverage = len(candidate_tokens & _tokens(unit_text)) / len(candidate_tokens)
                if coverage >= 0.5:
                    score = 0.9
                elif coverage > 0.0:
                    score = 0.3
                else:
                    score = 0.0

        if score >= SUPPORTS_CUT:
            assessment = "supports"
        elif score >= CONTRADICTS_CUT:
            assessment = "contradicts"
        else:
            assessment = "insufficient"

        return {
            "assessment": assessment,
            "score": round(score, 4),
            "assessed_by": self.name,
            "probabilities": _probabilities(score),
            "question": question,
        }


def get_judge(settings) -> RuleGrader:
    """Resolve the judge for the active profile.

    Jev is never constructed: its contract is unverified, so a requested Jev
    profile logs a warning and falls back to RuleGrader instead of fabricating
    an endpoint/response schema.
    """
    profile = getattr(settings, "jev_profile", "rule")
    if profile == "jev":
        logger.warning(
            "JEV_PROFILE=jev requested but the Jev contract is not verified; "
            "using the deterministic RuleGrader"
        )
    return RuleGrader()
