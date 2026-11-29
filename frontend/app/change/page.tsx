"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";

import { api, type ChangeEvent, type ChangeEventIteration, type ImpactReport } from "@/lib/api";

const STATUS_STYLES: Record<string, string> = {
  pending_confirmation: "border-amber-500/60 text-amber-300",
  investigating: "border-sky-500/60 text-sky-300",
  report_ready: "border-violet-500/60 text-violet-300",
  resolved: "border-emerald-500/60 text-emerald-300",
};

const KIND_LABELS: Record<string, string> = {
  revision: "Revision",
  cross_document: "Different document",
};

function docLabel(event: ChangeEvent, versionId: number | null): string {
  const entry = (event.source_documents ?? []).find((item) => item.version_id === versionId);
  if (!entry) return "an unnamed document";
  return entry.version_no
    ? `${entry.title ?? "document"} v${entry.version_no}`
    : (entry.title ?? "document");
}

function recencySentence(event: ChangeEvent): string {
  if (event.kind !== "cross_document") return "";
  const basis = event.recency?.basis;
  if (!basis || basis === "none") {
    return "No ordering — neither document is newer, so this is a contradiction, not a supersession.";
  }
  return `${docLabel(event, event.recency?.newer_version_id ?? null)} is newer by ${basis.replace(
    /_/g,
    " ",
  )} than ${docLabel(event, event.recency?.older_version_id ?? null)}.`;
}

function formatTime(value: string | null): string {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}

//: Diff fields that exist for provenance lookups, not for the operator to read.
const HIDDEN_DIFF_KEYS = new Set(["claim_id", "document_version_id"]);

function formatValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "string" || typeof value === "number") return String(value);
  if (Array.isArray(value)) return value.map(formatValue).join(", ");
  if (typeof value === "object") {
    const record = value as Record<string, unknown>;
    // Report diffs carry {value, unit, evidence_scope, status, claim_id,
    // document_version_id}: show what a reader can use, never the row ids.
    if ("value" in record) {
      const rest = Object.entries(record)
        .filter(([key]) => key !== "value" && !HIDDEN_DIFF_KEYS.has(key))
        .map(([key, entry]) => `${key}: ${formatValue(entry)}`);
      return [formatValue(record.value), ...rest].join(" · ");
    }
    return Object.entries(record)
      .map(([key, entry]) => `${key}: ${formatValue(entry)}`)
      .join(" · ");
  }
  return String(value);
}

function summarize(output: unknown): string {
  if (output === null || output === undefined) return "—";
  const text = typeof output === "string" ? output : JSON.stringify(output);
  return text.length > 220 ? `${text.slice(0, 220)}…` : text;
}

function ErrorBanner({ message }: { message: string }) {
  return (
    <p className="rounded-md border border-rose-500/50 bg-rose-500/10 px-3 py-2 text-sm text-rose-200">
      {message}
    </p>
  );
}

function EvidenceLinks({ ids }: { ids: number[] }) {
  if (!ids?.length) return <span className="text-xs text-slate-500">no evidence cited</span>;
  return (
    <span className="flex flex-wrap gap-1">
      {ids.map((id) => (
        <Link
          key={id}
          className="rounded border border-sky-600/60 px-1.5 py-0.5 text-xs text-sky-300"
          href="/evidence"
        >
          evidence #{id}
        </Link>
      ))}
    </span>
  );
}

function TraceList({ event }: { event: ChangeEvent }) {
  const iterations: ChangeEventIteration[] = event.agent_run?.iterations ?? [];
  if (!event.agent_run) {
    return (
      <p className="text-sm text-slate-400">
        No agent run yet. The version pairing was confirmed at upload; press{" "}
        <span className="text-slate-200">Run investigation</span> above to start the read-only
        agent — it reads documents, versions, claims and evidence, writes one report and stops.
      </p>
    );
  }
  return (
    <div className="space-y-2">
      <p className="text-xs text-slate-500">
        run #{event.agent_run.id} · {event.agent_run.iterations_used ?? 0} iteration(s) · outcome{" "}
        {event.agent_run.outcome ?? "—"} · {event.agent_run.llm_profile ?? "—"}
        {event.agent_run.error ? ` · error: ${event.agent_run.error}` : ""}
      </p>
      <ol className="space-y-2">
        {iterations.map((iteration, index) => (
          <li key={`${index}-${iteration.tool ?? "iteration"}`} className="rounded border border-slate-800 p-2">
            <p className="text-xs font-mono text-slate-400">
              iteration {iteration.iteration ?? index + 1} · {iteration.tool ?? "unknown tool"}
            </p>
            <p className="mt-1 break-words text-xs text-slate-400">{summarize(iteration.output)}</p>
          </li>
        ))}
      </ol>
      {iterations.length === 0 ? (
        <p className="text-xs text-slate-500">The run recorded no iterations.</p>
      ) : null}
      <p className="text-xs text-slate-500">
        Read-only tools: the agent reads documents, versions, claims and evidence and writes one
        report. It cannot approve, verify, publish or flip a claim.
      </p>
    </div>
  );
}

function ReportCard({ report }: { report: ImpactReport }) {
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3 text-xs text-slate-400">
        <span className="rounded border border-slate-700 px-2 py-0.5">outcome: {report.outcome}</span>
        <span className="rounded border border-slate-700 px-2 py-0.5">
          {report.iterations_used} iteration(s)
        </span>
      </div>

      <section>
        <h3 className="text-sm font-semibold text-slate-200">Changed values</h3>
        {report.changed_values.length ? (
          <table className="mt-2 w-full border-collapse text-xs">
            <thead>
              <tr className="text-left uppercase tracking-wide text-slate-500">
                <th className="border-b border-slate-800 py-1">Field</th>
                <th className="border-b border-slate-800 py-1">Before</th>
                <th className="border-b border-slate-800 py-1">After</th>
                <th className="border-b border-slate-800 py-1">Evidence</th>
              </tr>
            </thead>
            <tbody>
              {report.changed_values.map((change) => (
                <tr key={change.field_key} className="align-top">
                  <td className="border-b border-slate-900 py-1 pr-2 font-mono">{change.field_key}</td>
                  <td className="border-b border-slate-900 py-1 pr-2">{formatValue(change.old)}</td>
                  <td className="border-b border-slate-900 py-1 pr-2">{formatValue(change.new)}</td>
                  <td className="border-b border-slate-900 py-1">
                    <EvidenceLinks ids={change.evidence_ids} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="mt-1 text-xs text-slate-500">No value changed between the versions.</p>
        )}
      </section>

      <section>
        <h3 className="text-sm font-semibold text-slate-200">Affected claims</h3>
        {report.affected_claims.length ? (
          <ul className="mt-2 space-y-2">
            {report.affected_claims.map((claim) => (
              <li key={claim.claim_id} className="rounded border border-slate-800 p-2 text-xs">
                <p className="text-slate-300">
                  claim #{claim.claim_id} · {claim.field_key ?? "unknown field"} · severity {claim.severity}
                </p>
                <p className="mt-1 text-slate-400">{claim.reason}</p>
                <p className="mt-1">
                  <EvidenceLinks ids={claim.evidence_ids} />
                </p>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-1 text-xs text-slate-500">No existing claim is affected.</p>
        )}
      </section>

      <section>
        <h3 className="text-sm font-semibold text-slate-200">Applicability</h3>
        {report.applicability_findings.length ? (
          <ul className="mt-2 space-y-1 text-xs text-slate-400">
            {report.applicability_findings.map((finding) => (
              <li key={finding.question}>
                <span className="mr-2 rounded border border-slate-700 px-1.5 py-0.5 text-slate-300">
                  {finding.status}
                </span>{" "}
                <span className="text-slate-300">{finding.question}</span>{" "}
                <EvidenceLinks ids={finding.evidence_ids} />
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-1 text-xs text-slate-500">No applicability question was raised.</p>
        )}
      </section>

      <section>
        <h3 className="text-sm font-semibold text-slate-200">Uncertainties and open questions</h3>
        <ul className="mt-2 list-inside list-disc text-xs text-slate-400">
          {report.uncertainties.map((item) => (
            <li key={`uncertainty-${item}`}>{item}</li>
          ))}
          {report.unresolved_questions.map((item) => (
            <li key={`question-${item}`} className="text-amber-300">
              {item}
            </li>
          ))}
          {report.uncertainties.length === 0 && report.unresolved_questions.length === 0 ? (
            <li>None recorded.</li>
          ) : null}
        </ul>
      </section>

      <section>
        <h3 className="text-sm font-semibold text-slate-200">Recommended actions</h3>
        <ul className="mt-2 space-y-1 text-xs text-slate-400">
          {report.recommended_actions.map((action, index) => (
            <li key={`${action.action}-${index}`}>
              <span className="font-mono text-slate-300">{action.action}</span>
              {action.targets.length ? ` · claims ${action.targets.join(", ")}` : ""}
              <span className="ml-2">
                <EvidenceLinks ids={action.evidence_ids} />
              </span>
            </li>
          ))}
          {report.recommended_actions.length === 0 ? <li>No action recommended.</li> : null}
        </ul>
        <p className="mt-2 text-xs text-slate-500">
          Recommendations only. A deterministic service moves affected verified claims to
          needs_review; the operator re-decides them in Evidence Intelligence.
        </p>
      </section>
    </div>
  );
}

export default function ChangeImpactCenter() {
  const [events, setEvents] = useState<ChangeEvent[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<null | "investigate" | "apply" | "resolve">(null);
  const [note, setNote] = useState<string | null>(null);
  const [resolveReason, setResolveReason] = useState("");
  const [wantedEventId, setWantedEventId] = useState<number | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const body = await api.changeEvents();
      setEvents(body.change_events);
      setSelectedId((current) => current ?? body.change_events[0]?.id ?? null);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "change events could not be loaded");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  // An open event can change without an action on this page: a deterministic
  // apply, or an auto-resolve after the operator re-decides the affected claims
  // in Evidence Intelligence. Poll while anything is open, stop when all are
  // resolved; the Refresh button covers the rest.
  const anyOpen = useMemo(
    () => events.some((event) => event.status !== "resolved"),
    [events],
  );

  useEffect(() => {
    if (!anyOpen) return;
    const timer = setInterval(() => void load(), 2000);
    return () => clearInterval(timer);
  }, [anyOpen, load]);

  // Deep link from /evidence: ?event=3 selects the event a claim was flagged by (D-045).
  useEffect(() => {
    const raw = new URLSearchParams(window.location.search).get("event");
    const parsed = raw ? Number(raw) : Number.NaN;
    if (Number.isFinite(parsed)) setWantedEventId(parsed);
  }, []);

  useEffect(() => {
    if (wantedEventId === null) return;
    if (events.some((event) => event.id === wantedEventId)) setSelectedId(wantedEventId);
  }, [wantedEventId, events]);

  const selected = useMemo(
    () => events.find((event) => event.id === selectedId) ?? null,
    [events, selectedId],
  );

  // D-044: two separate human actions — the agent runs, then a deterministic
  // service applies its report. Neither one approves or publishes anything.
  const investigate = async () => {
    if (!selected) return;
    setBusy("investigate");
    setError(null);
    setNote(null);
    try {
      const result = await api.investigateChangeEvent(selected.id);
      setNote(
        `Agent run #${result.agent_run.id} finished (${result.agent_run.outcome ?? "—"}) in ${
          result.agent_run.iterations_used ?? 0
        } iteration(s). The report recommends only — no claim was approved.`,
      );
      await load();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "the investigation could not run");
    } finally {
      setBusy(null);
    }
  };

  const applyReport = async () => {
    if (!selected) return;
    setBusy("apply");
    setError(null);
    setNote(null);
    try {
      const result = await api.applyChangeEvent(selected.id);
      setNote(
        result.flipped_claim_ids.length
          ? `Deterministic apply moved ${result.flipped_claim_ids.length} verified claim(s) to needs_review: ${result.flipped_claim_ids
              .map((id) => `#${id}`)
              .join(", ")}. Nothing was verified or published.`
          : "Nothing to flip: the report raised no affected verified claim, or it was already applied.",
      );
      await load();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "the report could not be applied");
    } finally {
      setBusy(null);
    }
  };

  // D-048 addendum: an unordered contradiction has no flip target, so it is
  // closed by a human acknowledgement with a reason — never a conflict row.
  const acknowledge = async () => {
    if (!selected) return;
    setBusy("resolve");
    setError(null);
    setNote(null);
    try {
      const result = await api.resolveChangeEvent(selected.id, resolveReason.trim());
      setNote(
        `Event closed as an acknowledged contradiction: ${result.resolution?.reason ?? "no value preferred"}`,
      );
      setResolveReason("");
      await load();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "the contradiction could not be acknowledged");
    } finally {
      setBusy(null);
    }
  };

  const canInvestigate = selected?.status === "pending_confirmation";
  const canApply =
    Boolean(selected?.impact_report) && (selected?.affected_claim_ids ?? []).length === 0;
  const canAcknowledge =
    selected?.status === "report_ready" &&
    selected?.kind === "cross_document" &&
    selected?.recency?.basis === "none" &&
    (selected?.affected_claim_ids ?? []).length === 0;

  const actionHint = !selected
    ? ""
    : selected.status === "pending_confirmation"
      ? "The pairing was confirmed at upload; running the agent only writes a report."
      : canAcknowledge
        ? "No ordering: acknowledging records the contradiction and closes the event without preferring a value."
        : canApply
        ? "Recommendations only — applying is the deterministic service, and it moves verified claims to needs_review."
        : selected.status === "resolved"
          ? "Every affected claim was decided again, so this event is resolved."
          : selected.status === "report_ready"
            ? "Applied. Re-decide the affected claims in Evidence Intelligence to resolve the event."
            : "The investigation is running.";

  return (
    <main className="min-h-screen bg-slate-950 px-8 py-10 text-slate-100">
      <header className="mx-auto max-w-5xl">
        <p className="text-xs uppercase tracking-widest text-slate-500">Change Impact Center</p>
        <h1 className="mt-1 text-2xl font-semibold">Document revisions and their impact</h1>
        <p className="mt-2 max-w-3xl text-sm text-slate-400">
          A confirmed new version of an already-ingested document opens a change event. The agent
          reads (documents, versions, claims, evidence), writes one report and stops; the report
          recommends only. The second shape is two different documents disagreeing about one field:
          deterministic code orders them, and with no ordering the event is a contradiction closed
          by an acknowledgement with a reason. Change events are read from GET /api/change-events.
        </p>
        <nav className="mt-4 flex flex-wrap gap-3 text-sm">
          <Link className="rounded border border-slate-800 px-3 py-1 hover:border-slate-600" href="/">
            Knowledge Workspace
          </Link>
          <Link className="rounded border border-slate-800 px-3 py-1 hover:border-slate-600" href="/evidence">
            Evidence Intelligence
          </Link>
        </nav>
      </header>

      <div className="mx-auto mt-8 max-w-5xl space-y-6">
        {error ? <ErrorBanner message={error} /> : null}

        <section className="rounded-lg border border-slate-800 p-5">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-lg font-semibold">Change events</h2>
            <span className="flex items-center gap-3">
              <span className="text-xs text-slate-500">
                {anyOpen ? "polling every 2s — an event is open" : "idle · every event is resolved"}
              </span>
              <button
                className="rounded border border-slate-700 px-3 py-1 text-sm text-slate-300"
                onClick={() => void load()}
                type="button"
              >
                Refresh
              </button>
            </span>
          </div>
          {loading ? (
            <p className="mt-2 text-sm text-slate-400">Loading…</p>
          ) : events.length === 0 ? (
            <p className="mt-2 text-sm text-slate-400">
              No change event yet. Upload a revised document and confirm it as a new version of the
              same document to start an investigation.
            </p>
          ) : (
            <ul className="mt-3 space-y-2">
              {events.map((event) => (
                <li key={event.id}>
                  <button
                    className={`w-full rounded border px-3 py-2 text-left text-sm ${
                      event.id === selectedId
                        ? "border-emerald-600/60 bg-slate-900"
                        : "border-slate-800 hover:border-slate-700"
                    }`}
                    onClick={() => setSelectedId(event.id)}
                    type="button"
                  >
                    <span className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{event.document_title ?? `document ${event.document_id}`}</span>
                      <span
                        className={`rounded border px-2 py-0.5 text-xs ${
                          STATUS_STYLES[event.status] ?? "border-slate-600 text-slate-300"
                        }`}
                      >
                        {event.status}
                      </span>
                      <span className="rounded border border-slate-700 px-2 py-0.5 text-xs text-slate-300">
                        {KIND_LABELS[event.kind] ?? event.kind}
                      </span>
                      <span className="text-xs text-slate-500">
                        {event.kind === "cross_document"
                          ? `two documents · detected ${formatTime(event.detected_at)}`
                          : `v${event.old_version_no ?? "—"} → v${
                              event.new_version_no ?? "—"
                            } · detected ${formatTime(event.detected_at)}`}
                      </span>
                    </span>
                    {event.kind === "cross_document" ? (
                      <span className="mt-1 block text-xs text-slate-400">
                        {recencySentence(event)}
                      </span>
                    ) : null}
                  </button>
                </li>
              ))}
            </ul>
          )}
          {selected ? (
            <div className="mt-4 space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={busy !== null || !canInvestigate}
                  onClick={() => void investigate()}
                  className="rounded border border-emerald-600/60 px-3 py-1 text-sm text-emerald-300 disabled:opacity-40"
                >
                  {busy === "investigate" ? "Investigating…" : "Run investigation"}
                </button>
                <button
                  type="button"
                  disabled={busy !== null || !canApply}
                  onClick={() => void applyReport()}
                  className="rounded border border-violet-600/60 px-3 py-1 text-sm text-violet-200 disabled:opacity-40"
                >
                  {busy === "apply" ? "Applying…" : "Apply impact report"}
                </button>
                {canAcknowledge ? (
                  <span className="flex flex-wrap items-center gap-2">
                    <input
                      className="w-72 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-sm"
                      placeholder="Why is this contradiction closed?"
                      value={resolveReason}
                      onChange={(event) => setResolveReason(event.target.value)}
                    />
                    <button
                      type="button"
                      disabled={busy !== null || resolveReason.trim().length === 0}
                      onClick={() => void acknowledge()}
                      className="rounded border border-amber-600/60 px-3 py-1 text-sm text-amber-200 disabled:opacity-40"
                    >
                      {busy === "resolve" ? "Acknowledging…" : "Acknowledge contradiction"}
                    </button>
                  </span>
                ) : null}
                <span className="text-xs text-slate-500">{actionHint}</span>
              </div>
              {note ? (
                <p className="rounded border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-200">
                  {note}
                </p>
              ) : null}
            </div>
          ) : null}
        </section>

        {selected ? (
          <>
            <section className="rounded-lg border border-slate-800 p-5">
              <h2 className="text-lg font-semibold">Investigation trace</h2>
              <p className="mt-1 text-xs text-slate-500">
                Tool call → result, iteration by iteration: what the agent read, made visible.
              </p>
              <div className="mt-3">
                <TraceList event={selected} />
              </div>
            </section>

            <section className="rounded-lg border border-slate-800 p-5">
              <h2 className="text-lg font-semibold">Impact report</h2>
              {selected.impact_report ? (
                <div className="mt-3">
                  <ReportCard report={selected.impact_report} />
                </div>
              ) : (
                <p className="mt-2 text-sm text-slate-400">
                  No report yet — run the investigation above; a report changes nothing until you
                  apply it.
                </p>
              )}
              {selected.affected_claim_ids.length ? (
                <div className="mt-4 flex flex-wrap items-center gap-2 text-xs text-slate-400">
                  <span>Affected claims stamped by the deterministic flip:</span>
                  {selected.affected_claim_ids.map((id) => (
                    <Link
                      key={id}
                      className="rounded border border-violet-500/60 px-2 py-0.5 font-mono text-violet-200"
                      href={`/evidence?claim=${id}`}
                    >
                      #{id}
                    </Link>
                  ))}
                  <Link className="text-emerald-300" href="/evidence">
                    re-decide them in Evidence Intelligence
                  </Link>
                </div>
              ) : null}
              {selected.resolution ? (
                <p className="mt-3 rounded border border-emerald-500/40 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-200">
                  Closed: {selected.resolution.outcome ?? "resolved"} · {" "}
                  {selected.resolution.reason ?? "no value preferred"}
                </p>
              ) : null}
            </section>
          </>
        ) : null}
      </div>
    </main>
  );
}
