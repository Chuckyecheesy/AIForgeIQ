"""Change Impact Agent — bounded investigation over read-only tools.

The agent proposes; it never performs an approval, a status transition or a
publication (``specs/claim-lifecycle.md`` ownership rule, AT-016). Applying its
report is a deterministic service in ``backend.app.change_impact``.
"""

from backend.app.agent.graph import run_investigation
from backend.app.agent.report import MAX_ITERATIONS, validate_impact_report
from backend.app.agent.tools import TOOL_NAMES, ChangeImpactTools

__all__ = [
    "MAX_ITERATIONS",
    "TOOL_NAMES",
    "ChangeImpactTools",
    "run_investigation",
    "validate_impact_report",
]
