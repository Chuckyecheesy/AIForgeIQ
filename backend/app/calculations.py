"""Deterministic calculation engine (no network, no LLM arithmetic).

Every result is a pure function of verified claim values. A recompute inserts a
new ``calculations`` row and stamps the superseded row ``superseded``; the
passport reads only ``approved`` rows, so the latest calculation is never
confused with the latest approved one (``specs/database-schema.md``).

Passport-visible result: ``carbon_footprint_per_part`` (replaces the ``[TBD]``
gap). Internal-only results (operator UI + audit, never public):
``material_purchase_cost`` and ``sourcing_by_country_pct``. ``composition`` is a
cut-first normalization.

Calculation inputs are ordinary claims (so they keep full provenance and link to
the real invoice / workbook evidence unit) entered through the manual-entry path
with an internal field key. They are never part of the 25-field DPP denominator
and never appear in the public projection.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.models import Calculation, CalculationInput, Claim

BASE_CURRENCY = "CAD"

# V0 deterministic reference rates to the base currency. Fixed and illustrative;
# a claim may override the rate via ``extraction_meta.conversion_rate`` when the
# source document states one. Never fetched from the network.
RATES_TO_BASE: dict[str, float] = {
    "CAD": 1.0,
    "USD": 1.36,
    "EUR": 1.47,
    "GBP": 1.72,
    "MXN": 0.074,
}

FORMULA_VERSIONS: dict[str, str] = {
    "carbon_footprint_per_part": "cfp-v1",
    "material_purchase_cost": "mpc-v1",
    "sourcing_by_country_pct": "sbc-v1",
    "composition": "comp-norm-v1",
}

# Internal calculation-input field keys (never public, never in the denominator).
CALC_INPUT_FIELDS = frozenset(
    {
        "material_name",
        "material_quantity",
        "material_unit_price",
        "material_currency",
        "material_country",
    }
)

_ACTIVE_STATUSES = ("extracted", "needs_review")


class CalculationError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def utcnow() -> datetime:
    return datetime.now(UTC)


def _verified_by_field(session: Session, product_id: int) -> dict[str, Claim]:
    rows = session.scalars(
        select(Claim)
        .where(Claim.product_id == product_id, Claim.status == "verified")
        .order_by(Claim.id)
    ).all()
    latest: dict[str, Claim] = {}
    for claim in rows:
        latest[claim.field_key] = claim
    return latest


def _number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip().rstrip("% "))
    except (TypeError, ValueError):
        return None


def _rate_for(claim: Claim) -> float:
    meta = claim.extraction_meta if isinstance(claim.extraction_meta, dict) else {}
    override = meta.get("conversion_rate")
    if isinstance(override, (int, float)) and not isinstance(override, bool):
        return float(override)
    currency = (claim.currency or "").upper()
    return RATES_TO_BASE.get(currency, 1.0)


def _carbon_footprint_per_part(verified: dict[str, Claim]):
    per_kg = verified.get("carbon_footprint_per_kg")
    mass = verified.get("net_mass_kg")
    if per_kg is None or mass is None:
        return None
    per_kg_value = _number(per_kg.value)
    mass_value = _number(mass.value)
    if per_kg_value is None or mass_value is None:
        return None
    return {
        "value": round(per_kg_value * mass_value, 6),
        "unit": "kg CO2e",
        "inputs": [per_kg.id, mass.id],
        "currency": None,
        "conversion_rate": None,
    }


def _purchase_lines(session: Session, product_id: int) -> list[dict]:
    """Group internal calc-input claims into purchase line items.

    A line is a set of ``material_*`` claims that share a material name (or, when
    unnamed, a single quantity claim). Each line snapshots quantity, unit price,
    currency and country with their source claim ids.
    """
    rows = session.scalars(
        select(Claim)
        .where(
            Claim.product_id == product_id,
            Claim.field_key.in_(CALC_INPUT_FIELDS),
            Claim.status.in_(_ACTIVE_STATUSES + ("verified",)),
        )
        .order_by(Claim.id)
    ).all()

    def num(claim):
        return _number(claim.value) if claim is not None else None

    groups: dict[str, dict] = {}
    order: list[str] = []
    current_key: str | None = None
    for claim in rows:
        if claim.field_key == "material_name":
            # A named claim starts a new line; following unnamed claims attach to it.
            name = str(claim.value).strip() if claim.value is not None else None
            current_key = name or f"line-{claim.id}"
            if current_key not in groups:
                groups[current_key] = {
                    "name": name,
                    "quantity": None,
                    "unit_price": None,
                    "currency": None,
                    "country": None,
                    "claim_ids": [],
                }
                order.append(current_key)
            groups[current_key]["claim_ids"].append(int(claim.id))
            continue

        key = current_key or "line-default"
        if key not in groups:
            groups[key] = {
                "name": None,
                "quantity": None,
                "unit_price": None,
                "currency": None,
                "country": None,
                "claim_ids": [],
            }
            order.append(key)
        group = groups[key]
        group["claim_ids"].append(int(claim.id))
        if claim.field_key == "material_quantity":
            group["quantity"] = num(claim)
        elif claim.field_key == "material_unit_price":
            group["unit_price"] = num(claim)
        elif claim.field_key == "material_currency":
            group["currency"] = str(claim.value).strip().upper()
        elif claim.field_key == "material_country":
            group["country"] = str(claim.value).strip()

    lines = []
    for key in order:
        group = groups[key]
        qty = group["quantity"]
        price = group["unit_price"]
        if qty is None or price is None:
            continue
        currency = group["currency"] or "CAD"
        rate = RATES_TO_BASE.get(currency, 1.0)
        value = round(qty * price * rate, 6)
        lines.append(
            {
                "name": group["name"],
                "quantity": qty,
                "unit_price": price,
                "currency": currency,
                "conversion_rate": rate,
                "country": group["country"],
                "value": value,
                "claim_ids": group["claim_ids"],
            }
        )
    return lines


def _material_purchase_cost(session: Session, product_id: int):
    lines = _purchase_lines(session, product_id)
    if not lines:
        return None
    total = round(sum(line["value"] for line in lines), 6)
    claim_ids = sorted({cid for line in lines for cid in line["claim_ids"]})
    return {
        "value": total,
        "unit": BASE_CURRENCY,
        "inputs": claim_ids,
        "currency": BASE_CURRENCY,
        "conversion_rate": 1.0,
        "lines": [
            {k: line[k] for k in ("name", "quantity", "unit_price", "currency", "country", "value")}
            for line in lines
        ],
    }


def _sourcing_by_country(session: Session, product_id: int):
    lines = _purchase_lines(session, product_id)
    if not lines:
        return None
    total = sum(line["value"] for line in lines)
    if total <= 0:
        return None
    by_country: dict[str, float] = {}
    for line in lines:
        country = line["country"] or "unknown"
        by_country[country] = by_country.get(country, 0.0) + line["value"]
    pct = {country: round(value / total * 100, 4) for country, value in by_country.items()}
    claim_ids = sorted({cid for line in lines for cid in line["claim_ids"]})
    return {
        "value": pct,
        "unit": "%",
        "inputs": claim_ids,
        "currency": BASE_CURRENCY,
        "conversion_rate": 1.0,
    }


_COMPOSITION_SPLIT = __import__("re").compile(r"[^A-Za-z0-9.]+")


def _composition(verified: dict[str, Claim]):
    claim = verified.get("composition")
    if claim is None or claim.value is None:
        return None
    tokens = [
        token
        for token in _COMPOSITION_SPLIT.split(str(claim.value))
        if token and _number(token) is not None
    ]
    numbers = [_number(token) for token in tokens]
    numbers = [n for n in numbers if n is not None]
    if not numbers:
        return None
    total = sum(numbers)
    # Fractions (sum ~1.0) or percentages (sum ~100) are both acceptable; the
    # normalized result is always percentage by mass.
    scale = 100.0 if total <= 1.5 else 1.0
    normalized = [round(n * scale, 4) for n in numbers]
    target = 100.0
    status_ok = abs(sum(normalized) - target) <= 0.5
    return {
        "value": normalized,
        "unit": "%",
        "inputs": [claim.id],
        "currency": None,
        "conversion_rate": None,
        "sums_to_100": status_ok,
    }


_FORMULAS = {
    "carbon_footprint_per_part": _carbon_footprint_per_part,
    "material_purchase_cost": _material_purchase_cost,
    "sourcing_by_country_pct": _sourcing_by_country,
    "composition": _composition,
}


_SESSION_FORMULAS = frozenset({"material_purchase_cost", "sourcing_by_country_pct"})


def _compute(session: Session, product_id: int, formula_key: str):
    if formula_key in _SESSION_FORMULAS:
        return _FORMULAS[formula_key](session, product_id)
    verified = _verified_by_field(session, product_id)
    return _FORMULAS[formula_key](verified)


def _latest_approved(session: Session, product_id: int, formula_key: str):
    return session.scalars(
        select(Calculation)
        .where(
            Calculation.product_id == product_id,
            Calculation.formula_key == formula_key,
            Calculation.status == "approved",
        )
        .order_by(Calculation.id.desc())
    ).first()


def recalculate_product(session: Session, product_id: int) -> list[Calculation]:
    """Recompute every formula; insert a new row only when the result changed.

    Idempotent: a second call with unchanged verified inputs inserts nothing.
    A result whose inputs are all verified is auto-approved (deterministic
    arithmetic); a composition that does not sum to 100 is stored ``conflict``
    for human review rather than silently chosen.
    """
    created: list[Calculation] = []
    for formula_key, version in FORMULA_VERSIONS.items():
        result = _compute(session, product_id, formula_key)
        if result is None:
            # The value can no longer be derived (an input was un-approved, a
            # support withdrawn or a claim rejected). Retire the approved row so
            # the passport cannot keep publishing a number its inputs no longer
            # support; nothing new is approved.
            stale = _latest_approved(session, product_id, formula_key)
            if stale is not None:
                stale.status = "superseded"
            continue
        previous = _latest_approved(session, product_id, formula_key)
        if previous is not None and previous.output_value == result["value"]:
            continue

        status = "approved"
        if formula_key == "composition" and not result.get("sums_to_100", True):
            status = "conflict"

        if previous is not None:
            previous.status = "superseded"

        row = Calculation(
            product_id=product_id,
            formula_key=formula_key,
            formula_version=version,
            input_claim_ids=result["inputs"],
            output_value=result["value"],
            output_unit=result["unit"],
            currency=result.get("currency"),
            conversion_rate=result.get("conversion_rate"),
            status=status,
            approved_by="system:deterministic" if status == "approved" else None,
            approved_at=utcnow() if status == "approved" else None,
            supersedes_id=previous.id if previous is not None else None,
        )
        session.add(row)
        session.flush()
        for claim_id in result["inputs"]:
            claim = session.get(Claim, claim_id)
            session.add(
                CalculationInput(
                    calculation_id=row.id,
                    claim_id=claim_id,
                    input_value=claim.value if claim is not None else None,
                    unit=claim.unit if claim is not None else None,
                    currency=claim.currency if claim is not None else None,
                    conversion_rate=_rate_for(claim) if claim is not None else None,
                )
            )
        created.append(row)
    session.flush()
    return created


def approve_calculation(session: Session, calculation_id: int, *, actor: str | None = None):
    """Human acceptance of a provisional/conflict calculation (never the agent)."""
    from backend.app.review import ReviewError, ensure_human_actor

    try:
        operator = ensure_human_actor(actor)
    except ReviewError as exc:
        raise CalculationError(exc.status_code, exc.detail) from exc
    row = session.get(Calculation, int(calculation_id))
    if row is None:
        raise CalculationError(404, "calculation not found")
    if row.status == "approved":
        return row
    row.status = "approved"
    row.approved_by = operator
    row.approved_at = utcnow()
    session.commit()
    return row


def serialize_calculation(session: Session, row: Calculation) -> dict:
    inputs = session.scalars(
        select(CalculationInput)
        .where(CalculationInput.calculation_id == row.id)
        .order_by(CalculationInput.id)
    ).all()
    return {
        "id": row.id,
        "product_id": row.product_id,
        "formula_key": row.formula_key,
        "formula_version": row.formula_version,
        "input_claim_ids": row.input_claim_ids,
        "output_value": row.output_value,
        "output_unit": row.output_unit,
        "currency": row.currency,
        "conversion_rate": row.conversion_rate,
        "status": row.status,
        "approved_by": row.approved_by,
        "approved_at": row.approved_at.isoformat() if row.approved_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "supersedes_id": row.supersedes_id,
        "inputs": [
            {
                "claim_id": item.claim_id,
                "input_value": item.input_value,
                "unit": item.unit,
                "currency": item.currency,
                "conversion_rate": item.conversion_rate,
            }
            for item in inputs
        ],
    }


def latest_approved_value(session: Session, product_id: int, formula_key: str):
    row = _latest_approved(session, product_id, formula_key)
    return row.output_value if row is not None else None