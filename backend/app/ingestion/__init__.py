"""Phase 3 ingestion graph: classify → parse → extract → link → validate.

The public entry point is ``backend.app.ingestion.pipeline.ingest_version``,
called by the background worker behind ``POST /api/products/{id}/process``.
Deterministic services own claim creation, evidence links, conflict detection
and status transitions; the LLM only proposes candidate values.
"""
