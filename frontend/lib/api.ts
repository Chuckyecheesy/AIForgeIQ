/**
 * Thin client for the FastAPI operator surface (``specs/api-specification.md``).
 *
 * The V0 dashboard is single-operator: there is no auth layer, so the product
 * id and API base come from public env vars with demo defaults.
 */

import { activeProductId } from "./product";

const API_BASE = (
  process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000"
).replace(/\/$/, "");

/**
 * The session's access token. `lib/session.tsx` sets it on sign-in and clears it
 * on sign-out, and every request below carries it — so a new surface cannot
 * forget the bearer header. The tenant and role still come from the server's
 * resolution of that token, never from anything here (D-072/D-077).
 */
let authToken: string | null = null;

export function setAuthToken(token: string | null): void {
  authToken = token;
}

function authorization(): Record<string, string> {
  return authToken ? { authorization: `Bearer ${authToken}` } : {};
}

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
  /** The change event that last moved this claim, when that move was a flip (D-045). */
  flagged_by_change_event?: {
    change_event_id: number;
    from_status: string;
    to_status: string;
    at: string | null;
  } | null;
  /** Override is offered only for a real document conflict (D-053). */
  override_allowed?: boolean;
  edited_by_operator: boolean;
  extraction_meta: Record<string, unknown>;
  source_document_version_id: number | null;
  evidence_ids: number[];
  evidence_previews?: EvidencePreview[];
  created_at: string | null;
  updated_at: string | null;
};

/** One cited evidence unit for a claim (`GET /api/claims/{id}/evidence`). */
export type ClaimEvidenceUnit = {
  evidence_id: number;
  locator_type: string | null;
  locator: Record<string, unknown>;
  char_start: number | null;
  char_end: number | null;
  verbatim_text: string;
  text_en: string | null;
  unit_hash: string | null;
  document_id: number | null;
  document_version_id: number | null;
  version_no: number | null;
  document_title: string | null;
  doc_type: string | null;
  assessment: string | null;
  assessed_by: string | null;
  assessment_meta: Record<string, unknown>;
};

export type ClaimEvidenceResponse = {
  claim_id: number;
  field_key: string;
  value: unknown;
  unit: string | null;
  status: string;
  evidence: ClaimEvidenceUnit[];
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
  /** The DPP field set the review surface accepts (manual entry validates against it). */
  fields: string[];
  /** Which passport block each field feeds; internal calculation keys are absent. */
  field_blocks: Record<string, string>;
  /** The applicability tags (`evidence_scope`) a claim may carry. */
  scopes: string[];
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

/** One ranked evidence unit as ``POST /api/ask`` returns it (search shape). */
export type AskEvidence = {
  evidence_id: number;
  locator: Record<string, unknown>;
  preview: string;
  document_id: number;
  version_no: number;
  locator_type?: string | null;
  text?: string;
  score?: number | null;
};

export type AskResponse = {
  answer: string | null;
  result: "ok" | "provider_off" | "no_results";
  evidence: AskEvidence[];
  citations: number[];
  stripped_citations: number[];
  provider: string;
  provider_status: { llm: string; judge: string };
};

export type DocumentVersionRow = {
  id: number;
  version_no: number;
  sha256: string;
  storage_key: string;
  mime_type: string | null;
  page_count: number | null;
  uploaded_at: string | null;
  ingest_status: string;
  ingest_error: string | null;
};

export type DocumentRow = {
  id: number;
  product_id: number | null;
  title: string;
  doc_type: string | null;
  counterparty: string | null;
  relevance: string | null;
  parked_reason: string | null;
  language: string | null;
  created_at: string | null;
  versions: DocumentVersionRow[];
};

export type UploadMatch = {
  document_id: number;
  title: string;
  doc_type: string | null;
  counterparty: string | null;
  product_id: number | null;
  versions: {
    version_id: number;
    version_no: number;
    uploaded_at: string | null;
  }[];
};

/**
 * The three answers ``POST /api/documents/upload`` can give. Only the third
 * stores bytes; the other two require a human decision (skip, or confirm the
 * version pairing).
 */
export type UploadResult =
  | { result: "already_ingested" }
  | { result: "needs_confirmation"; matched_documents: UploadMatch[] }
  | {
      document_id: number;
      version_id: number;
      version_no: number;
      change_event_id?: number;
    };

/**
 * A presigned direct-to-bucket upload (`POST /api/documents/presign`): the API
 * allocates the version and signs one PUT, so the bytes never traverse the API.
 */
export type PresignResult = {
  document_id: number;
  version_id: number;
  version_no: number;
  change_event_id?: number;
  storage_key: string;
  sha256: string;
  upload: {
    method: "PUT";
    url: string;
    headers: Record<string, string>;
    expires_in: number;
  };
};

/** One evidence unit a manual claim may cite (`GET /api/evidence`). */
export type EvidenceOption = {
  evidence_id: number;
  document_id: number;
  document_title: string | null;
  doc_type: string | null;
  version_id: number;
  version_no: number;
  locator_type: string | null;
  locator: Record<string, unknown>;
  snippet: string;
  external_research: boolean;
};

/** One open conflict group (`GET /api/claim-conflicts`). */
export type ClaimConflictRow = {
  id: number;
  product_id: number | null;
  field_key: string | null;
  claim_ids: number[];
  detected_at: string | null;
};

export type ChangeEventIteration = {
  iteration: number | null;
  tool: string | null;
  output: unknown;
};

export type ImpactReport = {
  change_event_id: number;
  kind?: "revision" | "cross_document";
  source_pair?: {
    newer: number | null;
    older: number | null;
    recency_basis: string;
  } | null;
  changed_values: {
    field_key: string;
    old: unknown;
    new: unknown;
    evidence_ids: number[];
  }[];
  affected_claims: {
    claim_id: number;
    field_key: string | null;
    severity: string;
    reason: string;
    evidence_ids: number[];
  }[];
  applicability_findings: {
    question: string;
    status: string;
    evidence_ids: number[];
  }[];
  uncertainties: string[];
  recommended_actions: {
    action: string;
    targets: number[];
    evidence_ids: number[];
  }[];
  unresolved_questions: string[];
  iterations_used: number;
  outcome: string;
};

export type ChangeEvent = {
  id: number;
  kind: "revision" | "cross_document";
  recency: {
    basis: string;
    newer_version_id: number | null;
    older_version_id: number | null;
  } | null;
  resolution: {
    outcome?: string;
    basis?: string;
    reason?: string;
    actor?: string;
  } | null;
  document_id: number;
  document_title: string | null;
  product_id: number | null;
  source_documents: {
    document_id: number;
    version_id: number;
    version_no: number | null;
    title: string | null;
  }[];
  old_version_id: number | null;
  new_version_id: number | null;
  old_version_no: number | null;
  new_version_no: number | null;
  detected_at: string | null;
  status: string;
  resolved_at: string | null;
  affected_claim_ids: number[];
  impact_report: ImpactReport | null;
  agent_run: {
    id: number;
    iterations_used: number | null;
    outcome: string | null;
    llm_profile: string | null;
    finished_at: string | null;
    error: string | null;
    iterations: ChangeEventIteration[];
  } | null;
};

/** One human-triggered investigation (D-044): the agent's run, not its decision. */
export type ChangeEventInvestigation = {
  change_event_id: number;
  status: string;
  agent_run: {
    id: number;
    iterations_used: number | null;
    outcome: string | null;
    llm_profile: string | null;
  };
};

/** The deterministic apply: which verified claims the report moved to needs_review. */
export type ChangeEventApply = {
  change_event_id: number;
  status: string;
  flipped_claim_ids: number[];
  affected_claim_ids: number[];
};

/** The provider profiles that are actually answering (not merely requested). */
export type ProviderStatus = {
  llm: string;
  judge: string;
  warnings?: string[];
};

export type ProcessingActivity = {
  documents: number;
  versions: number;
  pending_versions: number;
  by_status: Record<string, number>;
};

export type DashboardSummary = {
  products: ProductSummary[];
  processing: ProcessingActivity;
  open_conflicts: number;
  unpublishable_blocks: string[];
  provider_status: ProviderStatus;
};

/** One public source summary: document name, type and locator refs — no text. */
export type PassportSource = {
  title: string;
  doc_type: string | null;
  refs: string[];
  host?: string;
};

/** One published field in the allow-listed public projection. */
export type PassportField = {
  value: unknown;
  unit: string | null;
  evidence_scope: string | null;
  calculated?: boolean;
};

export type PublicPassport = {
  public_id: string;
  version: number;
  published_at: string | null;
  qr_target?: string;
  manufacturer: { name: string; legal_address: string | null } | null;
  product: {
    part_number: string;
    customer_part_number: string | null;
    name: string;
  };
  blocks: Record<
    string,
    {
      fields: Record<string, PassportField>;
      verified: number;
      total: number;
      /** Fields the corpus knows but this snapshot does not publish, by block. */
      under_review?: string[];
    }
  >;
  completeness_pct: number;
  status_disclosures: string[];
  disclosure_classes: Record<string, string>;
  gap_disclosures: string[];
  /** Source & Gap X-Ray: per-field document names/types/refs (never passages). */
  sources?: Record<string, PassportSource[]>;
};

/**
 * QR PNG for the stable public passport id (`GET /api/passport/{public_id}/qr.png`).
 *
 * The image is a pure function of the stable id, so a printed code keeps
 * resolving after a re-publish. Public endpoint — no auth.
 */
export function passportQrUrl(publicId: string): string {
  return `${API_BASE}/api/passport/${encodeURIComponent(publicId)}/qr.png`;
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      "content-type": "application/json",
      ...authorization(),
      ...(init?.headers ?? {}),
    },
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

/** Multipart POST: the browser sets the boundary, so no content-type header. */
async function callMultipart<T>(path: string, body: FormData): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    method: "POST",
    body,
    headers: authorization(),
    cache: "no-store",
  });
  const text = await response.text();
  const parsed = text ? JSON.parse(text) : null;
  if (!response.ok) {
    const detail =
      parsed && typeof parsed.detail === "string"
        ? parsed.detail
        : `request failed (${response.status})`;
    throw new Error(detail);
  }
  return parsed as T;
}

/** SHA-256 of the file, hex — the digest the API records and ingest recomputes. */
async function sha256Hex(file: File): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  return Array.from(new Uint8Array(digest))
    .map((byte) => byte.toString(16).padStart(2, "0"))
    .join("");
}

/**
 * Ask for a presigned PUT. `null` means the API has no bucket configured (503),
 * which is the documented local-development answer rather than a failure.
 */
async function presignUpload(
  body: Record<string, unknown>,
): Promise<PresignResult | UploadResult | null> {
  const response = await fetch(`${API_BASE}/api/documents/presign`, {
    method: "POST",
    headers: { "content-type": "application/json", ...authorization() },
    body: JSON.stringify(body),
    cache: "no-store",
  });
  if (response.status === 503) return null;
  const text = await response.text();
  const parsed = text ? JSON.parse(text) : null;
  if (!response.ok) {
    const detail =
      parsed && typeof parsed.detail === "string"
        ? parsed.detail
        : `request failed (${response.status})`;
    throw new Error(detail);
  }
  return parsed as PresignResult | UploadResult;
}

/** A published immutable snapshot: the same public_id, a new version_no (D-046). */
export type PublishResult = {
  version_no: number;
  public_id: string;
  published_at: string | null;
  published_by: string | null;
  payload?: Record<string, unknown>;
};

export const api = {
  claims: () =>
    call<{ claims: Claim[] }>(`/api/products/${activeProductId()}/claims`),
  claimEvidence: (claimId: number) =>
    call<ClaimEvidenceResponse>(`/api/claims/${claimId}/evidence`),
  assessments: () =>
    call<{ reconciliation_assessments: ReconciliationAssessment[] }>(
      `/api/reconciliation-assessments?product_id=${activeProductId()}`,
    ),
  calculations: () =>
    call<{ calculations: Calculation[] }>(
      `/api/calculations?product_id=${activeProductId()}`,
    ),
  recalculate: () =>
    post<{ calculations: Calculation[] }>(
      `/api/products/${activeProductId()}/recalculate`,
    ),
  product: () => call<ProductSummary>(`/api/products/${activeProductId()}`),
  publishPassport: () =>
    post<PublishResult>(`/api/products/${activeProductId()}/passport/publish`, {
      actor: "operator",
      human_name: "operator",
    }),
  dashboard: () => call<DashboardSummary>("/api/dashboard"),
  documents: () => call<{ documents: DocumentRow[] }>("/api/documents"),
  /**
   * Upload a document. With object storage configured the API allocates the
   * version and signs a PUT, so the bytes go browser → bucket; without it (local
   * development, the suite) the 503 falls back to the multipart route.
   */
  uploadDocument: async (
    file: File,
    options?: {
      productId?: number;
      sameLogicalDocumentId?: number;
      confirmAsNewVersion?: boolean;
    },
  ): Promise<UploadResult> => {
    const presigned = await presignUpload({
      filename: file.name,
      size_bytes: file.size,
      sha256: await sha256Hex(file),
      mime_type: file.type || null,
      product_id: options?.productId ?? null,
      same_logical_document_id: options?.sameLogicalDocumentId ?? null,
      confirm_as_new_version: Boolean(options?.confirmAsNewVersion),
    });
    if (presigned !== null) {
      if ("result" in presigned) return presigned;
      if (!("upload" in presigned)) {
        throw new Error("the upload was accepted but no PUT URL came back");
      }
      const put = await fetch(presigned.upload.url, {
        method: presigned.upload.method,
        body: file,
        headers: presigned.upload.headers,
      });
      if (!put.ok) throw new Error(`the upload to storage failed (${put.status})`);
      return {
        document_id: presigned.document_id,
        version_id: presigned.version_id,
        version_no: presigned.version_no,
        change_event_id: presigned.change_event_id,
      };
    }

    const body = new FormData();
    body.append("file", file);
    if (options?.productId !== undefined) body.append("product_id", String(options.productId));
    if (options?.sameLogicalDocumentId !== undefined) {
      body.append("same_logical_document_id", String(options.sameLogicalDocumentId));
    }
    if (options?.confirmAsNewVersion) body.append("confirm_as_new_version", "true");
    return callMultipart<UploadResult>("/api/documents/upload", body);
  },
  evidence: (params?: { q?: string; productId?: number; limit?: number }) => {
    const search = new URLSearchParams();
    if (params?.q) search.set("q", params.q);
    search.set("product_id", String(params?.productId ?? activeProductId()));
    search.set("limit", String(params?.limit ?? 20));
    return call<{ evidence_units: EvidenceOption[] }>(`/api/evidence?${search.toString()}`);
  },
  createClaim: (body: {
    product_id: number;
    field_key: string;
    value: unknown;
    evidence_scope?: string;
    evidence_id?: number;
    actor?: string;
  }) => post<Claim>("/api/claims", body),
  conflicts: () =>
    call<{ claim_conflicts: ClaimConflictRow[] }>(
      `/api/claim-conflicts?product_id=${activeProductId()}`,
    ),
  resolveConflict: (
    conflictId: number,
    body: {
      approved_claim_id: number;
      rejected_claim_ids: number[];
      operator_reason: string;
      actor?: string;
    },
  ) =>
    post<{
      id: number;
      field_key: string | null;
      claim_ids: number[];
      resolved_at: string | null;
      resolution: Record<string, unknown> | null;
    }>(`/api/claim-conflicts/${conflictId}/resolve`, body),
  ask: (question: string, docType?: string | null) =>
    post<AskResponse>("/api/ask", {
      product_id: activeProductId(),
      question,
      doc_type: docType ?? null,
      top_k: 20,
    }),
  changeEvents: () =>
    call<{ change_events: ChangeEvent[] }>(
      `/api/change-events?product_id=${activeProductId()}`,
    ),
  investigateChangeEvent: (changeEventId: number) =>
    post<ChangeEventInvestigation>(
      `/api/change-events/${changeEventId}/investigate`,
      {},
    ),
  applyChangeEvent: (changeEventId: number) =>
    post<ChangeEventApply>(`/api/change-events/${changeEventId}/apply`, {}),
  resolveChangeEvent: (changeEventId: number, reason: string) =>
    post<ChangeEvent>(`/api/change-events/${changeEventId}/resolve`, {
      reason,
      actor: "operator",
    }),
  claimAction: (claimId: number, action: string, body: unknown) =>
    post<Claim>(`/api/claims/${claimId}/${action}`, body),
  assessEvidence: (
    claimId: number,
    evidenceId: number,
    body: { assessment: string; reason?: string; actor?: string },
  ) =>
    post<{
      claim_id: number;
      evidence_id: number;
      assessment: string;
      assessed_by: string | null;
      claim_status: string;
    }>(`/api/claims/${claimId}/evidence/${evidenceId}/assessment`, body),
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
