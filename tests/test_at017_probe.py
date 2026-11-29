"""The probe's small, checkable parts: key prefixes, token expiry, run guards.

The request matrix itself needs two real sessions, so it is exercised by an
operator against the enforced backend, not here.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "at017_probe.py"


def load_probe_script():
    spec = importlib.util.spec_from_file_location("at017_probe_script", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    # dataclasses resolves string annotations through sys.modules, so register
    # the module before executing it.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_the_tenant_prefix_covers_both_documented_key_shapes():
    script = load_probe_script()

    assert script.tenant_prefix("1/16_AMB-230_Product_Spec_Sheet.pdf") == "1"
    # A web-research source is stored as research/{tenant}/… (D-076).
    assert script.tenant_prefix("research/2/abc123.html") == "2"
    assert script.tenant_prefix("") == ""
    assert script.tenant_prefix("2") == "2"


def test_a_token_expiry_is_read_without_verifying_the_signature():
    script = load_probe_script()

    def token(payload: dict) -> str:
        body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
        return f"header.{body}.signature"

    claims = script.jwt_claims(token({"sub": "0d085e6a-06a3-4a3a-8f9a-e6a7987245f3", "exp": 1900000000}))
    assert claims["sub"] == "0d085e6a-06a3-4a3a-8f9a-e6a7987245f3"
    assert claims["exp"] == 1900000000
    # Not a JWT, or a payload that is not JSON: no claims, and the probe still runs.
    assert script.jwt_claims("not-a-jwt") == {}
    assert script.jwt_claims("a.b.c") == {}


def test_a_non_loopback_target_is_refused(monkeypatch, capsys):
    script = load_probe_script()
    monkeypatch.setattr(sys, "argv", ["at017_probe.py", "--base-url", "https://example.com"])
    monkeypatch.setenv("AT017_TOKEN_A", "a")
    monkeypatch.setenv("AT017_TOKEN_B", "b")

    assert script.main() == 2
    assert "not loopback" in capsys.readouterr().err


def test_missing_tokens_stop_the_probe(monkeypatch, capsys):
    script = load_probe_script()
    monkeypatch.setattr(sys, "argv", ["at017_probe.py"])
    monkeypatch.delenv("AT017_TOKEN_A", raising=False)
    monkeypatch.delenv("AT017_TOKEN_B", raising=False)

    assert script.main() == 2
    assert "AT017_TOKEN_A" in capsys.readouterr().err


@pytest.mark.parametrize("family", ["product", "claims", "evidence", "retrieval", "documents", "objects", "passport", "change event"])
def test_every_at_017_family_has_a_row_shape(family: str):
    script = load_probe_script()
    probe = script.Probe("http://127.0.0.1:8011")
    probe.row("PASS", "A→B", family, "GET /x", 404, 404)

    assert probe.failures == []
    assert probe.rows[0].family == family
