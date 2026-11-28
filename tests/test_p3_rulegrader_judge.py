"""Phase 3 red baseline — RuleGrader support assessment (deterministic judge).

Contract under test (``specs/rag-pipeline.md`` §RuleGrader,
``specs/architecture.md`` provider JSIs):
``backend.app.providers.judge.RuleGrader`` fills the ``JevProvider.judge``
position when Jev is disabled. Its support assessment is a pure, network-free
function of the inputs that maps a support score onto
``supports | contradicts | insufficient`` via fixed cut lines, and records
``assessed_by="rulegrader"``. It is used by the ingestion graph to link a
candidate claim value to an evidence unit.

Expected to FAIL until the P3 provider/judge layer lands.
"""

from __future__ import annotations

UNIT_TEXT = "Recycled aluminium content: 35 % (supplier typical value)"


def _grader():
    from backend.app.providers.judge import RuleGrader

    return RuleGrader()


def test_supported_value_is_graded_supports():
    result = _grader().assess_support("recycled content", UNIT_TEXT, "35")
    assert result["assessment"] == "supports"
    assert result["assessed_by"] == "rulegrader"
    assert 0.0 <= float(result["score"]) <= 1.0


def test_mismatched_value_is_not_graded_supports():
    result = _grader().assess_support("recycled content", UNIT_TEXT, "20")
    assert result["assessment"] in {"contradicts", "insufficient"}
    assert result["assessed_by"] == "rulegrader"


def test_unrelated_unit_is_graded_insufficient():
    result = _grader().assess_support(
        "recycled content", "Welding process: TIG weld per routing", "35"
    )
    assert result["assessment"] == "insufficient"


def test_assessment_is_deterministic():
    grader = _grader()
    first = grader.assess_support("recycled content", UNIT_TEXT, "35")
    second = grader.assess_support("recycled content", UNIT_TEXT, "35")
    assert first == second
