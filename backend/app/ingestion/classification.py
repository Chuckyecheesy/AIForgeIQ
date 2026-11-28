"""Document classification, language detection and the privacy deny-list gate.

Classification runs on the document title plus the parsed evidence text; the
privacy gate runs on the title/filename **before** parsing and again on the
extracted text, so internal-only material never reaches the index
(``specs/document-ingestion.md``; ``seed/demo-corpus-manifest.md``).
"""

from __future__ import annotations

import re
import unicodedata

PRIVACY_MARKERS = (
    "hr_export",
    "hr-export",
    "do_not_share",
    "do-not-share",
    "dont_share",
    "capability-statement",
    "capability_statement",
    "internal_payroll",
)

INTERNAL_TEXT_MARKERS = (
    "do not share",
    "do not distribute",
    "internal draft",
)

_DOMAIN_KEYWORDS = (
    "aluminium",
    "aluminum",
    "alloy",
    "alliage",
    "mass",
    "kg",
    "recycl",
    "carbon",
    "co2",
    "supplier",
    "fournisseur",
    "weld",
    "drawing",
    "material",
    "materiau",
    "filler",
    "bracket",
    "certif",
    "iso 9001",
    "part number",
    "dimensions",
)

_DOMAIN_PATTERNS = tuple(
    re.compile(re.escape(keyword) if keyword == "co2" else r"\b" + re.escape(keyword) + r"\b")
    for keyword in _DOMAIN_KEYWORDS
) + (re.compile("%"),)

_FRENCH_HINTS = (
    "fiche",
    "teneur",
    "alliage",
    "technique",
    "recycle",
    "fournisseur",
    "societe",
    "commande",
    "donnee",
)

_FRENCH_CHARS = frozenset("éèêëàâçùûôîïœ")


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", (text or "").lower())
    ascii_text = decomposed.encode("ascii", "ignore").decode("ascii")
    return " ".join(ascii_text.split())


def is_privacy_blocked(title: str, filename: str | None = None) -> bool:
    """True when the document matches the corpus privacy deny-list."""
    haystack = _normalize(f"{title or ''} {filename or ''}")
    return any(marker in haystack for marker in PRIVACY_MARKERS)


def contains_internal_markers(text: str) -> bool:
    normalized = _normalize(text)
    return any(marker in normalized for marker in INTERNAL_TEXT_MARKERS)


def detect_language(text: str) -> str:
    normalized = _normalize(text)
    if not normalized:
        return "en"
    hints = sum(1 for hint in _FRENCH_HINTS if hint in normalized)
    accents = sum(1 for char in (text or "") if char.lower() in _FRENCH_CHARS)
    return "fr" if (hints + accents) >= 2 else "en"


def _doc_type(title: str, normalized_text: str) -> str:
    haystack = _normalize(title) + " " + normalized_text
    if "declaration" in haystack:
        return "supplier_declaration"
    if "spec" in haystack:
        return "product_spec"
    if "record" in haystack or "bom" in haystack:
        return "manufacturing_record"
    if "fiche" in haystack:
        return "technical_datasheet"
    if "dpp" in haystack or "passport" in haystack:
        return "dpp_draft"
    return "unknown"


def classify_document(title: str, units: list[dict]) -> dict:
    """Classify a parsed document into ``doc_type``, ``language`` and ``relevance``."""
    text = "\n".join(str(unit.get("text") or "") for unit in units)
    normalized = _normalize(text)

    if not normalized.strip():
        # Nothing extractable: let the parser decide (e.g. unparseable scan).
        relevance, parked_reason = "relevant", None
    elif any(pattern.search(normalized) for pattern in _DOMAIN_PATTERNS):
        relevance, parked_reason = "relevant", None
    else:
        relevance, parked_reason = "noise", "no product-relevant content detected"

    return {
        "doc_type": _doc_type(title, normalized),
        "language": detect_language(text),
        "relevance": relevance,
        "parked_reason": parked_reason,
    }
