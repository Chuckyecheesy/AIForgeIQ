"use client";

import { useCallback, useEffect, useState } from "react";

import { Navigation } from "@/components/Navigation";
import { RequireSession } from "@/components/RequireSession";
import { useActiveProductId } from "@/lib/use-product";
import {
  api,
  type ResearchFailure,
  type ResearchListing,
  type ResearchResult,
  type ResearchSource,
} from "@/lib/api";

const STATUS_STYLES: Record<string, string> = {
  ok: "border-emerald-500/60 text-emerald-300",
  no_results: "border-slate-600 text-slate-300",
  provider_off: "border-amber-500/60 text-amber-300",
  provider_error: "border-rose-500/60 text-rose-200",
};

const STATUS_NOTES: Record<string, string> = {
  ok: "Sources acquired and stored as evidence.",
  no_results: "The backend answered, but had nothing for this query.",
  provider_off: "Web research is switched off (WEB_RESEARCH_PROFILE=off). No page was fetched.",
  provider_error: "The backend failed. Nothing was invented in its place.",
};

function shortHash(hash: string): string {
  return hash.length > 16 ? `${hash.slice(0, 16)}…` : hash;
}

/**
 * Display-only title fallback. Some backends return a PDF's title with a broken
 * charset (observed: an EU factsheet whose title arrived as mojibake). The
 * stored title stays exactly as received — provenance is never rewritten — but
 * the card shows the host instead of unreadable characters.
 */
function displayTitle(source: ResearchSource): string {
  const title = (source.title ?? "").trim();
  if (!title) return source.host;
  const legible = title.match(/[\w\s\p{L}\p{N}.,:;/&()'"’\-–—]/gu)?.length ?? 0;
  return legible / title.length < 0.8 ? source.host : title;
}

function ErrorBanner({ message }: { message: string }) {
  return (
    <p className="rounded-md border border-rose-500/50 bg-rose-500/10 px-3 py-2 text-sm text-rose-200">
      {message}
    </p>
  );
}

function SourceCard({
  source,
  fields,
  scopes,
  productId,
}: {
  source: ResearchSource;
  fields: string[];
  scopes: string[];
  productId: number;
}) {
  const [field, setField] = useState("");
  const [value, setValue] = useState("");
  const [scope, setScope] = useState("unknown");
  const [evidenceId, setEvidenceId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [claimError, setClaimError] = useState<string | null>(null);

  const createClaim = async () => {
    if (!field) {
      setClaimError("Choose the field this source supports.");
      return;
    }
    if (evidenceId === null) {
      setClaimError(
        "Choose the passage you read — the claim cites that evidence unit, not the first chunk.",
      );
      return;
    }
    if (!value.trim()) {
      setClaimError("Enter the value you read in the source.");
      return;
    }
    setBusy(true);
    setClaimError(null);
    setNote(null);
    try {
      const claim = await api.createResearchClaim(evidenceId, {
        field_key: field,
        value: value.trim(),
        evidence_scope: scope,
        product_id: productId,
        actor: "operator",
      });
      const unit = source.evidence_units.find((entry) => entry.id === evidenceId);
      setNote(
        `Claim #${claim.id} created (${claim.status}) citing evidence #${evidenceId}${
          unit?.chunk !== null && unit?.chunk !== undefined ? ` (chunk ${unit.chunk + 1})` : ""
        } — approve it in Evidence Intelligence.`,
      );
      setValue("");
      setEvidenceId(null);
    } catch (exc) {
      setClaimError(exc instanceof Error ? exc.message : "could not create the claim");
    } finally {
      setBusy(false);
    }
  };

  return (
    <article className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <a
          href={source.url}
          target="_blank"
          rel="noreferrer"
          className="font-medium text-sky-300 underline decoration-sky-800 hover:text-sky-200"
        >
          {displayTitle(source)}
        </a>
        <span className="flex items-center gap-2 text-xs">
          <span className="rounded-full border border-slate-700 px-2 py-0.5 uppercase tracking-wide text-slate-300">
            {source.provider}
          </span>
          {source.reused ? (
            <span className="rounded-full border border-violet-500/60 px-2 py-0.5 text-violet-300">
              reused
            </span>
          ) : null}
        </span>
      </header>
      <p className="mt-1 break-all text-xs text-slate-500">{source.url}</p>
      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 text-xs text-slate-400 sm:grid-cols-3">
        <div>
          <dt className="text-slate-500">Retrieved</dt>
          <dd>{source.retrieved_at}</dd>
        </div>
        <div>
          <dt className="text-slate-500">Host</dt>
          <dd>{source.host}</dd>
        </div>
        <div>
          <dt className="text-slate-500">Content</dt>
          <dd>
            {source.content_source} · {source.content_format}
          </dd>
        </div>
        <div>
          <dt className="text-slate-500">Evidence units</dt>
          <dd>{source.unit_count}</dd>
        </div>
        <div>
          <dt className="text-slate-500">Document / version</dt>
          <dd>
            #{source.document_id} / #{source.version_id}
          </dd>
        </div>
        <div>
          <dt className="text-slate-500">Content SHA-256</dt>
          <dd className="font-mono" title={source.sha256}>
            {shortHash(source.sha256)}
          </dd>
        </div>
      </dl>
      <form
        className="mt-3 grid grid-cols-1 items-end gap-2 border-t border-slate-800 pt-3 sm:grid-cols-4"
        onSubmit={(event) => {
          event.preventDefault();
          void createClaim();
        }}
      >
        <label className="text-xs text-slate-400 sm:col-span-4">
          Passage you read ({source.unit_count} evidence unit
          {source.unit_count === 1 ? "" : "s"} in this page — the claim cites the one you pick)
          <select
            value={evidenceId === null ? "" : String(evidenceId)}
            onChange={(event) =>
              setEvidenceId(event.target.value ? Number(event.target.value) : null)
            }
            className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100"
          >
            <option value="">choose the passage you are relying on…</option>
            {source.evidence_units.map((unit) => (
              <option key={unit.id} value={unit.id}>
                {`#${unit.id}${unit.chunk !== null ? ` · chunk ${unit.chunk + 1}` : ""} — ${unit.snippet}`}
              </option>
            ))}
          </select>
        </label>
        <label className="text-xs text-slate-400">
          Field
          <select
            value={field}
            onChange={(event) => setField(event.target.value)}
            className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100"
          >
            <option value="">choose…</option>
            {fields.map((fieldKey) => (
              <option key={fieldKey} value={fieldKey}>
                {fieldKey}
              </option>
            ))}
          </select>
        </label>
        <label className="text-xs text-slate-400">
          Value read in the source
          <input
            value={value}
            onChange={(event) => setValue(event.target.value)}
            placeholder="exact value you are citing"
            className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100 placeholder:text-slate-600"
          />
        </label>
        <label className="text-xs text-slate-400">
          Scope
          <select
            value={scope}
            onChange={(event) => setScope(event.target.value)}
            className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100"
          >
            {scopes.map((entry) => (
              <option key={entry} value={entry}>
                {entry}
              </option>
            ))}
          </select>
        </label>
        <button
          type="submit"
          disabled={busy}
          className="rounded border border-emerald-600/60 px-3 py-1 text-xs text-emerald-300 disabled:opacity-40"
        >
          {busy ? "Creating…" : "Create claim from this evidence"}
        </button>
      </form>
      <p className="mt-2 text-xs text-slate-500">
        The claim is created as <span className="text-slate-300">needs_review</span> and cites the
        evidence unit you selected — not the page as a whole; approval stays a human decision, and a
        passport block cannot be published on external research alone.
      </p>
      {claimError ? (
        <p className="mt-1 text-xs text-rose-300">{claimError}</p>
      ) : null}
      {note ? (
        <p className="mt-1 text-xs text-emerald-300">
          {note}{" "}
          <a href="/evidence" className="underline decoration-emerald-700">
            Open /evidence
          </a>
        </p>
      ) : null}
    </article>
  );
}

function FailureList({ failures }: { failures: ResearchFailure[] }) {
  return (
    <ul className="mt-3 space-y-1 text-xs text-amber-300">
      {failures.map((failure, index) => (
        <li key={`${failure.url ?? "run"}-${index}`}>
          {failure.url ?? "run"} — {failure.error}
          {failure.kind ? ` (${failure.kind})` : ""}
        </li>
      ))}
    </ul>
  );
}

function ResearchWorkspace() {
  const productId = useActiveProductId();
  const [listing, setListing] = useState<ResearchListing | null>(null);
  const [query, setQuery] = useState("");
  const [topic, setTopic] = useState("other");
  const [provider, setProvider] = useState("");
  const [maxResults, setMaxResults] = useState(5);
  const [result, setResult] = useState<ResearchResult | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const next = await api.research();
      setListing(next);
      setProvider((current) => current || next.provider || "auto");
      setError(null);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "could not load research runs");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const run = async () => {
    if (!query.trim()) {
      setError("Enter a research query first.");
      return;
    }
    setRunning(true);
    setError(null);
    setResult(null);
    try {
      const response = await api.runResearch({
        query: query.trim(),
        product_id: productId,
        topic,
        max_results: maxResults,
        provider: activeProvider,
      });
      setResult(response);
      await load();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "research run failed");
    } finally {
      setRunning(false);
    }
  };

  const backends = listing?.backends?.length ? listing.backends : ["auto"];
  const topics = listing?.topics ?? ["origin", "tariff", "environmental", "dpp", "other"];
  const fields = listing?.fields ?? [];
  const scopes = listing?.scopes ?? ["unknown"];
  const offline = listing?.profile === "off";
  // A configured default can become unpinnable (e.g. its key was removed), so
  // the selector always falls back to a backend the server actually offers.
  const activeProvider = backends.includes(provider) ? provider : backends[0];
  const statusStyle = result
    ? STATUS_STYLES[result.result] ?? "border-slate-600 text-slate-300"
    : "";

  return (
    <main className="min-h-screen bg-slate-950 px-8 py-12 text-slate-100">
      <header className="max-w-4xl">
        <p className="text-sm uppercase tracking-widest text-slate-400">
          AIForgeIQ — External Research
        </p>
        <h1 className="mt-2 text-3xl font-semibold">Web Research</h1>
        <p className="mt-2 max-w-3xl text-sm text-slate-400">
          Queries the live web through Nimbleway WebRouter and stores each page as evidence with
          its URL, retrieval timestamp, content hash and char offsets for product {productId}.
          Research never creates or approves a claim on its own — cite the source you trust from its card; the claim lands as needs_review and approval stays your decision.
        </p>
        <p className="mt-2 text-xs text-slate-500">
          Profile <span className="text-slate-300">{listing?.profile ?? "…"}</span> · default
          backend <span className="text-slate-300">{listing?.provider ?? "…"}</span>
          {offline ? " · research is off, so no page will be fetched" : ""}
        </p>
        <div className="mt-4">
          <Navigation current="research" />
        </div>
      </header>

      {error ? (
        <div className="mt-6 max-w-4xl">
          <ErrorBanner message={error} />
        </div>
      ) : null}

      <section className="mt-8 max-w-4xl rounded-lg border border-slate-800 bg-slate-900/60 p-4">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <label className="sm:col-span-2 text-sm text-slate-300">
            Query
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="e.g. EU CBAM embedded emissions aluminium importer obligations"
              className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-600"
            />
          </label>
          <label className="text-sm text-slate-300">
            Topic
            <select
              value={topic}
              onChange={(event) => setTopic(event.target.value)}
              className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              {topics.map((entry) => (
                <option key={entry} value={entry}>
                  {entry}
                </option>
              ))}
            </select>
          </label>
          <label className="text-sm text-slate-300">
            Backend
            <select
              value={activeProvider}
              onChange={(event) => setProvider(event.target.value)}
              className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              {backends.map((entry) => (
                <option key={entry} value={entry}>
                  {entry === "auto" ? "auto (WebRouter order)" : entry}
                </option>
              ))}
            </select>
            <span className="mt-1 block text-xs text-slate-500">
              A pinned backend is recorded as the run&apos;s provider; auto may rotate.
            </span>
          </label>
          <label className="text-sm text-slate-300">
            Max results
            <input
              type="number"
              min={1}
              max={20}
              value={maxResults}
              onChange={(event) => setMaxResults(Number(event.target.value))}
              className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </label>
          <div className="flex items-end">
            <button
              type="button"
              disabled={running}
              onClick={() => void run()}
              className="rounded border border-emerald-600/60 px-4 py-2 text-sm text-emerald-300 disabled:opacity-40"
            >
              {running ? "Researching…" : "Run research"}
            </button>
          </div>
        </div>
      </section>

      {result ? (
        <section className="mt-8 max-w-4xl">
          <div className="flex flex-wrap items-center gap-3">
            <span
              className={`rounded-full border px-2 py-0.5 text-xs uppercase tracking-wide ${statusStyle}`}
            >
              {result.result}
            </span>
            <span className="text-sm text-slate-300">
              answered by <span className="font-medium">{result.provider}</span>
              {result.requested_provider && result.requested_provider !== result.provider
                ? ` (requested ${result.requested_provider})`
                : ""}
            </span>
            <span className="text-xs text-slate-500">run #{result.research_run_id}</span>
            <span className="text-xs text-slate-500">{result.retrieved_at}</span>
          </div>
          <p className="mt-1 text-sm text-slate-400">{STATUS_NOTES[result.result]}</p>
          {result.error ? (
            <p className="mt-2 text-sm text-rose-300">{result.error}</p>
          ) : null}

          {result.sources.length > 0 ? (
            <>
              <p className="mt-4 text-xs text-slate-500">
                {result.sources.length} source(s) · {result.created_documents ?? 0} new document(s)
                · {result.reused_documents ?? 0} reused (identical content already ingested)
              </p>
              <div className="mt-3 space-y-3">
                {result.sources.map((source) => (
                  <SourceCard
                    key={`${source.version_id}-${source.url}`}
                    source={source}
                    fields={fields}
                    scopes={scopes}
                    productId={productId}
                  />
                ))}
              </div>
            </>
          ) : null}

          {result.failures && result.failures.length > 0 ? (
            <div className="mt-4">
              <p className="text-sm text-slate-300">Fetch failures (reported, not hidden)</p>
              <FailureList failures={result.failures} />
            </div>
          ) : null}

          {result.skipped && result.skipped.length > 0 ? (
            <ul className="mt-4 space-y-1 text-xs text-slate-500">
              {result.skipped.map((entry) => (
                <li key={entry.url}>
                  skipped {entry.url} — {entry.reason}
                </li>
              ))}
            </ul>
          ) : null}
        </section>
      ) : null}

      <section className="mt-10 max-w-4xl">
        <div className="flex items-center justify-between">
          <h2 className="text-xl font-semibold">Recent runs</h2>
          <button
            type="button"
            onClick={() => void load()}
            className="rounded border border-slate-700 px-3 py-1 text-sm text-slate-300"
          >
            Refresh
          </button>
        </div>
        {listing && listing.runs.length > 0 ? (
          <div className="mt-4 overflow-x-auto rounded-lg border border-slate-800">
            <table className="w-full min-w-[44rem] text-left text-sm">
              <thead className="bg-slate-900/80 text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="px-3 py-2">Run</th>
                  <th className="px-3 py-2">Query</th>
                  <th className="px-3 py-2">Topic</th>
                  <th className="px-3 py-2">Status</th>
                  <th className="px-3 py-2">Provider</th>
                  <th className="px-3 py-2">Sources</th>
                  <th className="px-3 py-2">When</th>
                </tr>
              </thead>
              <tbody>
                {listing.runs.map((runRecord) => (
                  <tr key={runRecord.id} className="border-t border-slate-800">
                    <td className="px-3 py-2 text-xs text-slate-500">#{runRecord.id}</td>
                    <td className="px-3 py-2">{runRecord.query}</td>
                    <td className="px-3 py-2 text-xs text-slate-400">{runRecord.topic}</td>
                    <td className="px-3 py-2">
                      <span
                        className={`rounded-full border px-2 py-0.5 text-xs uppercase tracking-wide ${
                          STATUS_STYLES[runRecord.status ?? ""] ??
                          "border-slate-600 text-slate-300"
                        }`}
                      >
                        {runRecord.status}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-xs text-slate-400">
                      {runRecord.provider}
                      {runRecord.requested_provider &&
                      runRecord.requested_provider !== runRecord.provider
                        ? ` (requested ${runRecord.requested_provider})`
                        : ""}
                    </td>
                    <td className="px-3 py-2 text-xs text-slate-400">
                      {runRecord.result_count ?? 0} ({runRecord.created_documents ?? 0} new)
                    </td>
                    <td className="px-3 py-2 text-xs text-slate-500">
                      {runRecord.created_at ?? "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="mt-4 rounded-lg border border-slate-800 bg-slate-900/60 p-4 text-sm text-slate-400">
            No research runs yet. Sources acquired here appear in the document list and in Standard
            RAG search (`doc_type=web_research`); they never become claims on their own.
          </p>
        )}
      </section>
    </main>
  );
}

export default function ResearchPage() {
  return (
    <RequireSession>
      <ResearchWorkspace />
    </RequireSession>
  );
}
