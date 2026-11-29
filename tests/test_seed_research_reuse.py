"""The seed reuses a research run only when that run actually acquired sources.

Reusing a failed attempt would silently stop the seed from ever researching on
a database whose only run errored, so only the service's ``ok`` status counts.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "seed_demo_data.py"


def load_seed_script():
    spec = importlib.util.spec_from_file_location("seed_demo_script", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_a_failed_or_empty_run_is_not_reused():
    script = load_seed_script()
    query = script.RESEARCH_QUERY

    runs = [
        {"id": 7, "query": query, "status": "provider_error"},
        {"id": 8, "query": query, "status": "no_results"},
        {"id": 9, "query": query, "status": "provider_off"},
        {"id": 10, "query": query, "status": "running"},
        {"id": 11, "query": "some other query", "status": "ok"},
        {"id": 12, "query": query},
    ]

    assert script.reusable_research_run(runs) is None


def test_a_successful_run_of_this_query_is_reused():
    script = load_seed_script()
    query = script.RESEARCH_QUERY

    runs = [
        {"id": 6, "query": query, "status": "ok"},
        {"id": 7, "query": query, "status": "provider_error"},
    ]

    reused = script.reusable_research_run(runs)
    assert reused is not None
    assert reused["id"] == 6


def test_an_empty_list_reuses_nothing():
    script = load_seed_script()

    assert script.reusable_research_run([]) is None
