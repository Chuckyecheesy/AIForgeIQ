"use client";

import Link from "next/link";
import { type FormEvent, useCallback, useEffect, useMemo, useState } from "react";

import {
  api,
  type Calculation,
  type Claim,
  type ClaimConflictRow,
  type ClaimEvidenceUnit,
  type EvidenceOption,
  type ProductSummary,
  type PublishResult,
  type ReconciliationAssessment,
} from "@/lib/api";
import { Navigation } from "@/components/Navigation";
import { RequireSession } from "@/components/RequireSession";
import { useActiveProductId } from "@/lib/use-product";

const CLASSIFICATION_STYLES: Record<string, string> = {
  new: "border-slate-600 text-slate-300",
  duplicate: "border-slate-600 text-slate-300",
  insufficient: "border-amber-500/60 text-amber-300",
  correction: "border-sky-500/60 text-sky-300",
  superseding: "border-sky-500/60 text-sky-300",
  typo: "border-violet-500/60 text-violet-300",
  contradiction: "border-rose-500/60 text-rose-300",
};

const CALC_STATUS_STYLES: Record<string, string> = {
  approved: "border-emerald-500/60 text-emerald-300",
  provisional: "border-amber-500/60 text-amber-300",
  conflict: "border-rose-500/60 text-rose-300",
  superseded: "border-slate-600 text-slate-500",
};

const INTERNAL_ONLY = new Set([
  "material_purchase_cost",
  "sourcing_by_country_pct",
]);

const FORMULA_LABELS: Record<string, string> = {
  carbon_footprint_per_part: "Carbon footprint per part",
  material_purchase_cost: "Material purchase cost",
  sourcing_by_country_pct: "Sourcing by country",
  composition: "Material composition",
};

function formatValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "number") return String(value);
  if (typeof value === "string") return value;
  if (Array.isArray(value)) return value.map(formatValue).join(", ");
  if (typeof value === "object") {
    return Object.entries(value as Record<string, unknown>)
      .map(([key, entry]) => `${key}: ${formatValue(entry)}`)
      .join(" · ");
  }
  return String(value);
}

/**
 * Display-only guard. A few sources come back from the provider as undecoded
 * file bytes (observed: a PDF whose extract was raw `%PDF-1.6 …` streams), so a
 * verbatim snippet can be unreadable. The citation is still shown as stored —
 * provenance is never rewritten — but it is labelled instead of passed off as
 * text.
 */
function looksLikeBinary(snippet: string): boolean {
  if (!snippet) return false;
  const unreadable =
    snippet.match(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\uFFFD]/g)?.length ?? 0;
  return unreadable / snippet.length >= 0.02;
}

function ErrorBanner({ message }: { message: string }) {
  return (
    <p className="rounded-md border border-rose-500/50 bg-rose-500/10 px-3 py-2 text-sm text-rose-200">
      {message}
    </p>
  );
}

function AssessmentCard({
  assessment,
  claims,
  onChanged,
}: {
  assessment: ReconciliationAssessment;
  claims: Map<number, Claim>;
  onChanged: () => Promise<void>;
}) {
  const [reason, setReason] = useState("");
  const [overrideValue, setOverrideValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const proposed = claims.get(assessment.new_claim_id);
  const existing = assessment.existing_claim_ids
    .map((id) => claims.get(id))
    .filter((claim): claim is Claim => Boolean(claim));

  const act = async (action: string, body: Record<string, unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await api.claimAction(assessment.new_claim_id, action, {
        actor: "operator",
        human_name: "operator",
        reason: reason || undefined,
        ...body,
      });
      setReason("");
      setOverrideValue("");
      await onChanged();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "action failed");
    } finally {
      setBusy(false);
    }
  };

  const style =
    CLASSIFICATION_STYLES[assessment.classification] ?? "border-slate-600 text-slate-300";
  // Override verifies in one act, so it is offered only for a real conflict
  // between documents. Any other correction goes through Edit on the claim.
  const overrideAllowed = proposed?.override_allowed === true;

  return (
    <article className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
      <header className="flex flex-wrap items-center gap-2">
        <span
          className={`rounded-full border px-2 py-0.5 text-xs uppercase tracking-wide ${style}`}
        >
          {assessment.classification}
        </span>
        <span className="font-medium">{assessment.field_key}</span>
        <span className="text-xs text-slate-500">
          claim #{assessment.new_claim_id} vs{" "}
          {assessment.existing_claim_ids.length
            ? assessment.existing_claim_ids.map((id) => `#${id}`).join(", ")
            : "no active claim"}
        </span>
      </header>

      <dl className="mt-3 grid grid-cols-1 gap-2 text-sm sm:grid-cols-2">
        <div>
          <dt className="text-xs uppercase tracking-wide text-slate-500">Proposed</dt>
          <dd className="text-slate-100">
            {formatValue(proposed?.value)}
            {proposed?.unit ? ` ${proposed.unit}` : ""}
            <span className="ml-2 text-xs text-slate-500">
              {proposed?.status} · {proposed?.evidence_scope}
            </span>
          </dd>
        </div>
        <div>
          <dt className="text-xs uppercase tracking-wide text-slate-500">Existing</dt>
          <dd className="text-slate-300">
            {existing.length
              ? existing
                  .map(
                    (claim) =>
                      `${formatValue(claim.value)}${claim.unit ? ` ${claim.unit}` : ""} (#${claim.id}, ${claim.status})`,
                  )
                  .join(" / ")
              : "—"}
          </dd>
        </div>
      </dl>

      <p className="mt-3 text-sm text-slate-400">{assessment.ai_explanation}</p>
      <p className="mt-1 text-xs text-slate-500">
        Evidence units: {assessment.evidence_ids.join(", ") || "none"}
      </p>

      {error ? (
        <div className="mt-3">
          <ErrorBanner message={error} />
        </div>
      ) : null}

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <input
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          placeholder="Operator reason"
          className="min-w-[10rem] flex-1 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-sm text-slate-100 placeholder:text-slate-600"
        />
        <input
          value={overrideValue}
          onChange={(event) => setOverrideValue(event.target.value)}
          placeholder="Override value"
          className="w-32 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-sm text-slate-100 placeholder:text-slate-600"
        />
      </div>

      <div className="mt-2 flex flex-wrap gap-2 text-sm">
        <button
          type="button"
          disabled={busy}
          onClick={() => act("approve", {})}
          className="rounded border border-emerald-600/60 px-2 py-1 text-emerald-300 disabled:opacity-40"
        >
          Accept
        </button>
        <button
          type="button"
          disabled={busy || !overrideValue || !overrideAllowed}
          onClick={() => act("override", { value: overrideValue })}
          className="rounded border border-sky-600/60 px-2 py-1 text-sky-300 disabled:opacity-40"
          title={
            overrideAllowed
              ? "Replace the value and verify it in one act — only for a conflict between documents"
              : "Only available when documents conflict about this field; edit the claim instead"
          }
        >
          Override
        </button>
        <button
          type="button"
          disabled={busy || !reason}
          onClick={() => act("reject", {})}
          className="rounded border border-rose-600/60 px-2 py-1 text-rose-300 disabled:opacity-40"
        >
          Reject
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => act("request-evidence", {})}
          className="rounded border border-amber-600/60 px-2 py-1 text-amber-300 disabled:opacity-40"
        >
          Request evidence
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => act("defer", {})}
          className="rounded border border-slate-600 px-2 py-1 text-slate-300 disabled:opacity-40"
        >
          Defer
        </button>
      </div>
    </article>
  );
}

/**
 * Claim status in plain words.
 *
 * "verified" is a claim status (a person approved it) and "Verified" is a
 * passport label (a product-level value); showing the status as "Verified"
 * next to "Extracted" made the two axes look like a ranking
 * (``docs/decisions-log.md`` D-039). The status is named after what happened
 * to the claim, the passport label after what the buyer is being told.
 */
const CLAIM_STATUS_LABELS: Record<string, string> = {
  extracted: "Machine-extracted",
  needs_review: "Needs review",
  verified: "Human-approved",
  rejected: "Rejected",
};

const EVIDENCE_STATUS_STYLES: Record<string, string> = {
  verified: "border-emerald-500/60 text-emerald-300",
  needs_review: "border-amber-500/60 text-amber-300",
  extracted: "border-sky-500/60 text-sky-300",
  rejected: "border-rose-500/60 text-rose-200",
};

const SCOPE_LABELS: Record<string, string> = {
  product_level: "product level",
  supplier_lot: "supplier lot",
  supplier_typical: "supplier typical",
  unknown: "scope unknown",
};

const CLAIM_STATUS_MEANINGS: Record<string, string> = {
  extracted:
    "Machine-extracted — the pipeline read this value out of a passage. It is a candidate, not a fact: nothing is approved, nothing is published, and a candidate can be wrong (a truncated sentence, a misread row).",
  needs_review:
    "Needs review — flagged and waiting for a person: a competing value, weak evidence, a scope mismatch, an operator edit, or a change-impact flip.",
  verified:
    "Human-approved — an operator approved this value against its cited passage. Only approved claims can be published.",
  rejected:
    "Rejected — an operator refused this value with a reason. The claim leaves the working set, can never be approved and is never published; the decision stays in the audit history.",
};

function claimStatusLabel(status: string): string {
  return CLAIM_STATUS_LABELS[status] ?? status;
}

function claimStatusMeaning(status: string): string {
  return CLAIM_STATUS_MEANINGS[status] ?? status;
}

function scopeLabel(scope: string | null | undefined): string {
  if (!scope) return "scope unknown";
  return SCOPE_LABELS[scope] ?? scope;
}

/** The four passport blocks, in the order the passport prints them. */
const BLOCK_ORDER = ["identity", "materials", "origin", "sustainability"];

/** Internal calculation inputs: never public, never in the field set. */
const INTERNAL_BLOCK = "internal";

const BLOCK_LABELS: Record<string, string> = {
  identity: "Identity",
  materials: "Materials",
  origin: "Origin & manufacturing",
  sustainability: "Sustainability",
  [INTERNAL_BLOCK]: "Internal — never public",
};

/** Which passport block a field feeds; an unmapped key is an internal input. */
function blockOf(field: string, fieldBlocks: Record<string, string>): string {
  return fieldBlocks[field] ?? INTERNAL_BLOCK;
}

function blockLabel(block: string): string {
  return BLOCK_LABELS[block] ?? block;
}

/** Known blocks in passport order, then anything unexpected, internal last. */
function orderedBlocks(present: Iterable<string>): string[] {
  const keys = new Set(present);
  return [
    ...BLOCK_ORDER.filter((block) => keys.has(block)),
    ...[...keys]
      .filter((block) => !BLOCK_ORDER.includes(block) && block !== INTERNAL_BLOCK)
      .sort(),
    ...(keys.has(INTERNAL_BLOCK) ? [INTERNAL_BLOCK] : []),
  ];
}

const ASSESSMENT_STYLES: Record<string, string> = {
  supports: "border-emerald-500/60 text-emerald-300",
  contradicts: "border-rose-500/60 text-rose-200",
  insufficient: "border-amber-500/60 text-amber-300",
};

/**
 * The verdict in words, and always about the claim.
 *
 * A passage is not judged on whether the value is true in the abstract: it is
 * judged as the evidence cited for this claim, so the badge names that relation
 * rather than printing the raw `supports|contradicts|insufficient` enum.
 */
const ASSESSMENT_LABELS: Record<string, string> = {
  supports: "supports claim",
  contradicts: "contradicts claim",
  insufficient: "doesn't support claim",
};

function collapse(text: string): string {
  return text.replace(/\s+/g, " ").trim();
}

/** The claim's value as text; strings that arrived JSON-quoted are unwrapped. */
function claimText(value: unknown): string {
  if (typeof value === "string") {
    let text = value.trim();
    if (text.length > 1 && text.startsWith('"') && text.endsWith('"')) {
      text = text
        .slice(1, -1)
        .replace(/\\"/g, '"')
        .replace(/\\u([0-9a-fA-F]{4})/g, (_match, hex: string) =>
          String.fromCharCode(parseInt(hex, 16)),
        );
    }
    return collapse(text);
  }
  if (value === null || value === undefined) return "";
  return collapse(formatValue(value));
}

/** Where the claim's value sits inside the cited passage, if it does. */
function matchSpan(
  passage: string,
  value: string,
): { start: number; end: number; exact: boolean } | null {
  if (!passage || !value) return null;
  const haystack = passage.toLowerCase();
  const needle = value.toLowerCase();
  const exact = haystack.indexOf(needle);
  if (exact >= 0) return { start: exact, end: exact + needle.length, exact: true };
  // A value captured from a wrapped line often stops mid-sentence. Mark the part
  // the passage really contains instead of marking nothing at all.
  const trimmed = needle.replace(/[\s.,;:)\]]+$/, "");
  if (trimmed.length >= 8) {
    const hit = haystack.indexOf(trimmed);
    if (hit >= 0) return { start: hit, end: hit + trimmed.length, exact: false };
  }
  for (const token of needle.match(/\d+(?:[.,]\d+)?/g) ?? []) {
    const hit = haystack.indexOf(token);
    if (hit >= 0) return { start: hit, end: hit + token.length, exact: false };
  }
  return null;
}

/** Characters of a long evidence unit kept on each side of the match. */
const EXCERPT_CONTEXT = 520;

/**
 * The cited passage, verbatim, with the matched part marked.
 *
 * A PDF page is one evidence unit, so a unit can be a whole page of text with
 * the sentence that matters buried at the end. A long unit is shown as a
 * contiguous excerpt around the match (marked with ellipses, never reworded)
 * and can be opened in full.
 */
function Passage({ text, value }: { text: string; value: string }) {
  const [full, setFull] = useState(false);
  const flat = collapse(text);
  const span = matchSpan(flat, value);
  const long = flat.length > EXCERPT_CONTEXT * 2;
  const excerpt = long && !full;

  let start = 0;
  let end = flat.length;
  if (excerpt) {
    if (span) {
      start = Math.max(0, span.start - Math.round(EXCERPT_CONTEXT / 2));
      end = Math.min(
        flat.length,
        Math.max(span.end + EXCERPT_CONTEXT, start + EXCERPT_CONTEXT * 2),
      );
    } else {
      end = Math.min(flat.length, EXCERPT_CONTEXT * 2);
    }
  }

  const shown = flat.slice(start, end);
  const localStart = span ? span.start - start : 0;
  const localEnd = span ? span.end - start : 0;
  const marked = Boolean(span) && localStart >= 0 && localEnd <= shown.length;

  return (
    <>
      <p className="mt-2 text-sm text-slate-300">
        {start > 0 ? "… " : ""}
        {marked ? (
          <>
            {shown.slice(0, localStart)}
            <mark className="rounded bg-emerald-500/25 px-0.5 text-emerald-100 ring-1 ring-emerald-500/40">
              {shown.slice(localStart, localEnd)}
            </mark>
            {shown.slice(localEnd)}
          </>
        ) : (
          shown
        )}
        {end < flat.length ? " …" : ""}
      </p>
      {span ? null : (
        <p className="mt-1 text-xs text-amber-300/80">
          The claim value does not appear verbatim in this passage — read it and judge the claim
          against it; nothing here is paraphrased.
        </p>
      )}
      {span && !span.exact ? (
        <p className="mt-1 text-xs text-slate-500">
          Marked: the part of the claim value this passage actually contains — the value itself
          stops earlier.
        </p>
      ) : null}
      {long ? (
        <button
          type="button"
          onClick={() => setFull((value) => !value)}
          className="mt-1 text-xs text-sky-300 underline decoration-sky-800"
        >
          {full
            ? "Show only the cited part"
            : `Show the whole unit (${flat.length.toLocaleString()} characters)`}
        </button>
      ) : null}
    </>
  );
}

/** Locator as visible chips: p.1 · sheet … · row … · col …, plus host or url. */
function locatorChips(locator: Record<string, unknown>, type: string | null): string[] {
  const chips: string[] = [];
  if (locator.page !== undefined && locator.page !== null) chips.push(`p.${String(locator.page)}`);
  if (locator.sheet) chips.push(`sheet ${String(locator.sheet)}`);
  if (locator.row !== undefined && locator.row !== null) chips.push(`row ${String(locator.row)}`);
  if (locator.col) chips.push(`col ${String(locator.col)}`);
  if (locator.chunk !== undefined && locator.chunk !== null) {
    chips.push(`chunk ${String(locator.chunk)}`);
  }
  if (locator.host) chips.push(`host ${String(locator.host)}`);
  if (locator.url) chips.push(String(locator.url));
  if (chips.length === 0 && type) chips.push(type);
  return chips;
}

function EvidenceUnitCard({ unit, value }: { unit: ClaimEvidenceUnit; value: string }) {
  const chips = locatorChips(unit.locator ?? {}, unit.locator_type);
  const assessmentStyle =
    ASSESSMENT_STYLES[unit.assessment ?? ""] ?? "border-slate-600 text-slate-300";
  return (
    <article className="mt-3 rounded border border-slate-800 bg-slate-950/60 p-3">
      <header className="flex flex-wrap items-center gap-2 text-xs">
        {chips.map((chip) => (
          <span key={chip} className="rounded border border-slate-700 px-2 py-0.5 text-slate-200">
            {chip}
          </span>
        ))}
        <span className="rounded border border-sky-700/60 px-2 py-0.5 font-mono text-sky-300">
          evidence #{unit.evidence_id}
        </span>
        <span
          className="rounded border border-slate-700 px-2 py-0.5 font-mono text-slate-400"
          title={unit.unit_hash ?? "no hash recorded"}
        >
          hash {(unit.unit_hash ?? "").slice(0, 12)}
          {unit.unit_hash ? "…" : ""}
        </span>
        <span
          className={`rounded border px-2 py-0.5 uppercase tracking-wide ${assessmentStyle}`}
          title="The RuleGrader's verdict on this passage as evidence for this claim"
        >
          {ASSESSMENT_LABELS[unit.assessment ?? ""] ?? "unassessed"}
        </span>
        {unit.assessed_by ? <span className="text-slate-500">{unit.assessed_by}</span> : null}
      </header>
      <p className="mt-2 text-xs text-slate-500">
        {unit.document_title ?? "unknown document"}
        {unit.doc_type ? ` · ${unit.doc_type}` : ""}
        {unit.version_no ? ` · v${unit.version_no}` : ""}
      </p>
      <Passage text={unit.verbatim_text} value={value} />
      {unit.text_en ? (
        <p className="mt-2 border-l-2 border-slate-700 pl-3 text-sm italic text-slate-400">
          {collapse(unit.text_en)}
        </p>
      ) : null}
    </article>
  );
}

/** One claim and the passages it cites: the whole point of "verified". */
function ClaimDetail({
  claim,
  focusEvidenceId,
  scopes,
  fieldBlocks,
  onChanged,
}: {
  claim: Claim;
  focusEvidenceId?: number | null;
  scopes: string[];
  fieldBlocks: Record<string, string>;
  onChanged: () => Promise<void>;
}) {
  const [units, setUnits] = useState<ClaimEvidenceUnit[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [editValue, setEditValue] = useState("");
  const [editScope, setEditScope] = useState("unknown");
  const [pendingEvidence, setPendingEvidence] = useState<number[]>([]);
  const [evidenceQuery, setEvidenceQuery] = useState("");
  const [evidenceOptions, setEvidenceOptions] = useState<EvidenceOption[] | null>(null);
  const [editBusy, setEditBusy] = useState(false);
  const [editNote, setEditNote] = useState<string | null>(null);
  const [editError, setEditError] = useState<string | null>(null);

  const loadUnits = useCallback(async () => {
    setError(null);
    try {
      setUnits((await api.claimEvidence(claim.id)).evidence);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "the cited passage could not be loaded");
    }
  }, [claim.id]);

  useEffect(() => {
    setUnits(null);
    void loadUnits();
  }, [loadUnits]);

  // A deep-linked unit is marked and brought into view once its passage loads.
  useEffect(() => {
    if (focusEvidenceId === null || focusEvidenceId === undefined || units === null) return;
    document
      .getElementById(`evidence-${focusEvidenceId}`)
      ?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, [focusEvidenceId, units]);

  const value = claimText(claim.value);
  const statusStyle = EVIDENCE_STATUS_STYLES[claim.status] ?? "border-slate-600 text-slate-300";

  // A different claim selected: start the editor from that claim's own state.
  useEffect(() => {
    setEditValue(claimText(claim.value));
    setEditScope(claim.evidence_scope ?? "unknown");
    setPendingEvidence([]);
    setEvidenceOptions(null);
    setEvidenceQuery("");
    setEditNote(null);
    setEditError(null);
  }, [claim.id, claim.value, claim.evidence_scope]);

  const searchEvidence = async () => {
    setEditError(null);
    try {
      setEvidenceOptions(
        (await api.evidence({ q: evidenceQuery.trim(), productId: claim.product_id }))
          .evidence_units,
      );
    } catch (exc) {
      setEditError(exc instanceof Error ? exc.message : "evidence could not be loaded");
    }
  };

  // Edit is always available: fix the value or scope, or cite a passage found by
  // hand. It never verifies by itself.
  const saveEdit = async () => {
    setEditBusy(true);
    setEditError(null);
    setEditNote(null);
    try {
      const updated = await api.claimAction(claim.id, "edit", {
        actor: "operator",
        human_name: "operator",
        value: editValue.trim() ? editValue.trim() : null,
        evidence_scope: editScope,
        evidence_ids: pendingEvidence,
      });
      setEditNote(
        `Claim #${claim.id} saved as ${claimStatusLabel(updated.status)}${
          pendingEvidence.length
            ? ` with evidence ${pendingEvidence.map((id) => `#${id}`).join(", ")} linked`
            : ""
        }. Approve it again if it should publish.`,
      );
      setPendingEvidence([]);
      setEvidenceOptions(null);
      setEvidenceQuery("");
      await onChanged();
    } catch (exc) {
      setEditError(exc instanceof Error ? exc.message : "the edit failed");
    } finally {
      setEditBusy(false);
    }
  };

  const decide = async (action: "approve" | "reject") => {
    setBusy(action);
    setError(null);
    setNote(null);
    try {
      const updated = await api.claimAction(claim.id, action, {
        actor: "operator",
        human_name: "operator",
        reason: action === "reject" ? reason.trim() : undefined,
      });
      setNote(
        action === "approve"
          ? `Claim #${claim.id} is now ${claimStatusLabel(updated.status)}.`
          : `Claim #${claim.id} was rejected with your reason; it has left the working set and is never published. The decision stays in the audit history.`,
      );
      setReason("");
      await onChanged();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "the claim action failed");
    } finally {
      setBusy(null);
    }
  };

  const assess = async (
    evidenceId: number,
    assessment: "supports" | "contradicts" | "insufficient",
  ) => {
    setBusy(`evidence-${evidenceId}-${assessment}`);
    setError(null);
    setNote(null);
    try {
      const result = await api.assessEvidence(claim.id, evidenceId, {
        assessment,
        reason: reason.trim() || undefined,
        actor: "operator",
      });
      setNote(
        `Evidence #${evidenceId} marked ${assessment} — the claim is now ${claimStatusLabel(
          result.claim_status,
        )}.`,
      );
      setReason("");
      await Promise.all([loadUnits(), onChanged()]);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "the evidence assessment failed");
    } finally {
      setBusy(null);
    }
  };

  return (
    <div>
      <header className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{claim.field_key}</span>
        <span className="text-xs text-slate-500">#{claim.id}</span>
        <span
          className="rounded-full border border-slate-700 px-2 py-0.5 text-[11px] uppercase tracking-wide text-slate-300"
          title="The passport block this field feeds"
        >
          {blockLabel(blockOf(claim.field_key, fieldBlocks))}
        </span>
        <span
          className={`rounded-full border px-2 py-0.5 text-xs uppercase tracking-wide ${statusStyle}`}
          title={claimStatusMeaning(claim.status)}
        >
          {claimStatusLabel(claim.status)}
        </span>
        {claim.flagged_by_change_event ? (
          <Link
            className="rounded-full border border-violet-500/60 px-2 py-0.5 text-xs text-violet-200"
            href={`/change?event=${claim.flagged_by_change_event.change_event_id}`}
            title={`Moved from ${claim.flagged_by_change_event.from_status} to ${
              claim.flagged_by_change_event.to_status
            } by change event #${claim.flagged_by_change_event.change_event_id}`}
          >
            flagged by change event #{claim.flagged_by_change_event.change_event_id}
          </Link>
        ) : null}
        <span className="text-xs text-slate-500">{scopeLabel(claim.evidence_scope)}</span>
        <span className="text-xs text-slate-500">source: {claim.origin}</span>
      </header>
      <p className="mt-2 text-lg text-slate-100">
        {formatValue(claim.value)}
        {claim.unit ? ` ${claim.unit}` : ""}
      </p>

      <div className="mt-3 rounded border border-slate-800 bg-slate-950/60 p-3">
        <p className="text-xs text-slate-500">
          Human decision. Approving makes this claim verified; rejecting needs a reason and is final
          for this claim — it leaves the working set and cannot be edited or approved again, so a
          replacement must be entered as a new claim. The passages below are judged separately:
          refusing one returns a verified claim to review.
        </p>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <input
            className="min-w-[14rem] flex-1 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-sm text-slate-100 placeholder:text-slate-600"
            onChange={(event) => setReason(event.target.value)}
            placeholder="Reason (required to reject, or to refuse a passage)"
            value={reason}
          />
          <button
            className="rounded border border-emerald-600/60 px-3 py-1 text-sm text-emerald-300 disabled:opacity-40"
            disabled={busy !== null}
            onClick={() => void decide("approve")}
            type="button"
          >
            {busy === "approve" ? "Approving…" : "Approve claim"}
          </button>
          <button
            className="rounded border border-rose-600/60 px-3 py-1 text-sm text-rose-300 disabled:opacity-40"
            disabled={busy !== null || reason.trim().length === 0}
            onClick={() => void decide("reject")}
            type="button"
          >
            {busy === "reject" ? "Rejecting…" : "Reject claim"}
          </button>
        </div>
        {note ? <p className="mt-2 text-xs text-emerald-300">{note}</p> : null}
      </div>

      <div className="mt-3 rounded border border-slate-800 bg-slate-950/60 p-3">
        <p className="text-xs text-slate-500">
          Edit this claim — correct the value or its scope, and link the passage you read by hand
          when no unit was extracted for it. Editing records the previous value and returns the
          claim to review; it never verifies by itself, and citations are only ever added.
        </p>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <input
            className="min-w-[12rem] flex-1 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-sm text-slate-100 placeholder:text-slate-600"
            onChange={(event) => setEditValue(event.target.value)}
            placeholder="Corrected value (empty = gap)"
            value={editValue}
          />
          <select
            className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-sm text-slate-100"
            onChange={(event) => setEditScope(event.target.value)}
            value={editScope}
          >
            {(scopes.length ? scopes : [claim.evidence_scope ?? "unknown"]).map((entry) => (
              <option key={entry} value={entry}>
                {scopeLabel(entry)}
              </option>
            ))}
          </select>
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <input
            className="min-w-[12rem] flex-1 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100 placeholder:text-slate-600"
            onChange={(event) => setEvidenceQuery(event.target.value)}
            placeholder="search for the passage that supports this claim"
            value={evidenceQuery}
          />
          <button
            className="rounded border border-slate-600 px-2 py-1 text-xs text-slate-300 disabled:opacity-40"
            disabled={editBusy}
            onClick={() => void searchEvidence()}
            type="button"
          >
            Search evidence
          </button>
        </div>
        {evidenceOptions === null ? null : evidenceOptions.length === 0 ? (
          <p className="mt-2 text-xs text-slate-500">No evidence unit matches that text.</p>
        ) : (
          <ul className="mt-2 max-h-40 space-y-1 overflow-y-auto">
            {evidenceOptions.map((option) => {
              const picked = pendingEvidence.includes(option.evidence_id);
              const where = locatorChips(option.locator ?? {}, option.locator_type);
              return (
                <li key={option.evidence_id}>
                  <button
                    className={`w-full rounded border px-2 py-1 text-left text-xs ${
                      picked
                        ? "border-emerald-600/60 bg-emerald-500/10 text-emerald-200"
                        : "border-slate-800 bg-slate-900/60 text-slate-300"
                    }`}
                    onClick={() =>
                      setPendingEvidence(
                        picked
                          ? pendingEvidence.filter((id) => id !== option.evidence_id)
                          : [...pendingEvidence, option.evidence_id],
                      )
                    }
                    type="button"
                  >
                    <span className="block">
                      #{option.evidence_id} · {option.document_title}
                      {where.length ? ` · ${where.slice(0, 3).join(" · ")}` : ""}
                      {option.external_research ? " · external research" : ""}
                    </span>
                    <span className="mt-0.5 block text-slate-500">{option.snippet}</span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
        <p className="mt-2 text-xs text-slate-500">
          Already cited:{" "}
          {claim.evidence_ids.length
            ? claim.evidence_ids.map((id) => `#${id}`).join(", ")
            : "none — an operator assertion"}
          {pendingEvidence.length
            ? ` · adding ${pendingEvidence.map((id) => `#${id}`).join(", ")}`
            : ""}
        </p>
        <button
          className="mt-2 rounded border border-sky-600/60 px-3 py-1 text-sm text-sky-300 disabled:opacity-40"
          disabled={editBusy}
          onClick={() => void saveEdit()}
          type="button"
        >
          {editBusy ? "Saving…" : "Save edit"}
        </button>
        {editNote ? <p className="mt-2 text-xs text-emerald-300">{editNote}</p> : null}
        {editError ? (
          <div className="mt-2">
            <ErrorBanner message={editError} />
          </div>
        ) : null}
      </div>

      {units === null && !error ? (
        <p className="mt-3 text-sm text-slate-400">Loading the cited passage…</p>
      ) : null}
      {error ? (
        <div className="mt-3">
          <ErrorBanner message={error} />
        </div>
      ) : null}
      {units && units.length === 0 ? (
        <p className="mt-3 rounded border border-amber-500/50 bg-amber-500/10 px-3 py-2 text-sm text-amber-200">
          No evidence unit is linked to this claim, so there is nothing to trace. A verified claim
          with no cited passage is an operator assertion — the publish gate counts it as uncited.
        </p>
      ) : null}
      {units?.map((unit) => (
        <div
          className={
            unit.evidence_id === focusEvidenceId ? "rounded ring-2 ring-sky-500/60" : undefined
          }
          id={`evidence-${unit.evidence_id}`}
          key={unit.evidence_id}
        >
          <EvidenceUnitCard unit={unit} value={value} />
          <div className="ml-3 pb-2 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-slate-500">Judge this passage:</span>
              {(
                [
                  ["supports", "Supports the claim"],
                  ["contradicts", "Contradicts the claim"],
                  ["insufficient", "Doesn't support the claim"],
                ] as const
              ).map(([assessment, label]) => (
                <button
                  key={assessment}
                  className="rounded border border-slate-700 px-2 py-0.5 text-slate-300 disabled:opacity-40"
                  disabled={
                    busy !== null || (assessment !== "supports" && reason.trim().length === 0)
                  }
                  onClick={() => void assess(unit.evidence_id, assessment)}
                  type="button"
                >
                  {busy === `evidence-${unit.evidence_id}-${assessment}` ? "Saving…" : label}
                </button>
              ))}
            </div>
            <p className="mt-1 text-slate-600">
              One question: does the passage cited for this claim support the claim? The RuleGrader
              scores it, and a human verdict here replaces that score — either way it is evidence
              for the claim, never a verdict on whether the claim is true.
            </p>
          </div>
        </div>
      ))}
    </div>
  );
}

function ClaimsExplorer({
  claims,
  loading,
  initialClaimId,
  focusEvidenceId,
  scopes,
  fieldBlocks,
  onChanged,
}: {
  claims: Claim[];
  loading: boolean;
  initialClaimId?: number | null;
  focusEvidenceId?: number | null;
  scopes: string[];
  fieldBlocks: Record<string, string>;
  onChanged: () => Promise<void>;
}) {
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [query, setQuery] = useState("");

  useEffect(() => {
    if (initialClaimId === null || initialClaimId === undefined) return;
    if (claims.some((claim) => claim.id === initialClaimId)) setSelectedId(initialClaimId);
  }, [initialClaimId, claims]);

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return claims;
    return claims.filter((claim) =>
      [
        claim.field_key,
        blockLabel(blockOf(claim.field_key, fieldBlocks)),
        claim.status,
        claim.evidence_scope,
        claimText(claim.value),
      ]
        .join(" ")
        .toLowerCase()
        .includes(needle),
    );
  }, [claims, query, fieldBlocks]);

  // The list is grouped by the passport block each field feeds, so a reviewer
  // reads "this is a materials claim" instead of guessing from a flat key.
  const groups = useMemo(() => {
    const buckets = new Map<string, Claim[]>();
    for (const claim of filtered) {
      const block = blockOf(claim.field_key, fieldBlocks);
      buckets.set(block, [...(buckets.get(block) ?? []), claim]);
    }
    return orderedBlocks(buckets.keys()).map((block) => ({
      block,
      claims: buckets.get(block) ?? [],
    }));
  }, [filtered, fieldBlocks]);

  const selected = filtered.find((claim) => claim.id === selectedId) ?? filtered[0] ?? null;

  if (loading) return <p className="mt-4 text-sm text-slate-400">Loading claims…</p>;

  return (
    <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,22rem)_minmax(0,1fr)]">
      <div className="flex max-h-[34rem] flex-col rounded-lg border border-slate-800">
        <div className="border-b border-slate-800 p-2">
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Filter by field, block, value, status…"
            className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-sm text-slate-100 placeholder:text-slate-600"
          />
          <p className="mt-1 text-xs text-slate-500">
            {filtered.length} claim{filtered.length === 1 ? "" : "s"}
          </p>
        </div>
        <ul className="flex-1 overflow-y-auto">
          {groups.map((group) => (
            <li key={group.block}>
              <p className="sticky top-0 z-10 flex items-center justify-between border-b border-slate-800 bg-slate-950 px-3 py-1 text-[10px] font-semibold uppercase tracking-widest text-slate-400">
                <span>{blockLabel(group.block)}</span>
                <span className="font-normal normal-case tracking-normal text-slate-500">
                  {group.claims.length}
                </span>
              </p>
              <ul>
                {group.claims.map((claim) => {
                  const active = selected?.id === claim.id;
                  const style =
                    EVIDENCE_STATUS_STYLES[claim.status] ?? "border-slate-600 text-slate-300";
                  return (
                    <li key={claim.id}>
                      <button
                        type="button"
                        data-field={claim.field_key}
                        data-testid="claim-row"
                        onClick={() => setSelectedId(claim.id)}
                        className={`block w-full border-b border-slate-900 px-3 py-2 text-left text-sm hover:bg-slate-900/60 ${
                          active ? "bg-slate-900" : ""
                        }`}
                      >
                        <span className="flex flex-wrap items-center gap-2">
                          <span className="font-medium">{claim.field_key}</span>
                          <span className="text-xs text-slate-500">#{claim.id}</span>
                          <span
                            className="rounded-full border border-slate-700 px-1.5 text-[10px] uppercase tracking-wide text-slate-400"
                            data-testid="claim-block"
                            title="The passport block this field feeds"
                          >
                            {blockLabel(blockOf(claim.field_key, fieldBlocks))}
                          </span>
                          <span
                            className={`rounded-full border px-1.5 text-[10px] uppercase ${style}`}
                            title={claimStatusMeaning(claim.status)}
                          >
                            {claimStatusLabel(claim.status)}
                          </span>
                          {claim.flagged_by_change_event ? (
                            <span className="text-[10px] text-violet-300">
                              change #{claim.flagged_by_change_event.change_event_id}
                            </span>
                          ) : null}
                        </span>
                        <span className="mt-0.5 block truncate text-xs text-slate-400">
                          {claimText(claim.value) || "—"}
                          {claim.unit ? ` ${claim.unit}` : ""}
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </li>
          ))}
          {filtered.length === 0 ? (
            <li className="px-3 py-4 text-sm text-slate-400">No claim matches that filter.</li>
          ) : null}
        </ul>
      </div>
      <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
        {selected ? (
          <ClaimDetail
            claim={selected}
            fieldBlocks={fieldBlocks}
            focusEvidenceId={focusEvidenceId}
            scopes={scopes}
            onChanged={onChanged}
          />
        ) : (
          <p className="text-sm text-slate-400">No claims yet — upload a document or enter one.</p>
        )}
      </div>
    </div>
  );
}

/**
 * One open conflict: keep one claim, reject the others, with a required reason.
 * The decision is the human one; the server stamps both sides' history.
 */
function ConflictCard({
  conflict,
  claims,
  fieldBlocks,
  onResolved,
}: {
  conflict: ClaimConflictRow;
  claims: Map<number, Claim>;
  fieldBlocks: Record<string, string>;
  onResolved: () => Promise<void>;
}) {
  const [approvedId, setApprovedId] = useState<number | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const members = conflict.claim_ids
    .map((id) => claims.get(id))
    .filter((claim): claim is Claim => Boolean(claim));

  const resolve = async () => {
    if (approvedId === null) return;
    setBusy(true);
    setError(null);
    try {
      await api.resolveConflict(conflict.id, {
        approved_claim_id: approvedId,
        rejected_claim_ids: conflict.claim_ids.filter((id) => id !== approvedId),
        operator_reason: reason.trim(),
        actor: "operator",
      });
      setApprovedId(null);
      setReason("");
      await onResolved();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "the conflict could not be resolved");
    } finally {
      setBusy(false);
    }
  };

  return (
    <article
      className="rounded-lg border border-slate-800 bg-slate-900/60 p-4"
      data-field={conflict.field_key ?? ""}
      data-testid="conflict-card"
    >
      <header className="flex flex-wrap items-baseline gap-2">
        <span className="font-medium">{conflict.field_key ?? "unknown field"}</span>
        <span
          className="rounded-full border border-slate-700 px-2 py-0.5 text-[11px] uppercase tracking-wide text-slate-300"
          data-testid="conflict-block"
          title="The passport block this field feeds"
        >
          {blockLabel(
            conflict.field_key ? blockOf(conflict.field_key, fieldBlocks) : INTERNAL_BLOCK,
          )}
        </span>
        <span className="text-xs text-slate-500">
          conflict #{conflict.id} · {members.length} competing claim(s)
        </span>
      </header>
      <p className="mt-1 text-xs text-slate-500">
        Approving one claim rejects the others with your reason. Both sides stay in the history;
        nothing is merged or overwritten.
      </p>
      <ul className="mt-3 space-y-1 text-sm">
        {members.map((claim) => (
          <li key={claim.id}>
            <label className="flex flex-wrap items-baseline gap-2">
              <input
                checked={approvedId === claim.id}
                name={`conflict-${conflict.id}`}
                onChange={() => setApprovedId(claim.id)}
                type="radio"
              />
              <span className="text-slate-100">
                {formatValue(claim.value)}
                {claim.unit ? ` ${claim.unit}` : ""}
              </span>
              <span className="text-xs text-slate-500">
                #{claim.id} · {claimStatusLabel(claim.status)} · {scopeLabel(claim.evidence_scope)}
              </span>
            </label>
          </li>
        ))}
        {members.length === 0 ? (
          <li className="text-sm text-slate-400">
            None of this conflict&apos;s claims are in the current product list.
          </li>
        ) : null}
      </ul>
      {error ? (
        <div className="mt-2">
          <ErrorBanner message={error} />
        </div>
      ) : null}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <input
          className="min-w-[12rem] flex-1 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-sm text-slate-100 placeholder:text-slate-600"
          onChange={(event) => setReason(event.target.value)}
          placeholder="Why this value wins (required)"
          value={reason}
        />
        <button
          className="rounded border border-emerald-600/60 px-3 py-1 text-sm text-emerald-300 disabled:opacity-40"
          disabled={busy || approvedId === null || reason.trim().length === 0}
          onClick={() => void resolve()}
          type="button"
        >
          {busy ? "Resolving…" : "Approve this claim, reject the others"}
        </button>
      </div>
    </article>
  );
}

function GapsPanel({
  gaps,
  onEnterClaim,
}: {
  gaps: string[];
  onEnterClaim: (field: string) => void;
}) {
  return (
    <section className="mt-10 max-w-5xl">
      <h2 className="text-xl font-semibold">Gaps</h2>
      <p className="mt-1 max-w-3xl text-sm text-slate-500">
        Fields with a recorded gap — an active claim whose value is absent. A gap stays a gap: it is
        never rendered as a value, and the publish gate counts it as unverified.
      </p>
      {gaps.length === 0 ? (
        <p className="mt-4 rounded-lg border border-slate-800 bg-slate-900/60 p-4 text-sm text-slate-400">
          No gap is recorded for this product.
        </p>
      ) : (
        <ul className="mt-4 flex flex-wrap gap-2">
          {gaps.map((field) => (
            <li
              key={field}
              className="flex items-center gap-2 rounded border border-amber-500/40 bg-amber-500/10 px-3 py-1 text-sm text-amber-200"
            >
              <span className="font-mono">{field}</span>
              <span className="text-xs text-amber-300/80">[TBD]</span>
              <button
                className="text-xs text-sky-300 underline decoration-sky-800"
                onClick={() => onEnterClaim(field)}
                type="button"
              >
                enter a claim
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** Degraded-mode manual entry: the claim lands as `needs_review`, never verified. */
function ManualClaimForm({
  fields,
  scopes,
  field,
  fieldBlocks,
  onFieldChange,
  onCreated,
}: {
  fields: string[];
  scopes: string[];
  field: string;
  fieldBlocks: Record<string, string>;
  onFieldChange: (field: string) => void;
  onCreated: (claim: Claim) => void;
}) {
  const productId = useActiveProductId();
  const fieldGroups = useMemo(() => {
    const buckets = new Map<string, string[]>();
    for (const key of fields) {
      const block = blockOf(key, fieldBlocks);
      buckets.set(block, [...(buckets.get(block) ?? []), key]);
    }
    return orderedBlocks(buckets.keys()).map((block) => ({
      block,
      fields: buckets.get(block) ?? [],
    }));
  }, [fields, fieldBlocks]);
  const [value, setValue] = useState("");
  const [scope, setScope] = useState("unknown");
  const [evidenceId, setEvidenceId] = useState("");
  const [evidenceQuery, setEvidenceQuery] = useState("");
  const [options, setOptions] = useState<EvidenceOption[] | null>(null);
  const [selectedUnit, setSelectedUnit] = useState<EvidenceOption | null>(null);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  // The picker reads the product's own corpus: ingested documents and the
  // web-research documents stored for it (D-051).
  const searchEvidence = async () => {
    setSearching(true);
    setSearchError(null);
    try {
      setOptions(
        (await api.evidence({ q: evidenceQuery.trim(), productId }))
          .evidence_units,
      );
    } catch (exc) {
      setSearchError(exc instanceof Error ? exc.message : "evidence could not be loaded");
    } finally {
      setSearching(false);
    }
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!field) {
      setError("Choose the field this claim fills.");
      return;
    }
    const evidence = evidenceId.trim() ? Number(evidenceId) : undefined;
    if (evidence !== undefined && !Number.isFinite(evidence)) {
      setError("The evidence unit id must be a number.");
      return;
    }
    setBusy(true);
    setError(null);
    setNote(null);
    try {
      const trimmed = value.trim();
      const claim = await api.createClaim({
        product_id: productId,
        field_key: field,
        value: trimmed ? trimmed : null,
        evidence_scope: scope,
        evidence_id: evidence,
        actor: "operator",
      });
      setNote(
        trimmed
          ? `Claim #${claim.id} created as ${claim.status}${
              evidence !== undefined
                ? ` citing evidence #${evidence}`
                : " with no evidence unit — it counts as uncited until one is linked"
            }. Approve it in the claim list above.`
          : `Gap recorded for ${field}: claim #${claim.id} has no value, so it is not a candidate for the field.`,
      );
      setValue("");
      setEvidenceId("");
      setSelectedUnit(null);
      setOptions(null);
      setEvidenceQuery("");
      onCreated(claim);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "the claim could not be created");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="mt-10 max-w-5xl" id="manual-claim">
      <h2 className="text-xl font-semibold">Manual claim entry</h2>
      <p className="mt-1 max-w-3xl text-sm text-slate-500">
        Degraded-mode path: a person types a value against a field, optionally citing one evidence
        unit by id. The claim lands as <span className="text-slate-300">needs_review</span>;
        approval stays a separate human act. Leave the value empty to record a gap.
      </p>
      <form className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-5" onSubmit={submit}>
        <label className="text-xs text-slate-400">
          Field
          <select
            className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100"
            onChange={(event) => onFieldChange(event.target.value)}
            value={field}
          >
            <option value="">choose…</option>
            {fieldGroups.map((group) => (
              <optgroup key={group.block} label={blockLabel(group.block)}>
                {group.fields.map((key) => (
                  <option key={key} value={key}>
                    {key}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </label>
        <label className="text-xs text-slate-400">
          Value (empty = gap)
          <input
            className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100 placeholder:text-slate-600"
            onChange={(event) => setValue(event.target.value)}
            placeholder="exact value"
            value={value}
          />
        </label>
        <label className="text-xs text-slate-400">
          Scope
          <select
            className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100"
            onChange={(event) => setScope(event.target.value)}
            value={scope}
          >
            {scopes.map((entry) => (
              <option key={entry} value={entry}>
                {entry}
              </option>
            ))}
          </select>
        </label>
        <label className="text-xs text-slate-400">
          Evidence unit id (optional)
          <input
            className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100 placeholder:text-slate-600"
            inputMode="numeric"
            onChange={(event) => {
              setEvidenceId(event.target.value);
              setSelectedUnit(null);
            }}
            placeholder="e.g. 412"
            value={evidenceId}
          />
        </label>
        <div className="flex items-end">
          <button
            className="rounded border border-emerald-600/60 px-3 py-1 text-sm text-emerald-300 disabled:opacity-40"
            disabled={busy}
            type="submit"
          >
            {busy ? "Creating…" : "Create claim"}
          </button>
        </div>
      </form>

      <div className="mt-3 rounded-lg border border-slate-800 bg-slate-900/40 p-3">
        <p className="text-sm text-slate-300">Link the passage this claim comes from</p>
        <p className="mt-1 max-w-3xl text-xs text-slate-500">
          Search the evidence this product already has — its ingested documents and its
          web-research sources — and pick the passage you read. A claim with no unit is an operator
          assertion (uncited), and a block cannot be published on external research alone.
        </p>
        <div className="mt-2 flex flex-wrap gap-2">
          <input
            className="min-w-0 flex-1 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100 placeholder:text-slate-600"
            onChange={(event) => setEvidenceQuery(event.target.value)}
            placeholder="search the passage text (e.g. recycled content)"
            value={evidenceQuery}
          />
          <button
            className="rounded border border-slate-600 px-3 py-1 text-xs text-slate-300 disabled:opacity-40"
            disabled={searching}
            onClick={() => void searchEvidence()}
            type="button"
          >
            {searching ? "Searching…" : "Search evidence"}
          </button>
        </div>
        {searchError ? (
          <p className="mt-2 text-xs text-rose-300">{searchError}</p>
        ) : null}
        {selectedUnit ? (
          <p className="mt-2 text-xs text-emerald-300">
            Citing evidence #{selectedUnit.evidence_id} ·{" "}
            {selectedUnit.document_title ?? "unknown document"}
            {selectedUnit.doc_type ? ` · ${selectedUnit.doc_type}` : ""}
            {selectedUnit.external_research ? " · external research" : ""} —{" "}
            <button
              className="underline"
              onClick={() => {
                setSelectedUnit(null);
                setEvidenceId("");
              }}
              type="button"
            >
              clear
            </button>
          </p>
        ) : (
          <p className="mt-2 text-xs text-slate-500">
            {evidenceId.trim()
              ? `Citing evidence #${evidenceId.trim()} (typed by id)`
              : "No evidence unit linked — this claim will be uncited."}
          </p>
        )}
        {options ? (
          options.length ? (
            <ul className="mt-2 max-h-64 space-y-1 overflow-y-auto">
              {options.map((unit) => (
                <li key={unit.evidence_id}>
                  <button
                    className="w-full rounded border border-slate-800 px-2 py-1 text-left text-xs hover:border-slate-600"
                    onClick={() => {
                      setEvidenceId(String(unit.evidence_id));
                      setSelectedUnit(unit);
                    }}
                    type="button"
                  >
                    <span className="font-mono text-sky-300">#{unit.evidence_id}</span>{" "}
                    <span className="text-slate-300">
                      {unit.document_title ?? "unknown document"}
                    </span>
                    {unit.doc_type ? (
                      <span className="text-slate-500"> · {unit.doc_type}</span>
                    ) : null}
                    {unit.external_research ? (
                      <span className="text-violet-300"> · external research</span>
                    ) : null}
                    <span className="block text-slate-500">
                      {locatorChips(unit.locator, unit.locator_type).join(" · ")}
                    </span>
                    <span className="mt-0.5 block text-slate-400">{unit.snippet}</span>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-2 text-xs text-slate-500">
              No evidence matches that text for this product.
            </p>
          )
        ) : null}
      </div>

      {note ? (
        <p className="mt-2 text-xs text-emerald-300">{note}</p>
      ) : null}
      {error ? (
        <div className="mt-2">
          <ErrorBanner message={error} />
        </div>
      ) : null}
    </section>
  );
}

function EvidenceWorkspace() {
  const productId = useActiveProductId();
  const [claims, setClaims] = useState<Claim[]>([]);
  const [initialClaimId, setInitialClaimId] = useState<number | null>(null);
  const [wantedEvidenceId, setWantedEvidenceId] = useState<number | null>(null);
  const [conflicts, setConflicts] = useState<ClaimConflictRow[]>([]);
  const [manualField, setManualField] = useState("");
  const [assessments, setAssessments] = useState<ReconciliationAssessment[]>([]);
  const [calculations, setCalculations] = useState<Calculation[]>([]);
  const [product, setProduct] = useState<ProductSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [recalculating, setRecalculating] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [published, setPublished] = useState<PublishResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [
        claimResponse,
        conflictResponse,
        assessmentResponse,
        calculationResponse,
        productResponse,
      ] = await Promise.all([
        api.claims(),
        api.conflicts(),
        api.assessments(),
        api.calculations(),
        api.product(),
      ]);
      setClaims(claimResponse.claims);
      setConflicts(conflictResponse.claim_conflicts);
      setAssessments(assessmentResponse.reconciliation_assessments);
      setCalculations(calculationResponse.calculations);
      setProduct(productResponse);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "failed to load the review surface");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // Deep link from /change: ?claim=22 selects the claim the flip flagged (D-045).
  useEffect(() => {
    const raw = new URLSearchParams(window.location.search).get("claim");
    const parsed = raw ? Number(raw) : Number.NaN;
    if (Number.isFinite(parsed)) setInitialClaimId(parsed);
  }, []);

  // Deep link from a citation or evidence chip: ?evidence=412 opens the claim
  // that cites that unit (and the detail highlights it).
  useEffect(() => {
    const raw = new URLSearchParams(window.location.search).get("evidence");
    const parsed = raw ? Number(raw) : Number.NaN;
    if (Number.isFinite(parsed)) setWantedEvidenceId(parsed);
  }, []);

  useEffect(() => {
    if (wantedEvidenceId === null) return;
    const citing = claims.find((claim) => claim.evidence_ids.includes(wantedEvidenceId));
    if (citing) setInitialClaimId(citing.id);
  }, [wantedEvidenceId, claims]);

  const claimsById = useMemo(
    () => new Map(claims.map((claim) => [claim.id, claim])),
    [claims],
  );


  const researchClaims = useMemo(
    () => claims.filter((claim) => claim.extraction_meta?.source_class === "external_research"),
    [claims],
  );

  const recalculate = async () => {
    setRecalculating(true);
    setError(null);
    try {
      await api.recalculate();
      await load();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "recalculation failed");
    } finally {
      setRecalculating(false);
    }
  };

  // The human publish action (D-046): the server re-runs the same gate and
  // writes an immutable snapshot; a refusal arrives as {detail} and is shown.
  const publishNow = async () => {
    setPublishing(true);
    setError(null);
    setPublished(null);
    try {
      const result = await api.publishPassport();
      setPublished(result);
      await load();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "the passport could not be published");
    } finally {
      setPublishing(false);
    }
  };

  const acceptCalculation = async (calculationId: number) => {
    setError(null);
    try {
      await api.approveCalculation(calculationId);
      await load();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "calculation approval failed");
    }
  };

  // The gap chips hand the field to the manual form instead of inventing a value.
  const enterClaim = (field: string) => {
    setManualField(field);
    document.getElementById("manual-claim")?.scrollIntoView({ behavior: "smooth", block: "center" });
  };

  const claimCreated = (claim: Claim) => {
    setInitialClaimId(claim.id);
    void load();
  };

  return (
    <main className="min-h-screen bg-slate-950 px-8 py-10 text-slate-100">
      <header className="max-w-5xl">
        <p className="text-sm uppercase tracking-widest text-slate-400">
          Operator only — internal surface
        </p>
        <h1 className="mt-2 text-3xl font-semibold">Evidence Reconciliation</h1>
        <p className="mt-2 max-w-3xl text-sm text-slate-400">
          Deterministic classifications of each new claim against existing claims for product{" "}
          {productId}, and the deterministic calculation engine that turns verified claims into
          numbers. Nothing here publishes: every action is a human decision and writes an audit
          record.
        </p>
        <div className="mt-4">
          <Navigation current="evidence" publicId={product?.public_id ?? null} />
        </div>
      </header>

      {error ? (
        <div className="mt-6 max-w-5xl">
          <ErrorBanner message={error} />
        </div>
      ) : null}

      <section className="mt-8 max-w-5xl">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-xl font-semibold">Publish readiness</h2>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={publishing || !product?.publish_gate.ready}
              onClick={() => void publishNow()}
              className="rounded border border-emerald-600/60 px-3 py-1 text-sm text-emerald-300 disabled:opacity-40"
              title={
                product?.publish_gate.ready
                  ? "Publish an immutable snapshot — the public_id and QR code stay the same"
                  : "Blocked by the gate; the block cards below say why"
              }
            >
              {publishing ? "Publishing…" : "Publish passport"}
            </button>
            <button
              type="button"
              onClick={() => void load()}
              className="rounded border border-slate-700 px-3 py-1 text-sm text-slate-300"
            >
              Refresh
            </button>
          </div>
        </div>
        <p className="mt-1 text-sm text-slate-500">
          The same deterministic check the publish action runs, shown before you press it. A block
          needs a verified claim, and not every one of its verified claims may cite external
          research only — link at least one verified claim to an internal document.
        </p>

        {product === null ? (
          <p className="mt-4 text-sm text-slate-400">Loading publish readiness…</p>
        ) : (
          <>
            <p
              className={`mt-4 rounded-md border px-3 py-2 text-sm ${
                product.publish_gate.ready
                  ? "border-emerald-500/50 bg-emerald-500/10 text-emerald-200"
                  : "border-amber-500/50 bg-amber-500/10 text-amber-200"
              }`}
            >
              {product.publish_gate.ready
                ? "Every block has internal support — the publish gate would pass."
                : `Publish would be refused for: ${product.publish_gate.blocking_blocks.join(
                    ", ",
                  )}.`}
            </p>
            {published ? (
              <p className="mt-3 rounded-md border border-emerald-500/50 bg-emerald-500/10 px-3 py-2 text-sm text-emerald-200">
                Published version {published.version_no}. The buyer passport is live at{" "}
                <Link
                  className="underline"
                  href={`/passport?public_id=${published.public_id}`}
                >
                  /passport?public_id={published.public_id}
                </Link>{" "}
                — the QR code and public_id are stable, so a printed copy still resolves.
              </p>
            ) : null}
            <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
              {Object.entries(product.publish_gate.blocks).map(([block, gate]) => {
                const totals = product.blocks[block];
                const externalOnly = gate.verified > 0 && gate.external_only === gate.verified;
                const style = gate.passes
                  ? "border-emerald-500/60 text-emerald-300"
                  : externalOnly
                    ? "border-rose-500/60 text-rose-200"
                    : "border-amber-500/60 text-amber-300";
                return (
                  <article
                    key={block}
                    className="rounded-lg border border-slate-800 bg-slate-900/60 p-3"
                  >
                    <header className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-medium capitalize">{block}</span>
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[11px] uppercase tracking-wide ${style}`}
                      >
                        {gate.passes ? "would publish" : "would block publish"}
                      </span>
                    </header>
                    <p className="mt-1 text-xs text-slate-400">
                      {gate.verified}/{totals?.total ?? "—"} fields verified
                      {gate.external_only
                        ? ` · ${gate.external_only} external-only`
                        : ""}
                      {gate.internal ? ` · ${gate.internal} internal` : ""}
                      {gate.uncited ? ` · ${gate.uncited} uncited` : ""}
                    </p>
                    {gate.uncited ? (
                      <p className="mt-1 text-xs text-amber-300/80">
                        {gate.uncited} verified claim{gate.uncited === 1 ? " cites" : "s cite"} no
                        evidence — an operator assertion, not internal support.
                      </p>
                    ) : null}
                    {gate.reason ? (
                      <p className="mt-1 text-xs text-slate-300">{gate.reason}</p>
                    ) : null}
                  </article>
                );
              })}
            </div>
          </>
        )}
      </section>

      <section className="mt-10 max-w-5xl">
        <h2 className="text-xl font-semibold">Claims &amp; cited passages</h2>
        <p className="mt-1 max-w-3xl text-sm text-slate-500">
          Pick a claim to read the passage it was drawn from — verbatim from storage, with the
          matched part marked — plus the locator (page, or sheet and row and column), the evidence
          id and the unit hash. This is what approval has to mean: the number and the sentence that
          states it, together. Every claim and every conflict is labelled with the passport block its
          field feeds — Identity, Materials, Origin &amp; manufacturing, Sustainability, or Internal
          for a calculation input that is never published. Passages never reach the buyer passport;
          only each field&apos;s source name and position does.
        </p>
        <dl className="mt-3 grid max-w-4xl gap-2 text-xs text-slate-400 sm:grid-cols-2">
          {(
            [
              ["extracted", "Machine-extracted"],
              ["needs_review", "Needs review"],
              ["verified", "Human-approved"],
              ["rejected", "Rejected"],
            ] as const
          ).map(([status, label]) => (
            <div key={status} className="rounded border border-slate-800 bg-slate-900/40 p-2">
              <dt>
                <span
                  className={`rounded-full border px-2 py-0.5 text-[10px] uppercase tracking-wide ${
                    EVIDENCE_STATUS_STYLES[status] ?? "border-slate-600 text-slate-300"
                  }`}
                >
                  {label}
                </span>
              </dt>
              <dd className="mt-1">{CLAIM_STATUS_MEANINGS[status]}</dd>
            </div>
          ))}
        </dl>
        <p className="mt-2 max-w-3xl text-xs text-slate-500">
          The status says what happened to the claim; it is not the passport&apos;s label. A
          human-approved claim prints on the passport as <em>Verified</em> or{" "}
          <em>Supplier-declared</em>, depending on whether it speaks for the product or only for the
          supplier&apos;s material — a machine-extracted claim appears nowhere on it.
        </p>
        {wantedEvidenceId !== null && !loading ? (
          claims.some((claim) => claim.evidence_ids.includes(wantedEvidenceId)) ? null : (
            <p className="mt-2 rounded border border-amber-500/50 bg-amber-500/10 px-3 py-2 text-sm text-amber-200">
              Evidence #{wantedEvidenceId} is not cited by any claim yet, so there is no claim
              detail to open. It becomes traceable once a claim cites it.
            </p>
          )
        ) : null}
        <ClaimsExplorer
          claims={claims}
          fieldBlocks={product?.field_blocks ?? {}}
          focusEvidenceId={wantedEvidenceId}
          initialClaimId={initialClaimId}
          loading={loading}
          scopes={product?.scopes ?? []}
          onChanged={load}
        />
      </section>

      <section className="mt-10 max-w-5xl">
        <h2 className="text-xl font-semibold">Conflicts</h2>
        <p className="mt-1 max-w-3xl text-sm text-slate-500">
          Competing values for one field, opened by deterministic ingestion validation. Approve the
          claim that wins and reject the others with a reason — never merge two documents into one
          value. Supplier-lot and multi-valued fields are not treated as competitors.
        </p>
        {conflicts.length === 0 ? (
          <p className="mt-4 rounded-lg border border-slate-800 bg-slate-900/60 p-4 text-sm text-slate-400">
            No open conflict. A conflict opens only when two comparable claims state different
            values for the same field.
          </p>
        ) : (
          <div className="mt-4 space-y-3">
            {conflicts.map((conflict) => (
              <ConflictCard
                claims={claimsById}
                conflict={conflict}
                fieldBlocks={product?.field_blocks ?? {}}
                key={conflict.id}
                onResolved={load}
              />
            ))}
          </div>
        )}
      </section>

      <GapsPanel gaps={product?.gaps ?? []} onEnterClaim={enterClaim} />

      <ManualClaimForm
        field={manualField}
        fieldBlocks={product?.field_blocks ?? {}}
        fields={product?.fields ?? []}
        onCreated={claimCreated}
        onFieldChange={setManualField}
        scopes={product?.scopes ?? []}
      />

      <section className="mt-10 max-w-5xl">
        <h2 className="text-xl font-semibold">Research-sourced claims</h2>
        <p className="mt-1 text-sm text-slate-500">
          Claims created from an external research source. The passage shown is the cited evidence
          unit, verbatim from storage; the page is context for the rules, never support for this
          product&apos;s own value.
        </p>

        {researchClaims.length === 0 ? (
          <p className="mt-4 rounded-lg border border-slate-800 bg-slate-900/60 p-4 text-sm text-slate-400">
            No research-sourced claims yet. Cite the passage you read from a source card on{" "}
            <Link href="/research" className="text-sky-300 underline decoration-sky-800">
              /research
            </Link>
            .
          </p>
        ) : (
          <div className="mt-4 space-y-3">
            {researchClaims.map((claim) => {
              const previews = claim.evidence_previews ?? [];
              const preview = previews.find((entry) => entry.external_research) ?? previews[0];
              const metaHost =
                typeof claim.extraction_meta?.source_host === "string"
                  ? claim.extraction_meta.source_host
                  : null;
              const host = preview?.host ?? metaHost;
              return (
                <article
                  key={claim.id}
                  className="rounded-lg border border-slate-800 bg-slate-900/60 p-4"
                >
                  <header className="flex flex-wrap items-baseline gap-2">
                    <span className="font-medium">{claim.field_key}</span>
                    <span className="text-xs text-slate-500">#{claim.id}</span>
                    <span
                      className="rounded-full border border-slate-700 px-2 py-0.5 text-[11px] uppercase tracking-wide text-slate-300"
                      title="The passport block this field feeds"
                    >
                      {blockLabel(blockOf(claim.field_key, product?.field_blocks ?? {}))}
                    </span>
                    <span className="rounded-full border border-slate-600 px-2 py-0.5 text-xs uppercase tracking-wide text-slate-300">
                      {claim.status}
                    </span>
                    <span className="text-xs text-slate-500">{claim.evidence_scope}</span>
                  </header>
                  <p className="mt-1 text-sm text-slate-100">
                    {formatValue(claim.value)}
                    {claim.unit ? ` ${claim.unit}` : ""}
                  </p>
                  <p className="mt-2 text-xs text-slate-500">
                    Source:{" "}
                    {preview?.url ? (
                      <a
                        href={preview.url}
                        target="_blank"
                        rel="noreferrer"
                        className="text-sky-300 underline decoration-sky-800"
                      >
                        {host ?? preview.url}
                      </a>
                    ) : (
                      (host ?? "—")
                    )}
                    {preview ? ` · evidence #${preview.evidence_id}` : " · no evidence linked"}
                  </p>
                  {preview?.snippet ? (
                    <>
                      <blockquote className="mt-2 border-l-2 border-slate-700 pl-3 text-xs italic text-slate-400">
                        &ldquo;{preview.snippet}&rdquo;
                      </blockquote>
                      {looksLikeBinary(preview.snippet) ? (
                        <p className="mt-1 text-xs text-amber-300/80">
                          This passage looks like undecoded file bytes rather than text — the
                          source page was not extracted as readable text, so the citation is
                          shown as stored and should be checked against the page itself.
                        </p>
                      ) : null}
                    </>
                  ) : null}
                </article>
              );
            })}
          </div>
        )}
      </section>

      <section className="mt-10 max-w-5xl">
        <div className="flex items-center justify-between">
          <h2 className="text-xl font-semibold">Reconciliation</h2>
          <button
            type="button"
            onClick={() => void load()}
            className="rounded border border-slate-700 px-3 py-1 text-sm text-slate-300"
          >
            Refresh
          </button>
        </div>
        <p className="mt-1 text-sm text-slate-500">
          A newer value is only proposed. Old claims and documents are never deleted or
          overwritten.
        </p>

        {loading ? (
          <p className="mt-4 text-sm text-slate-400">Loading assessments…</p>
        ) : assessments.length === 0 ? (
          <p className="mt-4 rounded-lg border border-slate-800 bg-slate-900/60 p-4 text-sm text-slate-400">
            No assessments yet. Upload or enter a claim for a field that already has an active
            claim.
          </p>
        ) : (
          <div className="mt-4 space-y-3">
            {assessments.map((assessment) => (
              <AssessmentCard
                key={assessment.id}
                assessment={assessment}
                claims={claimsById}
                onChanged={load}
              />
            ))}
          </div>
        )}
      </section>

      <section className="mt-10 max-w-5xl">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-xl font-semibold">Calculations</h2>
          <button
            type="button"
            disabled={recalculating}
            onClick={() => void recalculate()}
            className="rounded border border-sky-600/60 px-3 py-1 text-sm text-sky-300 disabled:opacity-40"
          >
            {recalculating ? "Recalculating…" : "Recalculate"}
          </button>
        </div>
        <p className="mt-1 text-sm text-slate-500">
          Pure functions of verified claim values — no LLM arithmetic. A recompute inserts a new
          row and stamps the prior approved row superseded.
        </p>

        {calculations.length === 0 ? (
          <p className="mt-4 rounded-lg border border-slate-800 bg-slate-900/60 p-4 text-sm text-slate-400">
            No calculations yet. Recalculate once verified inputs exist.
          </p>
        ) : (
          <div className="mt-4 overflow-x-auto rounded-lg border border-slate-800">
            <table className="w-full min-w-[54rem] text-left text-sm">
              <thead className="bg-slate-900/80 text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="px-3 py-2">Result</th>
                  <th className="px-3 py-2">Formula</th>
                  <th className="px-3 py-2">Output</th>
                  <th className="px-3 py-2">Status</th>
                  <th className="px-3 py-2">Inputs</th>
                  <th className="px-3 py-2">Approved by</th>
                  <th className="px-3 py-2" />
                </tr>
              </thead>
              <tbody>
                {calculations.map((calculation) => {
                  const internal = INTERNAL_ONLY.has(calculation.formula_key);
                  const statusStyle =
                    CALC_STATUS_STYLES[calculation.status] ??
                    "border-slate-600 text-slate-300";
                  return (
                    <tr key={calculation.id} className="border-t border-slate-800">
                      <td className="px-3 py-2">
                        <p className="font-medium">
                          {FORMULA_LABELS[calculation.formula_key] ?? calculation.formula_key}
                        </p>
                        <p className="text-xs text-slate-500">
                          #{calculation.id}
                          {calculation.supersedes_id
                            ? ` supersedes #${calculation.supersedes_id}`
                            : ""}
                          {internal ? " · internal — never public" : " · passport-visible"}
                        </p>
                      </td>
                      <td className="px-3 py-2 text-xs text-slate-400">
                        {calculation.formula_version}
                        {calculation.conversion_rate !== null
                          ? ` · rate ${calculation.conversion_rate}`
                          : ""}
                      </td>
                      <td className="px-3 py-2">
                        {formatValue(calculation.output_value)}
                        {calculation.output_unit ? ` ${calculation.output_unit}` : ""}
                        {calculation.currency ? ` (${calculation.currency})` : ""}
                      </td>
                      <td className="px-3 py-2">
                        <span
                          className={`rounded-full border px-2 py-0.5 text-xs uppercase tracking-wide ${statusStyle}`}
                        >
                          {calculation.status}
                        </span>
                      </td>
                      <td className="px-3 py-2 text-xs text-slate-400">
                        {calculation.input_claim_ids.map((id) => `#${id}`).join(", ") || "—"}
                      </td>
                      <td className="px-3 py-2 text-xs text-slate-400">
                        {calculation.approved_by ?? "—"}
                      </td>
                      <td className="px-3 py-2 text-right">
                        {calculation.status !== "approved" &&
                        calculation.status !== "superseded" ? (
                          <button
                            type="button"
                            onClick={() => void acceptCalculation(calculation.id)}
                            className="rounded border border-emerald-600/60 px-2 py-1 text-xs text-emerald-300"
                          >
                            Accept
                          </button>
                        ) : null}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </main>
  );
}

export default function EvidencePage() {
  return (
    <RequireSession>
      <EvidenceWorkspace />
    </RequireSession>
  );
}
