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

export type EvidencePreview = {
  evidence_id: number;
  snippet: string;
  host: string | null;
  url: string | null;
  doc_type: string | null;
  external_research: boolean;
};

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
  evidence_previews?: EvidencePreview[];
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

export type ResearchEvidenceUnit = {
  id: number;
  chunk: number | null;
  snippet: string;
  char_start: number | null;
  char_end: number | null;
};

export type PublishGateBlock = {
  verified: number;
  external_only: number;
  internal: number;
  uncited: number;
  passes: boolean;
  reason: string | null;
};

export type PublishGate = {
  ready: boolean;
  blocks: Record<string, PublishGateBlock>;
  blocking_blocks: string[];
};

export type ProductSummary = {
  id: number;
  part_number: string;
  customer_part_number: string | null;
  name: string;
  public_id: string | null;
  blocks: Record<string, { verified: number; total: number }>;
  completeness_pct: number;
  verified_fields: number;
  total_fields: number;
  open_conflicts: number;
  gaps: string[];
  publish_gate: PublishGate;
};

export type ResearchSource = {
  url: string;
  title: string;
  host: string;
  provider: string;
  published_date: string | null;
  content_format: string;
  content_source: "extract" | "search";
  sha256: string;
  document_id: number;
  version_id: number;
  evidence_ids: number[];
  evidence_units: ResearchEvidenceUnit[];
  unit_count: number;
  retrieved_at: string;
  reused: boolean;
};

export type ResearchFailure = {
  url: string | null;
  error: string;
  kind: string | null;
};

export type ResearchResult = {
  result: "ok" | "no_results" | "provider_off" | "provider_error";
  research_run_id: number;
  query: string;
  topic: string;
  profile: string;
  provider: string;
  requested_provider: string | null;
  retrieved_at: string;
  sources: ResearchSource[];
  failures?: ResearchFailure[];
  skipped?: { url: string; reason: string }[];
  created_documents?: number;
  reused_documents?: number;
  error?: string | null;
};

export type ResearchRunRecord = {
  id: number;
  product_id: number | null;
  query: string;
  topic: string | null;
  profile: string | null;
  provider: string | null;
  requested_provider: string | null;
  status: string | null;
  result_count: number | null;
  created_documents: number | null;
  document_version_ids: number[];
  error: string | null;
  created_at: string | null;
};

export type ResearchListing = {
  runs: ResearchRunRecord[];
  topics: string[];
  profile: string;
  provider: string;
  backends: string[];
  fields: string[];
  scopes: string[];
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
  product: () => call<ProductSummary>(`/api/products/${PRODUCT_ID}`),
  claimAction: (claimId: number, action: string, body: unknown) =>
    post<Claim>(`/api/claims/${claimId}/${action}`, body),
  approveCalculation: (calculationId: number) =>
    post<Calculation>(`/api/calculations/${calculationId}/approve`, {
      actor: "operator",
      human_name: "operator",
    }),
  research: () => call<ResearchListing>("/api/research"),
  runResearch: (body: {
    query: string;
    product_id?: number;
    topic?: string;
    max_results?: number;
    provider?: string;
  }) => post<ResearchResult>("/api/research", body),
  createResearchClaim: (
    evidenceId: number,
    body: {
      field_key: string;
      value: unknown;
      unit?: string;
      evidence_scope?: string;
      product_id?: number;
      actor?: string;
    },
  ) => post<Claim>(`/api/research/sources/${evidenceId}/claims`, body),
};
