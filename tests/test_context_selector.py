import pytest


def _units(costs):
    units = []
    for i, cost in enumerate(costs):
        chars = (cost - 30) * 4
        units.append({"id": "u%d" % (i + 1), "text": "x" * chars})
    return units


def test_context_token_budget():
    from backend.app.retrieval.context import ContextSelector

    units = _units([50, 60, 70])
    selected = ContextSelector(token_budget=110).select(units)
    assert [u["id"] for u in selected] == ["u1", "u2"]
    assert all(u["text"] == next(x["text"] for x in units if x["id"] == u["id"]) for u in selected)
    selected2 = ContextSelector(token_budget=109).select(units)
    assert [u["id"] for u in selected2] == ["u1"]
    first = ContextSelector(token_budget=110).select(units)
    second = ContextSelector(token_budget=110).select(units)
    assert [u["id"] for u in first] == [u["id"] for u in second]
    assert [u["id"] for u in ContextSelector(token_budget=110).select(units)] == ["u1", "u2"]


def test_context_selector_estimator_boundary():
    from backend.app.retrieval.context import ContextSelector

    unit = {"id": "u1", "text": "x" * 100}
    assert len(ContextSelector(token_budget=55).select([unit])) == 1
    assert len(ContextSelector(token_budget=54).select([unit])) == 1
    two = [{"id": "u1", "text": "x" * 100}, {"id": "u2", "text": "x" * 100}]
    assert len(ContextSelector(token_budget=60).select(two)) == 1


def test_context_selector_top1_clamp_over_budget():
    from backend.app.retrieval.context import ContextSelector

    big = {"id": "u1", "text": "x" * 600}
    small = {"id": "u2", "text": "x" * 4}
    assert [u["id"] for u in ContextSelector(token_budget=100).select([big, small])] == ["u1"]


def test_context_selector_respects_reranked_order():
    from backend.app.retrieval.context import ContextSelector

    units = _units([50, 60, 70])
    selected = ContextSelector(token_budget=6000).select(units)
    assert [u["id"] for u in selected] == ["u1", "u2", "u3"]


def test_context_selector_default_budget_6000(tmp_path, monkeypatch):
    import os

    monkeypatch.delenv("RAG_CONTEXT_TOKEN_BUDGET", raising=False)
    os.chdir(tmp_path)
    from backend.app.retrieval.context import ContextSelector

    units = [{"id": "u%d" % (i + 1), "text": "x" * 880} for i in range(30)]
    selected = ContextSelector().select(units)
    assert len(selected) == 24


def test_context_selector_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_CONTEXT_TOKEN_BUDGET", "300")
    import os

    os.chdir(tmp_path)
    from backend.app.retrieval.context import ContextSelector

    units = [{"id": "u1", "text": "x" * 880}, {"id": "u2", "text": "x" * 880}]
    assert [u["id"] for u in ContextSelector().select(units)] == ["u1"]


def test_context_selector_unit_cap(monkeypatch, tmp_path):
    import os

    monkeypatch.delenv("RAG_CONTEXT_TOKEN_BUDGET", raising=False)
    os.chdir(tmp_path)
    from backend.app.retrieval.context import ContextSelector

    units = [{"id": "u%d" % (i + 1), "text": "x" * 4} for i in range(100)]
    selected = ContextSelector().select(units)
    assert len(selected) <= 40
    assert len(selected) > 0
