"""Document parsing for AIForgeIQ Phase 2.

Extracts immutable evidence units from PDF, XLSX, plaintext and webpage
sources. Every unit carries a verifiable locator, character offsets and a
sha256 unit hash over the canonical locator + text.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

import httpx


def _unit_hash(locator_type: str, locator: dict, text: str) -> str:
    canonical = json.dumps(
        {"locator_type": locator_type, "locator": locator, "text": text},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _make_unit(locator_type: str, locator: dict, char_start: int, char_end: int, text: str) -> dict:
    return {
        "locator_type": locator_type,
        "locator": locator,
        "char_start": int(char_start),
        "char_end": int(char_end),
        "text": text,
        "text_en": None,
        "unit_hash": _unit_hash(locator_type, locator, text),
    }


def _offsets_in(haystack: str, needle: str, start: int = 0) -> tuple[int, int]:
    idx = haystack.find(needle, start)
    if idx < 0:
        return 0, len(needle)
    return idx, idx + len(needle)


# ---------------------------------------------------------------------------
# PDF (PyMuPDF) — page-level passages
# ---------------------------------------------------------------------------

def _parse_pdf(content: bytes) -> tuple[list[dict], int | None]:
    import pymupdf

    doc = pymupdf.open(stream=content, filetype="pdf")
    page_count = doc.page_count
    units: list[dict] = []
    for index in range(page_count):
        page = doc[index]
        text = page.get_text("text") or ""
        if not text.strip():
            continue
        locator = {"page": index + 1}
        units.append(_make_unit("page", locator, 0, len(text), text))
    doc.close()
    return units, page_count


# ---------------------------------------------------------------------------
# XLSX (openpyxl) — per-cell units across every sheet
# ---------------------------------------------------------------------------

def _column_letter(n: int) -> str:
    letter = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letter = chr(65 + rem) + letter
    return letter


def _parse_xlsx(content: bytes) -> list[dict]:
    from io import BytesIO

    from openpyxl import load_workbook

    workbook = load_workbook(BytesIO(content), data_only=True)
    units: list[dict] = []
    for sheet in workbook.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if cell.value is None:
                    continue
                text = str(cell.value)
                if not text.strip():
                    continue
                locator = {
                    "sheet": sheet.title,
                    "row": cell.row,
                    "col": _column_letter(cell.column),
                }
                units.append(_make_unit("cell", locator, 0, len(text), text))
    return units


# ---------------------------------------------------------------------------
# Plaintext — line units
# ---------------------------------------------------------------------------

def _parse_plaintext(content: bytes) -> list[dict]:
    text = content.decode("utf-8", errors="replace")
    full = text
    units: list[dict] = []
    offset = 0
    lines = full.splitlines(keepends=True)
    line_no = 0
    for line in lines:
        line_no += 1
        stripped = line.strip()
        start = offset
        offset += len(line)
        if not stripped:
            continue
        end = start + len(stripped)
        units.append(
            _make_unit("line", {"line": line_no}, start, end, stripped)
        )
    return units


# ---------------------------------------------------------------------------
# Webpage (httpx) — visible text only
# ---------------------------------------------------------------------------

_TAG_RE = re.compile(r"<[^>]+>")
_ENTITY_RE = [
    (re.compile("&amp;"), "&"),
    (re.compile("&lt;"), "<"),
    (re.compile("&gt;"), ">"),
    (re.compile("&quot;"), '"'),
    (re.compile("&apos;"), "'"),
    (re.compile("&#(\\d+);"), lambda m: chr(int(m.group(1)))),
    (re.compile("&#x([0-9a-fA-F]+);"), lambda m: chr(int(m.group(1), 16))),
]


def _visible_text(html: str) -> str:
    html = re.sub(r"(?is)<script.*?</script>", " ", html)
    html = re.sub(r"(?is)<style.*?</style>", " ", html)
    text = _TAG_RE.sub(" ", html)
    text = re.sub(r"\u00a0", " ", text)
    for pattern, repl in _ENTITY_RE:
        text = pattern.sub(repl, text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return text


def _parse_webpage_text(html: str, url: str) -> list[dict]:
    visible = _visible_text(html)
    lines = visible.split("\n")
    units: list[dict] = []
    offset = 0
    for line in lines:
        stripped = line.strip()
        line_len = len(line)
        if stripped:
            start = offset + line.find(stripped)
            end = start + len(stripped)
            units.append(
                _make_unit("url", {"url": url}, start, end, stripped)
            )
        offset += line_len + 1  # account for the newline separator
    return units


def parse_document(
    filename: str, content: bytes, mime_type: str | None = None
) -> dict[str, Any]:
    """Parse a document into evidence units.

    Returns {"units": [...], "page_count": int|None}. Unparseable documents
    (zero extractable chars) yield an empty units list.
    """
    units: list[dict] = []
    page_count: int | None = None
    name = (filename or "").lower()

    if name.endswith(".pdf") or (mime_type and "pdf" in mime_type):
        units, page_count = _parse_pdf(content)
    elif name.endswith(".xlsx") or (mime_type and "spreadsheet" in mime_type):
        units = _parse_xlsx(content)
    elif name.endswith((".txt", ".csv", ".eml")) or (
        mime_type and ("text" in mime_type or "csv" in mime_type)
    ):
        units = _parse_plaintext(content)
    else:
        # Fallback: treat as plaintext.
        units = _parse_plaintext(content)

    return {"units": units, "page_count": page_count}


def parse_webpage(url: str) -> dict[str, Any]:
    """Fetch a URL and extract its visible text as evidence units."""
    response = httpx.get(url, timeout=20.0, follow_redirects=True)
    response.raise_for_status()
    html = response.text
    units = _parse_webpage_text(html, url)
    return {"units": units}
