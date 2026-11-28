"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { api, type ChangeEvent, type ChangeEventIteration, type ImpactReport } from "@/lib/api";

const STATUS_STYLES: Record<string, string> = {
  pending_confirmation: "border-amber-500/60 text-amber-300",
  investigating: "border-sky-500/60 text-sky-300",
  report_ready: "border-violet-500/60 text-violet-300",
  resolved: "border-emerald-500/60 text-emerald-300",
};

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
        No agent run yet. The investigation starts once the operator confirms the version pairing.
      </p>
    );
  }
  return (
    <div className="space-y-2">
      <p className="text-xs text-slate-500">
        run #{event.agent_run.id} · {event.agent_run.iterations_used ?? 0} iteration(s) · outcome{" "}
        {event.agent_run.outcome ?? "—"} · {event.agent_run.llm_profile ?? "—"}/{event.agent_run.jev_profile ?? "—"}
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

  useEffect(() => {
    api
      .changeEvents()
      .then((body) => {
        setEvents(body.change_events);
        setSelectedId((current) => current ?? body.change_events[0]?.id ?? null);
      })
      .catch((exc) => setError(exc instanceof Error ? exc.message : "change events could not be loaded"))
      .finally(() => setLoading(false));
  }, []);

  const selected = useMemo(
    () => events.find((event) => event.id === selectedId) ?? null,
    [events, selectedId],
  );

  return (
    <main className="min-h-screen bg-slate-950 px-8 py-10 text-slate-100">
      <header className="mx-auto max-w-5xl">
        <p className="text-xs uppercase tracking-widest text-slate-500">Change Impact Center</p>
        <h1 className="mt-1 text-2xl font-semibold">Document revisions and their impact</h1>
        <p className="mt-2 max-w-3xl text-sm text-slate-400">
          A confirmed new version of an already-ingested document opens a change event. The agent
          reads (documents, versions, claims, evidence), writes one report and stops; the report
          recommends only. Change events are read from GET /api/change-events.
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
          <h2 className="text-lg font-semibold">Change events</h2>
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
                      <span className="text-xs text-slate-500">
                        v{event.old_version_no ?? "—"} → v{event.new_version_no ?? "—"} · detected{" "}
                        {formatTime(event.detected_at)}
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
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
                  No report is persisted for this event yet.
                </p>
              )}
              {selected.affected_claim_ids.length ? (
                <p className="mt-4 text-xs text-slate-400">
                  Affected claims stamped by the deterministic flip:{" "}
                  {selected.affected_claim_ids.join(", ")} ·{" "}
                  <Link className="text-emerald-300" href="/evidence">
                    re-decide them in Evidence Intelligence
                  </Link>
                </p>
              ) : null}
            </section>
          </>
        ) : null}
      </div>
    </main>
  );
}
