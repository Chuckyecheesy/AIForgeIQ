"""Deterministic candidate-claim extraction (the MockLLM structured output).

Reads labelled evidence from real-world document shapes:

* PDF page / plaintext / webpage text — both inline ``Label: value`` and
  flattened tables where the label sits on its own line above the value
  (``Mass`` / ``1.42 kg``). The scanner finds known field labels, rejects
  mid-sentence matches unless a ``:`` or line break follows a short qualifier
  (``Mass (net)``, ``Contenu recyclé / typique``), and takes the value window up
  to the next label or known non-field table label.
* Spreadsheets — a label cell and the next populated cell on the same row
  (draft DPP: column B label → column C value), sheet-scoped to the product's
  part number so other variants' tabs never yield claims.

Every candidate keeps the evidence unit that produced it. ``[TBD]``-style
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

_MAX_LABEL_TAIL = 60
_MAX_WINDOW = 260
_MAX_TEXT_VALUE = 300

_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")
_HS_CODE_RE = re.compile(r"\d{4}(?:\.\d+)?")

# Short qualifiers that may sit between a label and its delimiter.
_QUALIFIERS = {
    "typical",
    "typique",
    "value",
    "valeur",
    "net",
    "gross",
    "brut",
    "approx",
    "approximately",
    "aluminium",
    "aluminum",
}

_STOP_LABELS = (
    r"\bpage\b",
    r"\bfinish\b",
    r"\bdate\b",
    r"\brevision\b",
    r"\bdrawn\b",
    r"\bchecked\b",
    r"\bscale\b",
    r"\bsheet\b",
    r"\bstatus\b",
    r"\bsource\b",
    r"\bcomment\b",
    r"welding certification",
    r"surface treatment",
    r"\blot\b",
    r"overall size",
    r"fasteners",
    r"date de publication",
    r"dwg no",
    r"applications courantes",
    r"tolerances",
    r"soudabilite",
    r"\bqty\b",
    r"\buom\b",
    r"unit cost",
    r"ext cost",
    r"melt / cast",
    r"input p/n",
    r"used in",
    r"evidence on file",
    r"supplier cusma cert",
    r"supplier says",
    r"nominal mass",
    r"bill of materials",
    r"part no\.?",
    r"\bbusiness number\b",
    r"\btel\b",
    r"\bfax\b",
)

_STOP_PATTERNS = tuple(re.compile(pattern) for pattern in _STOP_LABELS)

# (field_key, label pattern, kind, unit hint) — most specific first.
_FIELD_RULES = (
    (
        "carbon_footprint_per_part",
        r"carbon footprint[^a-z0-9]{0,6}per part|empreinte carbone par piece|footprint per part",
        "numeric",
        "kg CO2e",
    ),
    (
        "carbon_footprint_per_kg",
        r"carbon footprint|empreinte carbone",
        "numeric",
        "kg CO2e/kg",
    ),
    ("net_mass_kg", r"net mass|(?<![-\w])mass\b|(?<![-\w])masse\b", "numeric", "kg"),
    (
        "recycled_content",
        r"recycled[^:\n]{0,30}content|contenu recycle|teneur en aluminium recycle",
        "numeric",
        "%",
    ),
    ("drawing_revision", r"drawing revision|(?<![-\w])drawing\b", "text", None),
    ("filler_metal", r"filler metal|(?<![-\w])filler\b", "text", None),
    (
        "substances_of_concern",
        r"substances? of concern|substances? preoccupantes",
        "text",
        None,
    ),
    ("product_description", r"product description|(?<![-\w])description\b", "text", None),
    ("product_name", r"product name|nom du produit", "text", None),
    (
        "product_identifier",
        r"product id|part number|customer p/n|product identifier",
        "text",
        None,
    ),
    ("hs_code", r"hs code|\bhs\b", "text", None),
    ("other_materials", r"other materials", "text", None),
    ("main_materials", r"main materials?|(?<![-\w])materials?\b", "text", None),
    (
        "alloy",
        r"(?<![-\w])alloy\b|alliages? couverts?|(?<![-\w])alliage\b",
        "text",
        None,
    ),
    ("manufacturer", r"(?<![-\w])manufacturer\b|fabricant", "text", None),
    (
        "country_of_manufacture",
        r"country of manufacture|pays de fabrication",
        "text",
        None,
    ),
    (
        "country_of_metal_cast",
        r"origin of aluminium|country of (?:metal )?cast|pays de coulee",
        "text",
        None,
    ),
    (
        "quality_certifications",
        r"quality certification|supplier certificates?|(?<![-\w])certifications?\b",
        "text",
        None,
    ),
    (
        "repairability_disassembly",
        r"repair ?/ ?disassembly|reparabilite",
        "text",
        None,
    ),
    (
        "manufacturing_process",
        r"manufacturing process|processus de fabrication",
        "text",
        None,
    ),
)

_COMPILED_RULES = tuple(
    (field_key, re.compile(pattern), kind, unit_hint)
    for field_key, pattern, kind, unit_hint in _FIELD_RULES
)


def _normalize(text: str) -> str:
    """Lowercase, strip diacritics, keep newlines/punctuation/numbers."""
    decomposed = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _collapse(text: str) -> str:
    return " ".join(text.split())


def _is_placeholder(raw: str) -> bool:
    normalized = _collapse(_normalize(raw)).strip(" .")
    return normalized in _TBD_VALUES


# Words that may accompany a label inside one table cell
# ("Mass (net)", "Manufacturer quality certification").
_LABEL_MODIFIERS = {
    "manufacturer",
    "supplier",
    "product",
    "quality",
    "main",
    "other",
    "net",
    "gross",
    "typical",
    "typique",
    "value",
    "valeur",
    "aluminium",
    "aluminum",
    "metal",
    "country",
    "origin",
    "of",
    "the",
    "de",
    "du",
    "la",
    "per",
    "kg",
    "part",
    "hs",
    "code",
    "id",
    "name",
    "revision",
}


def _match_field(label: str, *, require_full: bool = False):
    """Return the most specific field rule for a label.

    ``require_full`` is used for spreadsheet cells: the cell must be primarily
    the label (only connective/qualifier words may remain), which stops a
    ``Source`` cell such as "Drawing AMB-230-D01 Rev A" from being read as a
    drawing label with the neighbouring "done" status as its value.
    """
    normalized = _collapse(_normalize(label))
    if not normalized:
        return None
    best: tuple[int, tuple] | None = None
    for field_key, pattern, kind, unit_hint in _COMPILED_RULES:
        for match in pattern.finditer(normalized):
            if require_full:
                leftover = normalized[:match.start()] + " " + normalized[match.end():]
                leftover = re.sub(r"[^a-z0-9 ]+", " ", leftover)
                if any(word not in _LABEL_MODIFIERS for word in leftover.split()):
                    continue
            span = match.end() - match.start()
            if best is None or span > best[0]:
                best = (span, (field_key, kind, unit_hint))
    return best[1] if best is not None else None


def _is_stop_label(label: str) -> bool:
    normalized = _collapse(_normalize(label))
    return any(pattern.fullmatch(normalized) or pattern.search(normalized) for pattern in _STOP_PATTERNS)


def _delimiter_offset(text: str, start: int) -> int | None:
    """Return the offset just past the label delimiter, or None if this is no label."""
    tail = text[start:start + _MAX_LABEL_TAIL]
    colon = tail.find(":")
    newline = tail.find("\n")
    candidates = [index for index in (colon, newline) if index >= 0]
    if not candidates:
        return None
    delimiter = min(candidates)
    between = tail[:delimiter].strip().strip("()").strip()
    if delimiter == colon:
        return start + colon + 1
    if not between:
        return start + newline + 1
    if between in _QUALIFIERS or _collapse(between).strip("- ") in _QUALIFIERS:
        return start + newline + 1
    return None


def _number(raw: str):
    match = _NUMBER_RE.search(raw)
    if match is None:
        return None
    value = float(match.group().replace(",", "."))
    return int(value) if value.is_integer() else value


def _leading_value_text(raw: str) -> str:
    lines = [line for line in raw.splitlines() if line.strip()]
    while lines:
        head = _collapse(_normalize(lines[0])).strip("() .")
        if head in _QUALIFIERS:
            lines.pop(0)
            continue
        break
    return lines[0] if lines else ""


def _evidence_scope(raw: str) -> str:
    normalized = _normalize(raw)
    if "typical" in normalized or "typique" in normalized:
        return "supplier_typical"
    if "lot" in normalized:
        return "supplier_lot"
    return "product_level"


def _clean_text_value(raw: str) -> str | None:
    lines = []
    for line in raw.splitlines():
        cleaned = line.strip().strip("\u00b7|:;,-\u2013 ").strip()
        if cleaned:
            lines.append(cleaned)
    if not lines:
        return None
    joined = lines[0]
    if (
        len(lines) > 1
        and len(joined) < 60
        and len(lines[1]) < 60
        and not joined.endswith((".", ";"))
        and ":" not in lines[1]
        and _match_field(lines[1]) is None
        and not _is_stop_label(lines[1])
    ):
        joined = f"{joined} {lines[1]}"
    joined = _collapse(joined)[:_MAX_TEXT_VALUE]
    return joined or None


def _build_candidate(rule, raw: str, evidence_unit: dict):
    field_key, kind, unit_hint = rule
    raw = (raw or "").strip()
    if not raw:
        return None

    if _is_placeholder(raw):
        return {
            "field_key": field_key,
            "value": None,
            "unit": None,
            "evidence_scope": "unknown",
            "evidence_unit": evidence_unit,
            "raw_value": raw,
            "is_gap": True,
            "gap_reason": f"placeholder value: {raw!r}",
        }

    if kind == "numeric":
        # The number must sit in the value itself (or after a qualifier line),
        # never deep inside a table that merely follows the label.
        value = _number(_leading_value_text(raw))
        if value is None:
            return None
        if field_key == "recycled_content":
            if "%" not in raw and value <= 1:
                value = round(value * 100, 4)
            unit_name = "%"
        else:
            unit_name = unit_hint
    else:
        value = _clean_text_value(raw)
        if value is None:
            return None
        unit_name = None
        if field_key == "hs_code":
            match = _HS_CODE_RE.search(value)
            if match is None:
                return None
            value = match.group()

    return {
        "field_key": field_key,
        "value": value,
        "unit": unit_name,
        "evidence_scope": _evidence_scope(raw),
        "evidence_unit": evidence_unit,
        "raw_value": _collapse(raw)[:200],
        "is_gap": False,
        "gap_reason": None,
    }


def _text_candidates(units: list[dict]):
    for unit in units:
        if unit.get("locator_type") == "cell":
            continue
        original = str(unit.get("text") or "")
        text = _normalize(original)
        if not text.strip():
            continue

        stop_spans = [match.span() for pattern in _STOP_PATTERNS for match in pattern.finditer(text)]

        matches = []
        for rule in _COMPILED_RULES:
            field_key, pattern, kind, unit_hint = rule
            for match in pattern.finditer(text):
                start, end = match.span()
                if any(stop_start <= start and end <= stop_end for stop_start, stop_end in stop_spans):
                    continue
                matches.append((start, end, (field_key, kind, unit_hint)))

        # Prefer the longest label match at a shared start (main material > material).
        deduped = {}
        for start, end, rule in matches:
            current = deduped.get(start)
            if current is None or end > current[1]:
                deduped[start] = (start, end, rule)
        ordered = sorted(deduped.values(), key=lambda item: item[0])

        for index, (start, end, rule) in enumerate(ordered):
            value_start = _delimiter_offset(text, end)
            if value_start is None:
                continue
            window_end = len(text)
            if index + 1 < len(ordered):
                window_end = min(window_end, ordered[index + 1][0])
            for stop_start, _stop_end in stop_spans:
                if stop_start >= value_start:
                    window_end = min(window_end, stop_start)
            window_end = min(window_end, value_start + _MAX_WINDOW)
            # Normalization preserves character offsets, so slice the original
            # text to keep the author's casing and accents in the claim value.
            candidate = _build_candidate(rule, original[value_start:window_end], unit)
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
        matching = {name for name in sheets if product_part_number.lower() in name.lower()}
        if matching:
            in_scope = matching

    ordered_rows = sorted(grouped.items(), key=lambda item: (item[0][0], item[0][1]))
    for (sheet, _row), cells in ordered_rows:
        if in_scope is not None and sheet not in in_scope:
            continue
        cells.sort(key=lambda unit: str((unit.get("locator") or {}).get("col", "")))
        for index, label_unit in enumerate(cells[:-1]):
            label = str(label_unit.get("text") or "")
            if _is_stop_label(label):
                continue
            rule = _match_field(label, require_full=True)
            if rule is None:
                continue
            value_unit = cells[index + 1]
            value_text = str(value_unit.get("text") or "")
            # A neighbouring label/header cell is not a value.
            if _is_stop_label(value_text) or _match_field(value_text) is not None:
                continue
            candidate = _build_candidate(rule, value_text, value_unit)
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
        *_text_candidates(units),
    ]:
        evidence_id = (candidate.get("evidence_unit") or {}).get("id")
        key = (candidate["field_key"], repr(candidate["value"]), evidence_id)
        if key in seen:
            continue
        seen.add(key)
        candidate["doc_type"] = doc_type
        candidates.append(candidate)
    return candidates
