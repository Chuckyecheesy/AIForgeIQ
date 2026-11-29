"""WebResearchService — external evidence acquisition with mandatory provenance.

What it does: runs a query through the research provider (Nimbleway WebRouter),
fetches the returned pages, and persists each page as an ordinary
``documents`` / ``document_versions`` / ``evidence`` triple so that external
sources carry the same immutable provenance as the operator's own corpus
(page URL, retrieval timestamp, content hash, char offsets, verbatim text).

What it deliberately never does: create, edit, approve or verify a claim, or
touch a passport version. Research output is evidence for a human to read; the
deterministic review service owns every approval (AGENTS.md policy 6/7,
``docs/decisions-log.md`` D-027). Regulatory *determinations* stay out of scope
(``specs/overview.md`` V0 scope); this layer only brings back the source text.
"""

from __future__ import annotations

import hashlib
import logging
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import Document, DocumentVersion, Evidence, Product, ResearchRun
from backend.app.research.providers import (
    ResearchProviderError,
    WebResearchProvider,
)

logger = logging.getLogger(__name__)

# Research intents the operator can tag a run with. They label provenance and
# never change how the query is sent (a hidden query rewrite would make the
# result unreproducible).
TOPICS = ("origin", "tariff", "environmental", "dpp", "other")

# External pages live in the same document space as the corpus, tagged with
# their own doc_type so retrieval can filter them (``specs/web-research.md``).
WEB_DOC_TYPE = "web_research"
WEB_LOCATOR_TYPE = "web"
# How much of each evidence unit the payload shows so the operator can pick the
# passage they actually read (the claim must cite that unit, not the first one).
SNIPPET_CHARS = 160

MAX_RESULTS_LIMIT = 20

_SAFE_HOST_RE = re.compile(r"[^A-Za-z0-9.-]+")


def _utcnow() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def iter_chunks(content: str, chunk_chars: int) -> list[tuple[int, int, str]]:
    """Split ``content`` into verbatim units with their character offsets.

    Cuts prefer a paragraph boundary in the second half of the window, so an
    evidence unit is a coherent passage rather than a mid-sentence slice. The
    text returned is always exactly ``content[start:end]`` — offsets are what
    make the unit checkable against the stored page.
    """
    size = max(int(chunk_chars or 4000), 200)
    chunks: list[tuple[int, int, str]] = []
    start = 0
    total = len(content)
    while start < total:
        end = min(start + size, total)
        if end < total:
            boundary = content.rfind("\n\n", start, end)
            if boundary > start + size // 2:
                end = boundary
        text = content[start:end]
        if text.strip():
            chunks.append((start, end, text))
        start = end
    return chunks


def _host(url: str) -> str:
    return urlparse(url).netloc.lower() or "unknown-host"


def _safe_filename(url: str) -> str:
    host = _SAFE_HOST_RE.sub("_", _host(url)).strip("._") or "page"
    return f"{host}.md"


class WebResearchService:
    """Deterministic orchestration around a ``WebResearchProvider``."""

    def __init__(
        self,
        provider: WebResearchProvider,
        *,
        upload_dir: str,
        max_results: int = 5,
        timeout: float = 20.0,
        chunk_chars: int = 4000,
        backends: tuple[str, ...] = (),
        default_provider: str = "auto",
    ) -> None:
        self.provider = provider
        self.upload_dir = upload_dir
        self.max_results = max_results
        self.timeout = timeout
        self.chunk_chars = chunk_chars
        # The deployment's default backend (WEB_RESEARCH_PROVIDER). A caller that
        # passes no provider still records this pin, so ``requested_provider``
        # reflects what was actually asked for rather than a blanket "auto".
        self.default_provider = default_provider or "auto"
        # Selectable backends come from the provider package (search ∩ extract);
        # empty under the off profile, where nothing may be pinned.
        self.backends = tuple(backends)

    # ------------------------------------------------------------------ run

    def run(
        self,
        db: Session,
        *,
        query: str,
        product_id: int | None = None,
        topic: str = "other",
        max_results: int | None = None,
        provider: str | None = None,
    ) -> dict:
        normalized_query = " ".join((query or "").split())
        if not normalized_query:
            raise ValueError("query is required")
        if topic not in TOPICS:
            raise ValueError(f"topic must be one of {list(TOPICS)}")
        # Effective pin: per-run override, else the configured default. "auto"
        # is recorded only when that really is the default.
        pin = (provider or self.default_provider or "auto").strip().lower() or "auto"
        limit = int(max_results or self.max_results)
        limit = max(1, min(limit, MAX_RESULTS_LIMIT))

        run = ResearchRun(
            product_id=product_id,
            query=normalized_query,
            topic=topic,
            profile=self.provider.name,
            provider=self.provider.name,
            requested_provider=pin,
            status="running",
            result_count=0,
            created_documents=0,
        )
        db.add(run)
        db.flush()
        retrieved_at = _utcnow()

        try:
            hits = self.provider.search(
                normalized_query, max_results=limit, timeout=self.timeout, provider=pin
            )
        except ResearchProviderError as exc:
            return self._finish_error(db, run, str(exc))
        except Exception as exc:  # noqa: BLE001 - a vendor hiccup must not 500
            return self._finish_error(db, run, f"research search error: {exc}")

        if not hits:
            run.status = "provider_off" if self.provider.name == "off" else "no_results"
            db.commit()
            return self._payload(run, retrieved_at=retrieved_at, sources=[])

        # Record the backend that actually answered, not just our adapter name:
        # WebRouter routes across providers, so "webrouter" alone is not
        # provenance (the live run answered via Jina, not Nimble).
        answered_by = getattr(hits[0], "provider", None) or self.provider.name

        urls: list[str] = []
        for hit in hits:
            if hit.url and hit.url not in urls:
                urls.append(hit.url)

        documents: dict[str, object] = {}
        failures: list[dict] = []
        if urls:
            try:
                outcome = self.provider.extract(urls, timeout=self.timeout, provider=pin)
            except ResearchProviderError as exc:
                # Search snippets are the backend's own verbatim output, so the
                # run can still yield evidence; the failure is reported, not hidden.
                failures.append({"url": None, "error": str(exc), "kind": "extract_error"})
            except Exception as exc:  # noqa: BLE001
                failures.append(
                    {"url": None, "error": f"research extract error: {exc}", "kind": "extract_error"}
                )
            else:
                documents = {document.url: document for document in outcome.documents}
                failures.extend(dict(failure) for failure in outcome.failures)

        sources: list[dict] = []
        created = 0
        reused = 0
        skipped: list[dict] = []

        for hit in hits:
            document = documents.get(hit.url)
            if document is not None:
                content, title, content_source = document.content, document.title, "extract"
                provider = document.provider
                published_date = document.published_date
                content_format = document.content_format
            else:
                content = hit.content or hit.description or ""
                title, content_source = hit.title, "search"
                provider = hit.provider
                published_date = None
                content_format = "markdown"

            content = content or ""
            if not content.strip():
                skipped.append({"url": hit.url, "reason": "empty content"})
                continue

            sha256 = hashlib.sha256(content.encode("utf-8")).hexdigest()
            existing = db.scalars(
                select(DocumentVersion).where(DocumentVersion.sha256 == sha256)
            ).first()
            if existing is not None:
                reused += 1
                evidence_ids = [
                    int(row)
                    for row in db.scalars(
                        select(Evidence.id)
                        .where(Evidence.document_version_id == existing.id)
                        .order_by(Evidence.id)
                    ).all()
                ]
                sources.append(
                    self._source_payload(
                        url=hit.url,
                        title=title,
                        provider=provider,
                        published_date=published_date,
                        content_format=content_format,
                        content_source=content_source,
                        sha256=sha256,
                        document_id=existing.document_id,
                        version_id=existing.id,
                        evidence_ids=evidence_ids,
                        evidence_units=self._evidence_units(db, evidence_ids),
                        retrieved_at=retrieved_at,
                        reused=True,
                    )
                )
                continue

            document_row, version_row, evidence_ids = self._persist_page(
                db,
                product_id=product_id,
                url=hit.url,
                title=title,
                content=content,
                sha256=sha256,
                retrieved_at=retrieved_at,
                provider=provider,
                topic=topic,
                query=normalized_query,
                content_format=content_format,
            )
            created += 1
            sources.append(
                self._source_payload(
                    url=hit.url,
                    title=title,
                    provider=provider,
                    published_date=published_date,
                    content_format=content_format,
                    content_source=content_source,
                    sha256=sha256,
                    document_id=document_row.id,
                    version_id=version_row.id,
                    evidence_ids=evidence_ids,
                    evidence_units=self._evidence_units(db, evidence_ids),
                    retrieved_at=retrieved_at,
                    reused=False,
                )
            )

        run.status = "ok"
        run.provider = answered_by
        run.result_count = len(sources)
        run.created_documents = created
        run.document_version_ids = [source["version_id"] for source in sources]
        run.error = None
        db.commit()

        payload = self._payload(run, retrieved_at=retrieved_at, sources=sources)
        payload.update(
            {
                "failures": failures,
                "skipped": skipped,
                "created_documents": created,
                "reused_documents": reused,
            }
        )
        return payload

    # ------------------------------------------------------------- internals

    def _finish_error(self, db: Session, run: ResearchRun, error: str) -> dict:
        run.status = "provider_error"
        run.error = error
        db.commit()
        payload = self._payload(run, retrieved_at=_utcnow(), sources=[])
        payload.update(
            {"result": "provider_error", "error": error, "created_documents": 0, "reused_documents": 0}
        )
        return payload

    def _persist_page(
        self,
        db: Session,
        *,
        product_id: int | None,
        url: str,
        title: str,
        content: str,
        sha256: str,
        retrieved_at: str,
        provider: str,
        topic: str,
        query: str,
        content_format: str,
    ) -> tuple[Document, DocumentVersion, list[int]]:
        host = _host(url)
        document = Document(
            product_id=product_id,
            title=(title or host).strip()[:250] or host,
            doc_type=WEB_DOC_TYPE,
            counterparty=host,
            relevance="external",
        )
        db.add(document)
        db.flush()

        manufacturer_id = None
        if product_id is not None:
            owner = db.scalar(
                select(Product.manufacturer_id).where(Product.id == int(product_id))
            )
            manufacturer_id = int(owner) if owner is not None else None

        version = DocumentVersion(
            document_id=document.id,
            manufacturer_id=manufacturer_id,
            version_no=1,
            sha256=sha256,
            storage_key="",
            mime_type=f"text/{'markdown' if content_format == 'markdown' else content_format}",
            ingest_status="complete",
            original_filename=_safe_filename(url),
            doc_received_date=retrieved_at[:10],
        )
        db.add(version)
        db.flush()

        object_prefix = manufacturer_id if manufacturer_id is not None else "unowned"
        storage_key = f"research/{object_prefix}/{version.id}_{_safe_filename(url)}"
        version.storage_key = storage_key
        storage_path = Path(self.upload_dir) / storage_key
        storage_path.parent.mkdir(parents=True, exist_ok=True)
        storage_path.write_bytes(content.encode("utf-8"))

        locator_base = {
            "url": url,
            "title": document.title,
            "host": host,
            "retrieved_at": retrieved_at,
            "provider": provider,
            "topic": topic,
            "query": query,
            "content_format": content_format,
            "content_sha256": sha256,
        }
        evidence_ids: list[int] = []
        for index, (start, end, text) in enumerate(iter_chunks(content, self.chunk_chars)):
            evidence = Evidence(
                document_version_id=version.id,
                locator_type=WEB_LOCATOR_TYPE,
                locator={**locator_base, "chunk": index, "char_start": start, "char_end": end},
                char_start=start,
                char_end=end,
                text=text,
                unit_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            )
            db.add(evidence)
            db.flush()
            evidence_ids.append(int(evidence.id))
        db.flush()
        return document, version, evidence_ids

    @staticmethod
    def _evidence_units(db: Session, evidence_ids: list[int]) -> list[dict]:
        """Each unit's id and opening text, so a claim can cite the passage read.

        The operator cites one specific passage; the panel needs to show which
        one is which, so the payload carries a short snippet per unit rather than
        only a list of ids (``specs/web-research.md``).
        """
        if not evidence_ids:
            return []
        rows = db.scalars(
            select(Evidence)
            .where(Evidence.id.in_(evidence_ids))
            .order_by(Evidence.id)
        ).all()
        units: list[dict] = []
        for row in rows:
            locator = row.locator if isinstance(row.locator, dict) else {}
            text = " ".join((row.text or "").split())
            snippet = text[:SNIPPET_CHARS]
            if len(text) > SNIPPET_CHARS:
                snippet += "\u2026"
            units.append(
                {
                    "id": int(row.id),
                    "chunk": locator.get("chunk"),
                    "snippet": snippet,
                    "char_start": row.char_start,
                    "char_end": row.char_end,
                }
            )
        return units

    @staticmethod
    def _source_payload(
        *,
        url: str,
        title: str,
        provider: str,
        published_date: str | None,
        content_format: str,
        content_source: str,
        sha256: str,
        document_id: int,
        version_id: int,
        evidence_ids: list[int],
        evidence_units: list[dict],
        retrieved_at: str,
        reused: bool,
    ) -> dict:
        return {
            "url": url,
            "title": title,
            "host": _host(url),
            "provider": provider,
            "published_date": published_date,
            "content_format": content_format,
            "content_source": content_source,
            "sha256": sha256,
            "document_id": int(document_id),
            "version_id": int(version_id),
            "evidence_ids": evidence_ids,
            "evidence_units": evidence_units,
            "unit_count": len(evidence_ids),
            "retrieved_at": retrieved_at,
            "reused": reused,
        }

    @staticmethod
    def _payload(run: ResearchRun, *, retrieved_at: str, sources: list[dict]) -> dict:
        return {
            "result": "ok" if run.status == "ok" else run.status,
            "research_run_id": int(run.id),
            "query": run.query,
            "topic": run.topic,
            "profile": run.profile,
            "provider": run.provider,
            "requested_provider": run.requested_provider,
            "retrieved_at": retrieved_at,
            "sources": sources,
            # The documented envelope, present on every result: a degraded run
            # says "nothing was fetched/created" with empty lists and zero
            # counts rather than by omitting the keys (D-047).
            "failures": [],
            "skipped": [],
            "created_documents": int(run.created_documents or 0),
            "reused_documents": 0,
        }


def build_index_units(db: Session, evidence_ids: list[int]) -> list[dict]:
    """Retrieval index records for newly acquired research evidence.

    Mirrors the ingestion worker's unit shape so external pages are searchable
    through the same Standard RAG pipeline, filterable by ``doc_type``.
    """
    if not evidence_ids:
        return []
    rows = db.scalars(
        select(Evidence).where(Evidence.id.in_(evidence_ids)).order_by(Evidence.id)
    ).all()
    units: list[dict] = []
    for row in rows:
        version = db.get(DocumentVersion, row.document_version_id)
        document = db.get(Document, version.document_id) if version is not None else None
        metadata = {
            "document_version_id": row.document_version_id,
            "document_id": document.id if document is not None else None,
            "product_id": document.product_id if document is not None else None,
            "locator_type": row.locator_type,
            "doc_type": document.doc_type if document is not None else None,
            "language": document.language if document is not None else None,
        }
        units.append(
            {
                "id": row.id,
                "text": row.text or "",
                "metadata": {key: value for key, value in metadata.items() if value is not None},
            }
        )
    return units


__all__ = [
    "MAX_RESULTS_LIMIT",
    "TOPICS",
    "WEB_DOC_TYPE",
    "WEB_LOCATOR_TYPE",
    "WebResearchService",
    "build_index_units",
    "iter_chunks",
]
