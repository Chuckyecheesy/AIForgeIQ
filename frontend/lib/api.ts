/**
 * Thin client for the FastAPI operator surface (``specs/api-specification.md``).
 *
 * The V0 dashboard is single-operator: there is no auth layer, so the product
 * id and API base come from public env vars with demo defaults.
 */

const API_BASE = (
  process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000"
).replace(/\/$/, "");

export const PRODUCT_ID = Number(process.env.NEXT_PUBLIC_PRODUCT_ID ?? "1");

export type Claim = {
  id: number;
  product_id: number;
  field_key: string;
  value: unknown;
  unit: string | null;
  evidence_scope: string;
  status: string;
  origin: string;
  edited_by_operator: boolean;
  extraction_meta: Record<string, unknown>;
  source_document_version_id: number | null;
  evidence_ids: number[];
  created_at: string | null;
  updated_at: string | null;
};

export type ReconciliationAssessment = {
  id: number;
  product_id: number;
  field_key: string;
  new_claim_id: number;
  existing_claim_ids: number[];
  classification: string;
  ai_explanation: string;
  evidence_ids: number[];
  created_at: string | null;
  resolved_approval_id: number | null;
};

export type CalculationInput = {
  claim_id: number;
  input_value: unknown;
  unit: string | null;
  currency: string | null;
  conversion_rate: number | null;
};

export type Calculation = {
  id: number;
  product_id: number;
  formula_key: string;
  formula_version: string;
  input_claim_ids: number[];
  output_value: unknown;
  output_unit: string | null;
  currency: string | null;
  conversion_rate: number | null;
  status: string;
  approved_by: string | null;
  approved_at: string | null;
  created_at: string | null;
  supersedes_id: number | null;
  inputs: CalculationInput[];
};

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { "content-type": "application/json", ...(init?.headers ?? {}) },
    cache: "no-store",
  });
  const text = await response.text();
  const body = text ? JSON.parse(text) : null;
  if (!response.ok) {
    const detail =
      body && typeof body.detail === "string"
        ? body.detail
        : `request failed (${response.status})`;
    throw new Error(detail);
  }
  return body as T;
}

function post<T>(path: string, body?: unknown): Promise<T> {
  return call<T>(path, {
    method: "POST",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export const api = {
  claims: () =>
    call<{ claims: Claim[] }>(`/api/products/${PRODUCT_ID}/claims`),
  assessments: () =>
    call<{ reconciliation_assessments: ReconciliationAssessment[] }>(
      `/api/reconciliation-assessments?product_id=${PRODUCT_ID}`,
    ),
  calculations: () =>
    call<{ calculations: Calculation[] }>(
      `/api/calculations?product_id=${PRODUCT_ID}`,
    ),
  recalculate: () =>
    post<{ calculations: Calculation[] }>(
      `/api/products/${PRODUCT_ID}/recalculate`,
    ),
  claimAction: (claimId: number, action: string, body: unknown) =>
    post<Claim>(`/api/claims/${claimId}/${action}`, body),
  approveCalculation: (calculationId: number) =>
    post<Calculation>(`/api/calculations/${calculationId}/approve`, {
      actor: "operator",
      human_name: "operator",
    }),
};
