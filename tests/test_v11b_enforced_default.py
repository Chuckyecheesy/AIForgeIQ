"""A configured provider must not fall back to the demo principal (D-077).

``TENANCY_MODE=demo`` is the local-first default, and it is only safe because no
provider is configured there: the principal is one seeded tenant. Deployed with
``SUPABASE_URL`` set, the same mode would serve that tenant to anyone, so
``create_app`` refuses the combination rather than starting quietly.
"""

from __future__ import annotations

import pytest

from backend.app.config import Settings
from backend.app.main import create_app

PROVIDER = "https://example.supabase.co"


def test_configured_provider_requires_enforced_mode():
    settings = Settings(_env_file=None, supabase_url=PROVIDER, tenancy_mode="demo")
    with pytest.raises(RuntimeError, match="TENANCY_MODE=enforced"):
        create_app(settings)


def test_enforced_mode_requires_the_provider():
    """Without a provider nobody can be resolved, so the app refuses to boot.

    Enforced mode with no SUPABASE_URL is the shape the live function had on
    2026-11-29: /api/health answered 200 while every operator route answered
    401, and a deploy that checks only health called that green (D-100).
    """
    settings = Settings(_env_file=None, supabase_url=None, tenancy_mode="enforced")
    with pytest.raises(RuntimeError, match="SUPABASE_URL is required"):
        create_app(settings)


def test_enforced_mode_pairs_with_the_provider():
    settings = Settings(_env_file=None, supabase_url=PROVIDER, tenancy_mode="enforced")
    app = create_app(settings)
    assert app.state.settings.tenancy_mode == "enforced"
    assert app.state.principal_resolver is not None


def test_demo_stays_available_without_a_provider():
    app = create_app(Settings(_env_file=None, tenancy_mode="demo"))
    assert getattr(app.state, "principal_resolver", None) is None
