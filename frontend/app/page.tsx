"use client";

import Link from "next/link";
import { type FormEvent, useCallback, useEffect, useMemo, useState } from "react";

import {
  api,
  passportQrUrl,
  PRODUCT_ID,
  type AskResponse,
  type DashboardSummary,
  type DocumentRow,
  type ProductSummary,
} from "@/lib/api";
import { downloadPassportQr } from "@/lib/qr";

/** Polling cadence for the processing strip (stop on every-terminal status). */
const POLL_MS = 2000;

const TERMINAL_INGEST = new Set(["complete", "failed", "unparseable", "parked"]);

const INGEST_STYLES: Record<string, string> = {
  queued: "border-slate-600 text-slate-300",
  parsing: "border-sky-500/60 text-sky-300",
  extracting: "border-sky-500/60 text-sky-300",
  linking: "border-violet-500/60 text-violet-300",
  complete: "border-emerald-500/60 text-emerald-300",
  failed: "border-rose-500/60 text-rose-200",
  unparseable: "border-amber-500/60 text-amber-300",
  parked: "border-amber-500/60 text-amber-300",
  privacy_blocked: "border-rose-500/60 text-rose-200",
};

function formatTime(value: string | null): string {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}

function ErrorBanner({ message }: { message: string }) {
  return (
    <p className="rounded-md border border-rose-500/50 bg-rose-500/10 px-3 py-2 text-sm text-rose-200">
      {message}
    </p>
  );
}

function Navigation({ publicId }: { publicId: string | null }) {
  return (
    <nav className="flex flex-wrap gap-3 text-sm">
      <span className="rounded border border-slate-700 px-3 py-1 text-slate-200">
        Knowledge Workspace
      </span>
      <Link className="rounded border border-slate-800 px-3 py-1 hover:border-slate-600" href="/evidence">
        Evidence Intelligence
      </Link>
      <Link className="rounded border border-slate-800 px-3 py-1 hover:border-slate-600" href="/change">
        Change Impact Center
      </Link>
      <Link className="rounded border border-slate-800 px-3 py-1 hover:border-slate-600" href="/research">
        External Research
      </Link>
      {publicId ? (
        <Link
          className="rounded border border-emerald-700/60 px-3 py-1 text-emerald-300 hover:border-emerald-500"
          href={`/passport/${publicId}`}
        >
          Buyer Passport
        </Link>
      ) : null}
    </nav>
  );
}

function ProductCard({ product }: { product: ProductSummary | null }) {
  if (!product) {
    return <p className="text-sm text-slate-400">Loading the product summary…</p>;
  }
  const gate = product.publish_gate;
  return (
    <section className="rounded-lg border border-slate-800 p-5">
      <p className="text-xs uppercase tracking-widest text-slate-500">
        Product · {product.part_number}
        {product.customer_part_number ? ` / ${product.customer_part_number}` : ""}
      </p>
      <h2 className="mt-1 text-xl font-semibold">{product.name}</h2>
      <p className="mt-1 text-sm text-slate-400">
        {product.verified_fields} of {product.total_fields} fields verified ·{" "}
        {product.completeness_pct}% complete · {product.open_conflicts} open conflict(s)
      </p>
      <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
        {Object.entries(product.blocks).map(([block, counts]) => (
          <div key={block} className="rounded border border-slate-800 p-3">
            <p className="text-xs uppercase tracking-wide text-slate-500">{block}</p>
            <p className="mt-1 text-sm text-slate-200">
              {counts.verified}/{counts.total}
            </p>
            <div className="mt-2 h-1 rounded bg-slate-800">
              <div
                className="h-1 rounded bg-emerald-500"
                style={{
                  width: `${counts.total ? Math.round((counts.verified / counts.total) * 100) : 0}%`,
                }}
              />
            </div>
          </div>
        ))}
      </div>
      <p className="mt-4 text-sm">
        <span
          className={`rounded border px-2 py-1 text-xs ${
            gate.ready
              ? "border-emerald-500/60 text-emerald-300"
              : "border-amber-500/60 text-amber-300"
          }`}
        >
          {gate.ready ? "would publish" : `would block publish · ${gate.blocking_blocks.join(", ")}`}
        </span>
      </p>
      {product.gaps.length ? (
        <p className="mt-2 text-xs text-slate-500">Gaps (never a value): {product.gaps.join(", ")}</p>
      ) : null}
    </section>
  );
}

/**
 * The published passport's QR (spec: "QR visible in operator UI (downloadable
 * PNG) — buyer page is the QR target"). It only exists once a version is
 * published, so the card is absent until then.
 */
function PassportQrCard({ publicId }: { publicId: string }) {
  const qrUrl = passportQrUrl(publicId);

  return (
    <section className="rounded-lg border border-slate-800 p-5">
      <h2 className="text-lg font-semibold">Published passport · QR</h2>
      <p className="mt-1 max-w-2xl text-xs text-slate-500">
        The QR encodes <span className="font-mono">/passport/{publicId}</span>, always the latest
        published snapshot. The <span className="font-mono">public_id</span> is stable across
        versions, so a code printed today still resolves after a re-publish.
      </p>
      <div className="mt-4 flex flex-wrap items-center gap-5">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          alt={`QR code for the public passport ${publicId}`}
          className="h-40 w-40 rounded border border-slate-800 bg-white p-2"
          height={160}
          src={qrUrl}
          width={160}
        />
        <div className="space-y-2 text-sm">
          <Link className="block text-emerald-300" href={`/passport/${publicId}`}>
            Open the buyer passport
          </Link>
          <button
            className="block text-left text-slate-300 underline"
            onClick={() => void downloadPassportQr(publicId)}
            type="button"
          >
            Download QR PNG
          </button>
          <p className="text-xs text-slate-500">
            The buyer page carries the same code, so a printed copy can be handed on and still
            opens the latest published version.
          </p>
        </div>
      </div>
    </section>
  );
}

function ProviderLine({ dashboard }: { dashboard: DashboardSummary | null }) {
  if (!dashboard) return null;
  const { provider_status: status } = dashboard;
  return (
    <div className="mt-3 space-y-1 text-xs">
      <p className="text-slate-500">
        Active providers · llm: <span className="text-slate-300">{status.llm}</span> · judge:{" "}
        <span className="text-slate-300">{status.judge}</span> · {dashboard.processing.pending_versions}{" "}
        version(s) in flight
      </p>
      {(status.warnings ?? []).map((warning) => (
        <p
          key={warning}
          className="rounded border border-amber-500/50 bg-amber-500/10 px-2 py-1 text-amber-200"
        >
          {warning}
        </p>
      ))}
    </div>
  );
}

function ProcessingStrip({ documents }: { documents: DocumentRow[] }) {
  if (!documents.length) {
    return (
      <p className="text-sm text-slate-400">
        No documents yet. Upload a document through the API to watch it move through parsing,
        extraction and evidence linking.
      </p>
    );
  }
  return (
    <table className="w-full border-collapse text-sm">
      <thead>
        <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
          <th className="border-b border-slate-800 py-2 pr-3">Document</th>
          <th className="border-b border-slate-800 py-2 pr-3">Type</th>
          <th className="border-b border-slate-800 py-2 pr-3">Version</th>
          <th className="border-b border-slate-800 py-2 pr-3">Ingest status</th>
          <th className="border-b border-slate-800 py-2">SHA-256</th>
        </tr>
      </thead>
      <tbody>
        {documents.flatMap((document) =>
          document.versions.map((version) => (
            <tr key={`${document.id}-${version.id}`} className="align-top">
              <td className="border-b border-slate-900 py-2 pr-3">
                {document.title}
                {document.parked_reason ? (
                  <span className="ml-2 text-xs text-amber-300">
                    excluded · {document.parked_reason}
                  </span>
                ) : null}
              </td>
              <td className="border-b border-slate-900 py-2 pr-3 text-slate-400">
                {document.doc_type ?? "unclassified"}
              </td>
              <td className="border-b border-slate-900 py-2 pr-3">v{version.version_no}</td>
              <td className="border-b border-slate-900 py-2 pr-3">
                <span
                  className={`rounded border px-2 py-0.5 text-xs ${
                    INGEST_STYLES[version.ingest_status] ?? "border-slate-600 text-slate-300"
                  }`}
                >
                  {version.ingest_status}
                </span>
                {version.ingest_error ? (
                  <p className="mt-1 text-xs text-rose-300">{version.ingest_error}</p>
                ) : null}
              </td>
              <td className="border-b border-slate-900 py-2 font-mono text-xs text-slate-500">
                {version.sha256.slice(0, 12)}… · {formatTime(version.uploaded_at)}
              </td>
            </tr>
          )),
        )}
      </tbody>
    </table>
  );
}

function AskBox() {
  const [question, setQuestion] = useState("");
  const [response, setResponse] = useState<AskResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const trimmed = question.trim();
    if (!trimmed || busy) return;
    setBusy(true);
    setError(null);
    try {
      setResponse(await api.ask(trimmed));
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "the question could not be answered");
      setResponse(null);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="rounded-lg border border-slate-800 p-5">
      <h2 className="text-lg font-semibold">Ask the corpus</h2>
      <p className="mt-1 text-xs text-slate-500">
        Internal operator surface (POST /api/ask): Standard RAG retrieval, then a grounded answer
        that may only cite evidence units selected for it. Approval stays human.
      </p>
      <form className="mt-3 flex flex-wrap gap-2" onSubmit={submit}>
        <input
          className="min-w-0 flex-1 rounded border border-slate-700 bg-slate-900 px-3 py-2 text-sm outline-none focus:border-emerald-600"
          onChange={(event) => setQuestion(event.target.value)}
          placeholder="What recycled content does the supplier declare?"
          value={question}
        />
        <button
          className="rounded border border-emerald-600/60 px-4 py-2 text-sm text-emerald-300 disabled:opacity-40"
          disabled={busy || !question.trim()}
          type="submit"
        >
          {busy ? "Reading…" : "Ask"}
        </button>
      </form>
      {error ? (
        <div className="mt-3">
          <ErrorBanner message={error} />
        </div>
      ) : null}
      {response ? (
        <div className="mt-4 space-y-3">
          {response.result === "ok" && response.answer ? (
            <p className="whitespace-pre-wrap text-sm text-slate-100">{response.answer}</p>
          ) : response.result === "provider_off" ? (
            <p className="text-sm text-amber-200">
              No prose answer — the generative provider is off (provider_off, LLM_PROFILE=off). This
              is the search-parity view: the passages below are what the corpus says.
            </p>
          ) : (
            <p className="text-sm text-slate-300">Nothing in the indexed corpus answers that yet.</p>
          )}
          {response.stripped_citations.length ? (
            <p className="text-xs text-rose-300">
              Removed {response.stripped_citations.length} citation(s) that named evidence outside
              the selected context: {response.stripped_citations.join(", ")}. No fabricated citation
              is shown.
            </p>
          ) : null}
          <p className="text-xs text-slate-500">
            provider: {response.provider_status.llm} · judge: {response.provider_status.judge}
          </p>
          {response.citations.length ? (
            <p className="flex flex-wrap items-center gap-2 text-xs">
              <span className="text-slate-500">Citations:</span>
              {response.citations.map((evidenceId) => (
                <Link
                  key={evidenceId}
                  className="rounded border border-sky-600/60 px-2 py-0.5 text-sky-300"
                  href="/evidence"
                >
                  evidence #{evidenceId}
                </Link>
              ))}
            </p>
          ) : null}
          {response.evidence.length ? (
            <ol className="space-y-2 text-xs text-slate-400">
              {response.evidence.slice(0, 6).map((unit) => (
                <li key={unit.evidence_id} className="rounded border border-slate-800 p-2">
                  <p className="font-mono text-slate-500">
                    #{unit.evidence_id} · document {unit.document_id} v{unit.version_no}
                    {response.citations.includes(unit.evidence_id) ? " · cited" : ""}
                  </p>
                  <p className="mt-1 text-slate-300">{unit.preview}</p>
                </li>
              ))}
            </ol>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

export default function Home() {
  const [dashboard, setDashboard] = useState<DashboardSummary | null>(null);
  const [documents, setDocuments] = useState<DocumentRow[]>([]);
  const [error, setError] = useState<string | null>(null);

  const product: ProductSummary | null =
    dashboard?.products.find((entry) => entry.id === PRODUCT_ID) ??
    dashboard?.products[0] ??
    null;

  const refreshDocuments = useCallback(async () => {
    try {
      setDocuments((await api.documents()).documents);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "documents could not be listed");
    }
  }, []);

  useEffect(() => {
    api
      .dashboard()
      .then(setDashboard)
      .catch((exc) =>
        setError(exc instanceof Error ? exc.message : "the dashboard could not be loaded"),
      );
    void refreshDocuments();
  }, [refreshDocuments]);

  const pending = useMemo(
    () =>
      documents.some((document) =>
        document.versions.some((version) => !TERMINAL_INGEST.has(version.ingest_status)),
      ),
    [documents],
  );

  useEffect(() => {
    if (!pending) return;
    const timer = setInterval(() => void refreshDocuments(), POLL_MS);
    return () => clearInterval(timer);
  }, [pending, refreshDocuments]);

  return (
    <main className="min-h-screen bg-slate-950 px-8 py-10 text-slate-100">
      <header className="mx-auto max-w-5xl space-y-4">
        <div>
          <p className="text-xs uppercase tracking-widest text-slate-500">
            AIForgeIQ · V0 operator workspace
          </p>
          <h1 className="mt-1 text-2xl font-semibold">
            Avonbrook Precision Works (Example) Inc. — AMB-230
          </h1>
          <p className="mt-2 max-w-3xl text-sm text-slate-400">
            Evidence-backed Digital Product Passport. Every claim below traces to a versioned
            source; approvals and publication are human actions. Product id {PRODUCT_ID}.
          </p>
        </div>
        <Navigation publicId={product?.public_id ?? null} />
      </header>

      <div className="mx-auto mt-8 max-w-5xl space-y-6">
        {error ? <ErrorBanner message={error} /> : null}
        <ProductCard product={product} />
        {product?.public_id ? <PassportQrCard publicId={product.public_id} /> : null}

        <section className="rounded-lg border border-slate-800 p-5">
          <div className="flex items-baseline justify-between">
            <h2 className="text-lg font-semibold">Processing activity</h2>
            <span className="text-xs text-slate-500">
              {pending ? "polling every 2s — work in progress" : "idle · every version is terminal"}
            </span>
          </div>
          <p className="mt-1 text-xs text-slate-500">
            queued → parsing → extracting → linking → complete | failed | unparseable | parked. A
            parked document stays visible with its reason; nothing disappears silently.
          </p>
          <ProviderLine dashboard={dashboard} />
          <div className="mt-4 overflow-x-auto">
            <ProcessingStrip documents={documents} />
          </div>
        </section>

        <AskBox />

        <section className="rounded-lg border border-slate-800 p-5 text-sm text-slate-400">
          <h2 className="text-lg font-semibold text-slate-100">Next</h2>
          <p className="mt-1">
            Review claims and resolve conflicts in <Link className="text-emerald-300" href="/evidence">Evidence Intelligence</Link>,
            investigate a confirmed document revision in the <Link className="text-emerald-300" href="/change">Change Impact Center</Link>,
            and read the buyer-facing projection at{" "}
            <span className="font-mono text-slate-300">/passport/&lt;public_id&gt;</span> once the operator publishes.
          </p>
        </section>
      </div>
    </main>
  );
}
