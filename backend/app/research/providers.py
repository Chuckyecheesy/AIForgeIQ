"""Web research provider seam (Nimbleway WebRouter).

The research layer is *evidence acquisition*, not decision-making: providers
return web pages verbatim, and nothing here turns a page into a claim
(AGENTS.md policy 6/7).

Contract verified against the installed ``webrouter`` 0.16.0 package and its
official docs (``docs.webrouter.net``) — do not extend these calls from memory:

* ``WebRouter().search(query, *, max_results, timeout, data_apis)`` →
  ``SearchResponse`` with ``provider``, ``results[].{url,title,description,content}``,
  ``cost_usd`` and ``elapsed_s``.
* ``WebRouter().extract(urls, *, format, timeout, data_apis)`` →
  ``ExtractResponse`` with ``provider``, ``documents[].{url,title,content,format,
  published_date}`` and ``failures[].{url,error,kind}``.
* Every vendor/configuration failure derives from ``WebRouterError``.

Profile gate (mirrors the LLM provider gate): under ``WEB_RESEARCH_PROFILE=off`` (the
default) ``web_router`` is never imported, no HTTP client is ever constructed
and no remote call is attempted.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

logger = logging.getLogger(__name__)


class ResearchProviderError(RuntimeError):
    """The research backend failed; no result may be invented in its place."""


class ResearchProviderUnavailable(ResearchProviderError):
    """The backend cannot be constructed (missing package or credentials)."""


@dataclass(frozen=True)
class SearchHit:
    """One search result, as the backend returned it."""

    url: str
    title: str
    description: str
    content: str
    provider: str


@dataclass(frozen=True)
class ResearchDocument:
    """One fetched page (verbatim content + the locator that produced it)."""

    url: str
    title: str
    content: str
    provider: str
    content_format: str = "markdown"
    published_date: str | None = None


@dataclass(frozen=True)
class ExtractOutcome:
    """Partial success is normal: pages plus per-URL failures."""

    documents: tuple[ResearchDocument, ...] = ()
    failures: tuple[dict, ...] = ()
    provider: str | None = None


@runtime_checkable
class WebResearchProvider(Protocol):
    """Search + fetch seam implemented by WebRouter and by the offline stand-in.

    ``provider`` pins the backend for this call (``None`` = the provider's own
    default). That is what makes a run's recorded provider stable: without a
    pin, WebRouter's ``auto`` order picks whichever backend answers first.
    """

    name: str

    def search(
        self,
        query: str,
        *,
        max_results: int,
        timeout: float,
        provider: str | None = None,
    ) -> list[SearchHit]:
        ...

    def extract(
        self, urls: list[str], *, timeout: float, provider: str | None = None
    ) -> ExtractOutcome:
        ...


class OffWebResearchProvider:
    """Degraded mode: no client, no network, no results.

    Returning ``[]`` is the honest answer when research is switched off; an
    empty list is never padded with invented sources.
    """

    name = "off"

    def search(
        self,
        query: str,
        *,
        max_results: int,
        timeout: float,
        provider: str | None = None,
    ) -> list[SearchHit]:
        return []

    def extract(
        self, urls: list[str], *, timeout: float, provider: str | None = None
    ) -> ExtractOutcome:
        return ExtractOutcome(provider=self.name)

    def close(self) -> None:  # parity with the live provider's lifecycle
        return None


class WebRouterResearchProvider:
    """Nimbleway WebRouter adapter (``WEB_RESEARCH_PROFILE=webrouter``).

    The ``web_router`` import lives inside ``__init__`` so the package is never
    imported — and no transport is built — while the profile is ``off``.
    ``WebRouter`` routes across the providers whose keys are present and falls
    back to its keyless tiers; ``NIMBLE_API_KEY`` (read by ``web_router`` itself
    from the environment) enables the Nimble backend. Keys never enter this
    project's settings or logs.
    """

    name = "webrouter"

    def __init__(self, *, provider: str = "auto") -> None:
        self.default_provider = provider or "auto"
        try:
            from web_router import WebRouter, WebRouterError
        except ImportError as exc:  # pragma: no cover - exercised by the off profile
            raise ResearchProviderUnavailable(
                "the webrouter package is not installed"
            ) from exc
        self._error = WebRouterError
        try:
            self._router = WebRouter(provider)
        except Exception as exc:
            raise ResearchProviderUnavailable(
                f"WebRouter could not be initialized: {exc}"
            ) from exc

    def search(
        self,
        query: str,
        *,
        max_results: int,
        timeout: float,
        provider: str | None = None,
    ) -> list[SearchHit]:
        try:
            response = self._router.search(
                query,
                provider=provider or self.default_provider,
                max_results=max_results,
                timeout=timeout,
                data_apis=False,
            )
        except self._error as exc:
            raise ResearchProviderError(f"webrouter search failed: {exc}") from exc
        return [
            SearchHit(
                url=result.url,
                title=result.title,
                description=result.description,
                content=result.content,
                provider=response.provider,
            )
            for result in response.results
        ]

    def extract(
        self, urls: list[str], *, timeout: float, provider: str | None = None
    ) -> ExtractOutcome:
        targets = [url for url in urls if url]
        if not targets:
            return ExtractOutcome(provider=self.name)
        try:
            response = self._router.extract(
                targets,
                provider=provider or self.default_provider,
                format="markdown",
                timeout=timeout,
                data_apis=False,
            )
        except self._error as exc:
            raise ResearchProviderError(f"webrouter extract failed: {exc}") from exc
        documents = tuple(
            ResearchDocument(
                url=document.url,
                title=document.title,
                content=document.content,
                provider=response.provider or self.name,
                content_format=document.format or "markdown",
                published_date=document.published_date,
            )
            for document in response.documents
        )
        failures = tuple(
            {"url": failure.url, "error": failure.error, "kind": failure.kind}
            for failure in response.failures
        )
        return ExtractOutcome(
            documents=documents, failures=failures, provider=response.provider
        )

    def close(self) -> None:
        closer = getattr(self._router, "close", None)
        if callable(closer):
            closer()


def selectable_backends(settings) -> tuple[str, ...]:
    """Backends this deployment can actually pin, straight from WebRouter.

    A pin must (a) be able to serve **both** legs — a search-only backend would
    fail its own fetch step — and (b) be **configured**, i.e. its key is present.
    Naming a backend WebRouter holds no key for raises ``ConfigurationError``
    (Nimble's keyless tier is reachable only through ``auto``), so offering it in
    a picker would be a trap. ``configured_providers()`` is therefore intersected
    with the available search/extract sets instead of being hardcoded.

    Empty under the off profile, which also keeps that profile free of any
    ``web_router`` import.
    """
    if getattr(settings, "web_research_profile", "off") != "webrouter":
        return ()
    try:
        from web_router import (
            available_extract_providers,
            available_providers,
            configured_extract_providers,
            configured_providers,
        )
    except ImportError:  # pragma: no cover - the factory degrades instead
        return ()
    can_search = set(available_providers()) & set(configured_providers())
    can_extract = set(available_extract_providers()) & set(configured_extract_providers())
    pinnable = can_search & can_extract
    # ``auto`` is always selectable: it is the only route to the keyless tiers.
    pinnable.add("auto")
    return tuple(sorted(pinnable))


def get_web_research_provider(settings) -> WebResearchProvider:
    """Resolve the provider from ``WEB_RESEARCH_PROFILE`` (default ``off``)."""
    profile = getattr(settings, "web_research_profile", "off")
    if profile != "webrouter":
        return OffWebResearchProvider()
    pinned = getattr(settings, "web_research_provider", "auto") or "auto"
    selectable = selectable_backends(settings)
    if pinned != "auto" and selectable and pinned not in selectable:
        logger.warning(
            "WEB_RESEARCH_PROVIDER=%s has no usable credentials for both research legs; "
            "runs pinned to it will fail. Selectable: %s",
            pinned,
            list(selectable),
        )
    try:
        return WebRouterResearchProvider(provider=pinned)
    except ResearchProviderError as exc:
        logger.warning(
            "WEB_RESEARCH_PROFILE=webrouter unavailable (%s); falling back to off", exc
        )
        return OffWebResearchProvider()


__all__ = [
    "ExtractOutcome",
    "OffWebResearchProvider",
    "ResearchDocument",
    "ResearchProviderError",
    "ResearchProviderUnavailable",
    "SearchHit",
    "WebResearchProvider",
    "WebRouterResearchProvider",
    "get_web_research_provider",
    "selectable_backends",
]
