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
# Variant markers used as section boundaries in multi-product prose
# ("AMB-210 — Welded Steel Motor-Mount Bracket").
_VARIANT_RE = re.compile(r"\bamb[- ]?(\d{3})\b")

# Flattened per-lot environmental tables (fiche rev2026-05): a ``Numéro de lot``
# header followed by lot id / recycled % / carbon triples. Each row is lot-scoped
# evidence, so the header labels must never be read as one scalar value — that
# turned the lot number ``26-0611`` into ``carbon_footprint_per_kg = 26``
# (``docs/decisions-log.md`` D-025).
_LOT_TABLE_HEADER_RE = re.compile(r"numeros? de lot|lot numbers?|lot no\.?")
_LOT_ID_RE = re.compile(r"^\d{2}-\d{4}$")
_LOT_PERCENT_RE = re.compile(r"^\d+(?:[.,]\d+)?\s*%$")
_LOT_CARBON_RE = re.compile(r"^\d+(?:[.,]\d+)?\s*kg\s*co2e\s*/\s*kg$")
_LOT_HEADER_LOOKBACK = 6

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


def _target_variant(product_part_number: str | None) -> str | None:
    """Part-number digits of the product a claim must belong to ("230")."""
    if not product_part_number:
        return None
    match = _VARIANT_RE.search(_normalize(product_part_number))
    return match.group(1) if match is not None else None


# Characters that may precede a variant heading at the start of a line
# ("• AMB-230 — TIG-Welded …", "- AMB-210 - Welded …").
_HEADING_PREFIX_CHARS = " \t\u2022\u00b7-*\u2013\u2014"


def _variant_sections(text: str) -> list[tuple[int, str]]:
    """Line-leading AMB-### markers, i.e. variant section headings.

    Part numbers inside sentences ("Drawing revision: AMB-230-D01 Rev A") are
    not section boundaries, so the value they belong to is never truncated.
    """
    sections: list[tuple[int, str]] = []
    for match in _VARIANT_RE.finditer(text):
        line_start = text.rfind("\n", 0, match.start()) + 1
        prefix = text[line_start:match.start()]
        if prefix.strip(_HEADING_PREFIX_CHARS):
            continue
        sections.append((match.start(), match.group(1)))
    return sections


def _section_variant(sections: list[tuple[int, str]], position: int) -> str | None:
    """Nearest AMB-### marker preceding ``position`` — the current section."""
    found: str | None = None
    for start, variant in sections:
        if start > position:
            break
        found = variant
    return found


#: Words that end a line without ending its sentence: a PDF or web page wraps
#: mid-phrase, so the next line is still part of the same value.
_CONTINUATION_WORDS = {
    "a",
    "an",
    "and",
    "as",
    "at",
    "by",
    "for",
    "from",
    "in",
    "of",
    "on",
    "or",
    "per",
    "the",
    "to",
    "which",
    "with",
}

#: Marks that start a new bullet, i.e. a new fact rather than a wrapped line.
_BULLET_MARKS = "\u2022\u00b7-\u2013\u2014*"

#: A supplier datasheet states grade-level typical figures, never a measured
#: value for one finished part (``docs/decisions-log.md`` D-040).
_SUPPLIER_DATASHEET_RE = re.compile(r"fiche technique|technical datasheet|data ?sheet")

#: Fields whose value is a property of the supplier's material rather than of
#: the finished part: the applicability hotspots of
#: ``specs/claim-lifecycle.md``.
_MATERIAL_LEVEL_FIELDS = frozenset({"recycled_content", "carbon_footprint_per_kg"})

#: How much of a spreadsheet row's trailing cells is read as scope context.
_MAX_CONTEXT_CHARS = 240


def _evidence_scope(raw: str, *, context: str = "", field_key: str | None = None) -> str:
    """Applicability tag from the value and the row that states it.

    ``context`` is what the same row says beside the value — a spreadsheet's
    source, status and comment columns. The draft DPP records
    ``Recycled content | 0.3 | source: Alumarel fiche technique | comment:
    typical value``: the value cell alone reads as a product-level fact, while
    the row says it is the supplier's typical figure
    (``docs/decisions-log.md`` D-040).
    """
    normalized = _normalize(f"{context} {raw}".strip())
    if "typical" in normalized or "typique" in normalized:
        return "supplier_typical"
    if "lot" in normalized or "batch" in normalized:
        return "supplier_lot"
    if field_key in _MATERIAL_LEVEL_FIELDS and _SUPPLIER_DATASHEET_RE.search(normalized):
        # A draft that copies a supplier datasheet's environmental figure is a
        # grade-level value: the brief's rule is that a supplier's recycled %
        # is not the product's recycled %.
        return "supplier_typical"
    return "product_level"


def _continues(value: str, next_line: str) -> bool:
    """Whether a wrapped line continues this value, or starts a new fact."""
    tail = value.rstrip()
    if tail.endswith((".", "!", "?", ";", ":")):
        return False
    if next_line.lstrip()[:1] in _BULLET_MARKS:
        return False
    if tail.endswith((",", "-", "(", "/")):
        return True
    if tail.rsplit(" ", 1)[-1].lower() in _CONTINUATION_WORDS:
        return True
    head = next_line.lstrip()[:1]
    # A wrapped line resumes mid-sentence, so it starts lower-case.
    return bool(head) and head.islower()


def _clean_text_value(raw: str) -> str | None:
    """One text value, rejoining the lines the document wrapped.

    A wrapped sentence is still one value: taking only its first line cut
    ``…aluminium (6061-T6) for`` off the AMB-230 material description
    (``docs/decisions-log.md`` D-040). Joining stops at a bullet, a known
    label, a stop label or a finished sentence, so one value never swallows
    the next field.
    """
    entries: list[tuple[str, str]] = []
    for line in raw.splitlines():
        cleaned = line.strip().strip("\u00b7|:;,-\u2013 ").strip()
        if cleaned:
            entries.append((line, cleaned))
    if not entries:
        return None
    joined = entries[0][1]
    for raw_line, cleaned in entries[1:]:
        if len(joined) >= _MAX_TEXT_VALUE:
            break
        if not _continues(joined, raw_line):
            break
        if _match_field(cleaned) is not None or _is_stop_label(cleaned):
            break
        candidate = f"{joined} {cleaned}"
        if len(candidate) > _MAX_TEXT_VALUE:
            break
        joined = candidate
    joined = _collapse(joined)[:_MAX_TEXT_VALUE]
    return joined or None


def normalize_recycled_content(value, raw: str):
    """Normalize recycled content to whole percent (``0.3`` -> ``30``).

    A bare fraction (<= 1) with no percent sign in its source text is a
    proportion, not a percentage. Every extraction path must apply this rule:
    when the LLM path skipped it, the DPP draft's ``0.3`` competed with the
    supplier's ``30 %`` and raised a false conflict (``docs/decisions-log.md``
    D-021 addendum). Non-numeric values pass through untouched.
    """
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return value
    if "%" not in (raw or "") and value <= 1:
        return round(float(value) * 100, 4)
    return value


def _build_candidate(rule, raw: str, evidence_unit: dict, *, context: str = ""):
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
            value = normalize_recycled_content(value, raw)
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
        "evidence_scope": _evidence_scope(raw, context=context, field_key=field_key),
        "evidence_unit": evidence_unit,
        "raw_value": _collapse(raw)[:200],
        "is_gap": False,
        "gap_reason": None,
    }


def _non_empty_lines(text: str) -> list[tuple[int, str]]:
    """Lines with their offsets; normalization keeps offsets aligned."""
    entries: list[tuple[int, str]] = []
    position = 0
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if stripped:
            entries.append((position, stripped))
        position += len(line)
    return entries


def _lot_header_offset(entries: list[tuple[int, str]], index: int) -> int | None:
    """Offset of the ``Numéro de lot`` header above a lot id, if any."""
    for back in range(index - 1, max(-1, index - 1 - _LOT_HEADER_LOOKBACK), -1):
        if _LOT_TABLE_HEADER_RE.search(_normalize(entries[back][1])):
            return entries[back][0]
    return None


def _lot_table_blocks(text: str) -> list[dict]:
    """Flattened per-lot tables: their rows and the span they occupy.

    A block is a ``Numéro de lot`` header plus consecutive ``lot id`` /
    ``recycled %`` / ``carbon`` triplets; a table's later rows are recognised by
    position, so the second and third lot never need their own header. Returns
    ``[{start, end, rows}]`` with offsets into ``text`` itself, and each row
    carries the document's own numbers.
    """
    entries = _non_empty_lines(text)
    blocks: list[dict] = []
    inside: int | None = None
    next_row = -1
    index = 0
    while index < len(entries):
        start, line = entries[index]
        if index + 2 >= len(entries) or not _LOT_ID_RE.match(_normalize(line).strip()):
            index += 1
            continue
        percent_line = _collapse(_normalize(entries[index + 1][1]))
        carbon_line = _collapse(_normalize(entries[index + 2][1]))
        if not (_LOT_PERCENT_RE.match(percent_line) and _LOT_CARBON_RE.match(carbon_line)):
            index += 1
            continue
        header = inside if index == next_row else _lot_header_offset(entries, index)
        if header is None:
            index += 1
            continue
        end = entries[index + 2][0] + len(entries[index + 2][1])
        row = {
            "lot": line.strip(),
            "recycled": _number(entries[index + 1][1]),
            "carbon": _number(entries[index + 2][1]),
            "start": start,
            "end": end,
        }
        if blocks and blocks[-1]["header"] == header:
            blocks[-1]["rows"].append(row)
            blocks[-1]["end"] = end
        else:
            blocks.append({"header": header, "start": header, "end": end, "rows": [row]})
        inside, next_row = header, index + 3
        index += 3
    return blocks


def _lot_candidates(units: list[dict]):
    """Lot-scoped recycled-content and carbon claims from per-lot tables."""
    for unit in units:
        if unit.get("locator_type") == "cell":
            continue
        original = str(unit.get("text") or "")
        if not original.strip():
            continue
        # Offsets are taken from the original text, so the raw provenance slice
        # keeps the author's accents instead of a normalized copy.
        for block in _lot_table_blocks(original):
            for row in block["rows"]:
                # Verbatim rows, so the provenance carries the lot id itself.
                raw = _collapse(original[row["start"]:row["end"]])[:200]
                for field_key, value, unit_name in (
                    ("recycled_content", row["recycled"], "%"),
                    ("carbon_footprint_per_kg", row["carbon"], "kg CO2e/kg"),
                ):
                    if value is None:
                        continue
                    yield {
                        "field_key": field_key,
                        "value": value,
                        "unit": unit_name,
                        "evidence_scope": "supplier_lot",
                        "evidence_unit": unit,
                        "raw_value": raw,
                        "is_gap": False,
                        "gap_reason": None,
                        "lot": row["lot"],
                    }


def _text_candidates(units: list[dict], target_variant: str | None = None):
    for unit in units:
        if unit.get("locator_type") == "cell":
            continue
        original = str(unit.get("text") or "")
        text = _normalize(original)
        if not text.strip():
            continue

        # Multi-variant prose (the AMB Series overview) is scoped by its
        # variant headings: a candidate belongs only to the section it sits in.
        sections = _variant_sections(text)
        # Content that precedes the product's own section in a multi-variant
        # document is series-level copy about other variants, not a claim.
        first_target = next(
            (
                section_start
                for section_start, variant in sections
                if variant == target_variant
            ),
            None,
        )

        stop_spans = [match.span() for pattern in _STOP_PATTERNS for match in pattern.finditer(text)]
        # Per-lot tables are read as lot-scoped rows below, never as scalars.
        stop_spans.extend(
            (block["start"], block["end"]) for block in _lot_table_blocks(text)
        )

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
            if target_variant is not None:
                section = _section_variant(sections, start)
                if section is not None and section != target_variant:
                    continue
                if section is None and first_target is not None and first_target > start:
                    continue
            value_start = _delimiter_offset(text, end)
            if value_start is None:
                continue
            window_end = len(text)
            if index + 1 < len(ordered):
                window_end = min(window_end, ordered[index + 1][0])
            for stop_start, _stop_end in stop_spans:
                if stop_start >= value_start:
                    window_end = min(window_end, stop_start)
            # A following variant heading ends the value: the next product's
            # description is not part of this product's claim. A heading that
            # *is* the value ("P/N" / "AMB-230") is not a boundary.
            for section_start, _variant in sections:
                if section_start < value_start:
                    continue
                if not text[value_start:section_start].strip():
                    continue
                window_end = min(window_end, section_start)
                break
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
            # The rest of the row (source, status, comment) says how far the
            # value applies: "Alumarel fiche technique" + "typical value" is
            # a supplier figure, not a measured product fact.
            context = _collapse(
                " ".join(str(cell.get("text") or "") for cell in cells[index + 2 :])
            )[:_MAX_CONTEXT_CHARS]
            candidate = _build_candidate(rule, value_text, value_unit, context=context)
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
    target_variant = _target_variant(product_part_number)
    for candidate in [
        *_cell_candidates(units, product_part_number),
        *_text_candidates(units, target_variant),
        *_lot_candidates(units),
    ]:
        evidence_id = (candidate.get("evidence_unit") or {}).get("id")
        # A lot row is its own fact: the same percentage for a named lot must not
        # collapse into the supplier-typical value. Generic duplicates of one
        # field/value/passage still collapse (first match wins, most qualified
        # scope first), which keeps a passage from yielding two scopes at once.
        key = (
            candidate["field_key"],
            repr(candidate["value"]),
            candidate.get("lot"),
            evidence_id,
        )
        if key in seen:
            continue
        seen.add(key)
        candidate["doc_type"] = doc_type
        candidates.append(candidate)
    return candidates
