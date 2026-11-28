"""Deterministic candidate-claim extraction (the MockLLM structured output).

Reads labelled evidence: ``Label: value`` lines inside PDF page / plaintext /
webpage units, and label/value cell pairs on one spreadsheet row (column A
label, column B value). Every candidate keeps the evidence unit that produced
it so the graph can link provenance instead of guessing. ``[TBD]``-style
placeholders become gap signals, never claim values
(``specs/document-ingestion.md`` §Gap policy).
"""

from __future__ import annotations

import re
import unicodedata

_TBD_VALUES = {
    "",
    "-",
    "?",
    "tbd",
    "[tbd]",
    "tba",
    "tbc",
    "n/a",
    "to confirm",
    "to be confirmed",
    "pending",
}

_NUMBER_RE = re.compile(r"-?\d+(?:\.\d+)?")

_FIELD_RULES = (
    (
        re.compile(r"carbon footprint per part|carbon footprint per unit"),
        "carbon_footprint_per_part",
        None,
    ),
    (
        re.compile(r"carbon footprint per kg|carbon footprint"),
        "carbon_footprint_per_kg",
        "kg CO2e/kg",
    ),
    (re.compile(r"net mass|net weight|masse nette"), "net_mass_kg", "kg"),
    (re.compile(r"drawing revision|drawing rev|revision"), "drawing_revision", None),
    (re.compile(r"filler metal|filler"), "filler_metal", None),
    (
        re.compile(r"recycled .*content|teneur en aluminium recycl"),
        "recycled_content",
        "%",
    ),
    (re.compile(r"substances? of concern"), "substances_of_concern", None),
    (re.compile(r"^product$|product name"), "product_name", None),
    (re.compile(r"main materials?|^materials?$|material"), "main_materials", None),
    (re.compile(r"alloy|alliage"), "alloy", None),
    (re.compile(r"part number|product identifier"), "product_identifier", None),
)

_NUMERIC_FIELDS = {
    "net_mass_kg",
    "recycled_content",
    "carbon_footprint_per_kg",
    "carbon_footprint_per_part",
}

_MAX_LABEL_LENGTH = 64


def _normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", (text or "").lower())
    ascii_text = decomposed.encode("ascii", "ignore").decode("ascii")
    return " ".join(ascii_text.split())


def _match_field(label: str):
    normalized = _normalize(label)
    if not normalized or len(normalized) > _MAX_LABEL_LENGTH:
        return None
    for pattern, field_key, unit_hint in _FIELD_RULES:
        if pattern.search(normalized):
            return field_key, unit_hint
    return None


def _is_placeholder(raw_value: str) -> bool:
    return _normalize(raw_value).strip(" .") in _TBD_VALUES


def _split_line(line: str):
    for separator in (":", "："):
        if separator in line:
            label, _, raw = line.partition(separator)
            return label.strip(), raw.strip()
    return None, None


def _numeric_value(raw: str):
    match = _NUMBER_RE.search(raw)
    if match is None:
        return None
    number = float(match.group())
    return int(number) if number.is_integer() else number


def _evidence_scope(raw: str) -> str:
    normalized = _normalize(raw)
    if "typical" in normalized or "typique" in normalized:
        return "supplier_typical"
    if "lot" in normalized:
        return "supplier_lot"
    return "product_level"


def _candidate(rule, raw_value: str, evidence_unit: dict):
    field_key, unit_hint = rule
    if _is_placeholder(raw_value):
        return {
            "field_key": field_key,
            "value": None,
            "unit": None,
            "evidence_scope": "unknown",
            "evidence_unit": evidence_unit,
            "raw_value": raw_value,
            "is_gap": True,
            "gap_reason": f"placeholder value: {raw_value!r}",
        }

    value = _numeric_value(raw_value) if field_key in _NUMERIC_FIELDS else raw_value.strip()
    if value is None or value == "":
        return None

    unit_name = unit_hint
    if field_key == "carbon_footprint_per_part" and not unit_name:
        unit_name = "kg CO2e"

    return {
        "field_key": field_key,
        "value": value,
        "unit": unit_name,
        "evidence_scope": _evidence_scope(raw_value),
        "evidence_unit": evidence_unit,
        "raw_value": raw_value.strip(),
        "is_gap": False,
        "gap_reason": None,
    }


def _line_candidates(units: list[dict]):
    for unit in units:
        if unit.get("locator_type") == "cell":
            continue
        for line in str(unit.get("text") or "").splitlines():
            label, raw = _split_line(line)
            if label is None:
                continue
            rule = _match_field(label)
            if rule is None:
                continue
            candidate = _candidate(rule, raw, unit)
            if candidate is not None:
                yield candidate


def _cell_candidates(units: list[dict], product_part_number: str | None):
    grouped: dict[tuple, list[dict]] = {}
    sheets: set[str] = set()
    for unit in units:
        if unit.get("locator_type") != "cell":
            continue
        locator = unit.get("locator") or {}
        sheet = locator.get("sheet")
        row = locator.get("row")
        if sheet is None or row is None:
            continue
        sheets.add(str(sheet))
        grouped.setdefault((str(sheet), row), []).append(unit)

    in_scope: set[str] | None = None
    if product_part_number:
        matching = {
            name for name in sheets if product_part_number.lower() in name.lower()
        }
        if matching:
            in_scope = matching

    ordered_rows = sorted(grouped.items(), key=lambda item: (item[0][0], item[0][1]))
    for (sheet, _row), cells in ordered_rows:
        if in_scope is not None and sheet not in in_scope:
            continue
        cells.sort(key=lambda unit: str((unit.get("locator") or {}).get("col", "")))
        if len(cells) < 2:
            continue
        label_unit, value_unit = cells[0], cells[1]
        rule = _match_field(str(label_unit.get("text") or ""))
        if rule is None:
            continue
        candidate = _candidate(rule, str(value_unit.get("text") or "").strip(), value_unit)
        if candidate is not None:
            yield candidate


def extract_candidates(
    units: list[dict],
    *,
    product_part_number: str | None = None,
    doc_type: str | None = None,
) -> list[dict]:
    """Return deduplicated candidate claims with their source evidence unit."""
    candidates: list[dict] = []
    seen: set[tuple] = set()
    for candidate in [
        *_cell_candidates(units, product_part_number),
        *_line_candidates(units),
    ]:
        evidence_id = (candidate.get("evidence_unit") or {}).get("id")
        key = (candidate["field_key"], repr(candidate["value"]), evidence_id)
        if key in seen:
            continue
        seen.add(key)
        candidate["doc_type"] = doc_type
        candidates.append(candidate)
    return candidates
