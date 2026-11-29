"use client";

import Link from "next/link";
import {
  Fragment,
  type FormEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import {
  api,
  passportQrUrl,
  type AskResponse,
  type Claim,
  type DashboardSummary,
  type DocumentRow,
  type DocumentVersionRow,
  type ProductSummary,
  type UploadMatch,
} from "@/lib/api";
import { Navigation } from "@/components/Navigation";
import { RequireSession } from "@/components/RequireSession";
import { activeProductId, setActiveProductId } from "@/lib/product";
import { downloadPassportQr } from "@/lib/qr";
import { useActiveProductId } from "@/lib/use-product";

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
          <Link className="block text-emerald-300" href={`/passport?public_id=${publicId}`}>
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

/**
 * The version's detail drawer: metadata plus the claims that cite it.
 *
 * It reads the claims list once (lazily, on first open) and filters by
 * ``source_document_version_id``, so every chip opens the claim detail on
 * /evidence where its cited passage is shown.
 */
function DocumentDetail({
  version,
  claims,
  error,
}: {
  version: DocumentVersionRow;
  claims: Claim[] | null;
  error: string | null;
}) {
  const related = (claims ?? []).filter(
    (claim) => claim.source_document_version_id === version.id,
  );
  return (
    <tr className="bg-slate-900/40">
      <td className="border-b border-slate-900 px-3 py-3 text-xs text-slate-400" colSpan={4}>
        <p className="font-mono text-slate-500">
          version #{version.id} · v{version.version_no} · {version.page_count ?? "—"} page(s) ·{" "}
          {version.mime_type ?? "unknown type"} · stored as {version.storage_key}
        </p>
        {version.ingest_error ? (
          <p className="mt-1 text-rose-300">ingest error: {version.ingest_error}</p>
        ) : null}
        {error ? <p className="mt-1 text-rose-300">{error}</p> : null}
        {claims === null && !error ? (
          <p className="mt-1">Loading the claims derived from this version…</p>
        ) : null}
        {claims !== null && related.length === 0 ? (
          <p className="mt-1">No claim was extracted from this version.</p>
        ) : null}
        {related.length ? (
          <>
            <p className="mt-1">
              {related.length} claim{related.length === 1 ? "" : "s"} derived from this version —
              open one to read its cited passage:
            </p>
            <div className="mt-1 flex flex-wrap gap-1">
              {related.map((claim) => (
                <Link
                  key={claim.id}
                  className="rounded border border-sky-700/60 px-1.5 py-0.5 text-sky-300"
                  href={`/evidence?claim=${claim.id}`}
                >
                  #{claim.id} · {claim.field_key} · {claim.status}
                </Link>
              ))}
            </div>
          </>
        ) : null}
      </td>
    </tr>
  );
}

function ProcessingStrip({
  documents,
  openVersionId,
  onToggleVersion,
  claims,
  claimsError,
}: {
  documents: DocumentRow[];
  openVersionId: number | null;
  onToggleVersion: (versionId: number) => void;
  claims: Claim[] | null;
  claimsError: string | null;
}) {
  if (!documents.length) {
    return (
      <p className="text-sm text-slate-400">
        No documents yet. Upload one above to watch it move through parsing, extraction and evidence
        linking.
      </p>
    );
  }
  return (
    <table className="w-full border-collapse text-sm">
      <thead>
        <tr className="text-left text-xs uppercase tracking-wide text-slate-500">
          <th className="border-b border-slate-800 py-2 pr-3">Document</th>
          <th className="border-b border-slate-800 py-2 pr-3">Type</th>
          <th className="border-b border-slate-800 py-2 pr-3">Ingest status</th>
          <th className="border-b border-slate-800 py-2">SHA-256</th>
        </tr>
      </thead>
      <tbody>
        {documents.flatMap((document) =>
          document.versions.map((version) => {
            const open = openVersionId === version.id;
            return (
              <Fragment key={`${document.id}-${version.id}`}>
                <tr className="align-top">
                  <td className="border-b border-slate-900 py-2 pr-3">
                    <button
                      className="text-left underline decoration-slate-700 hover:text-emerald-300"
                      onClick={() => onToggleVersion(version.id)}
                      type="button"
                    >
                      {open ? "▾" : "▸"} {document.title}
                    </button>
                    {document.parked_reason ? (
                      <span className="ml-2 text-xs text-amber-300">
                        excluded · {document.parked_reason}
                      </span>
                    ) : null}
                  </td>
                  <td className="border-b border-slate-900 py-2 pr-3 text-slate-400">
                    {document.doc_type ?? "unclassified"}
                  </td>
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
                {open ? (
                  <DocumentDetail claims={claims} error={claimsError} version={version} />
                ) : null}
              </Fragment>
            );
          }),
        )}
      </tbody>
    </table>
  );
}

/**
 * Upload panel (brief §10). All three server answers are shown as they are:
 * identical bytes are skipped, a matching title asks the human to confirm the
 * version pairing, and only a confirmed upload stores a new immutable version.
 */
function UploadPanel({
  productId,
  onUploaded,
}: {
  productId: number;
  onUploaded: () => Promise<void>;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  const [matches, setMatches] = useState<UploadMatch[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const send = async (target: File, sameLogicalDocumentId?: number) => {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      const result = await api.uploadDocument(target, {
        productId,
        sameLogicalDocumentId,
        confirmAsNewVersion: sameLogicalDocumentId !== undefined,
      });
      if ("result" in result) {
        if (result.result === "already_ingested") {
          setMatches(null);
          setPendingFile(null);
          setMessage("Already ingested — these exact bytes (same SHA-256) are stored once.");
        } else {
          setMatches(result.matched_documents);
          setPendingFile(target);
          setMessage(
            "A document with this title already exists. Nothing is merged until you confirm which document this is a new version of.",
          );
        }
      } else {
        setMatches(null);
        setPendingFile(null);
        setFile(null);
        if (inputRef.current) inputRef.current.value = "";
        setMessage(
          `Queued document #${result.document_id} · version ${result.version_no}` +
            (result.change_event_id
              ? ` · change event #${result.change_event_id} opened for investigation`
              : ""),
        );
      }
      await onUploaded();
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "the upload failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="rounded-lg border border-slate-800 p-5">
      <h2 className="text-lg font-semibold">Upload a document</h2>
      <p className="mt-1 max-w-2xl text-xs text-slate-500">
        Every file becomes an immutable version (SHA-256 recomputed on ingest, bytes stored privately).
        A filename that matches an existing document asks you to confirm the pairing first — nothing
        is merged silently. A privacy deny-listed file is parked before parsing and stays visible
        with its reason.
      </p>
      <div
        className="mt-3 flex flex-wrap items-center gap-2"
        onDragOver={(event) => event.preventDefault()}
        onDrop={(event) => {
          event.preventDefault();
          const dropped = event.dataTransfer.files?.[0];
          if (!dropped) return;
          setFile(dropped);
          setMatches(null);
          setMessage(null);
          setError(null);
        }}
      >
        <input
          ref={inputRef}
          className="min-w-0 flex-1 rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-200 file:mr-3 file:rounded file:border-0 file:bg-slate-800 file:px-2 file:py-1 file:text-slate-200"
          onChange={(event) => {
            setFile(event.target.files?.[0] ?? null);
            setMatches(null);
            setMessage(null);
            setError(null);
          }}
          type="file"
        />
        <button
          className="rounded border border-emerald-600/60 px-4 py-2 text-sm text-emerald-300 disabled:opacity-40"
          disabled={!file || busy}
          onClick={() => (file ? void send(file) : undefined)}
          type="button"
        >
          {busy ? "Uploading…" : "Upload"}
        </button>
      </div>
      <p className="mt-1 text-xs text-slate-500">
        {file ? `Selected: ${file.name}` : "Choose a file, or drop one on this panel."}
      </p>
      {message ? (
        <p className="mt-3 rounded border border-sky-500/40 bg-sky-500/10 px-3 py-2 text-sm text-sky-200">
          {message}
        </p>
      ) : null}
      {error ? (
        <div className="mt-3">
          <ErrorBanner message={error} />
        </div>
      ) : null}
      {matches?.length ? (
        <div className="mt-3 rounded border border-amber-500/40 bg-amber-500/10 p-3">
          <p className="text-sm text-amber-200">
            These documents already use that title. Confirm the version pairing, or cancel and
            rename the file:
          </p>
          <div className="mt-2 flex flex-wrap gap-2">
            {matches.map((match) => (
              <button
                key={match.document_id}
                className="rounded border border-amber-500/60 px-3 py-1 text-xs text-amber-100 disabled:opacity-40"
                disabled={busy || !pendingFile}
                onClick={() =>
                  pendingFile ? void send(pendingFile, match.document_id) : undefined
                }
                type="button"
              >
                New version of {match.title}
                {match.versions.length
                  ? ` (latest v${match.versions[match.versions.length - 1].version_no})`
                  : ""}
              </button>
            ))}
            <button
              className="rounded border border-slate-600 px-3 py-1 text-xs text-slate-300"
              disabled={busy}
              onClick={() => {
                setMatches(null);
                setPendingFile(null);
                setMessage(null);
                setFile(null);
                if (inputRef.current) inputRef.current.value = "";
              }}
              type="button"
            >
              Cancel
            </button>
          </div>
        </div>
      ) : null}
    </section>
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
                  href={`/evidence?evidence=${evidenceId}`}
                >
                  evidence #{evidenceId}
                </Link>
              ))}
            </p>
          ) : null}
          {response.evidence.length ? (
            <ol className="space-y-2 text-xs text-slate-400">
              {response.evidence.slice(0, 6).map((unit) => (
                <li key={unit.evidence_id}>
                  <Link
                    className="block rounded border border-slate-800 p-2 hover:border-slate-600"
                    href={`/evidence?evidence=${unit.evidence_id}`}
                  >
                    <p className="font-mono text-slate-500">
                      #{unit.evidence_id} · document {unit.document_id} v{unit.version_no}
                      {response.citations.includes(unit.evidence_id) ? " · cited" : ""}
                    </p>
                    <p className="mt-1 text-slate-300">{unit.preview}</p>
                  </Link>
                </li>
              ))}
            </ol>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

function Workspace() {
  const productId = useActiveProductId();
  const [dashboard, setDashboard] = useState<DashboardSummary | null>(null);
  const [documents, setDocuments] = useState<DocumentRow[]>([]);
  const [claims, setClaims] = useState<Claim[] | null>(null);
  const [claimsError, setClaimsError] = useState<string | null>(null);
  const [openVersionId, setOpenVersionId] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const wasPending = useRef(false);

  const product: ProductSummary | null =
    dashboard?.products.find((entry) => entry.id === productId) ??
    dashboard?.products[0] ??
    null;
  // A tenant with no product is a real state, not a slow load: nothing below
  // can be uploaded, reviewed or published until one exists.
  const emptyTenant = dashboard !== null && dashboard.products.length === 0;

  const refreshDocuments = useCallback(async () => {
    try {
      setDocuments((await api.documents()).documents);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "documents could not be listed");
    }
  }, []);

  const refreshDashboard = useCallback(async () => {
    try {
      setDashboard(await api.dashboard());
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : "the dashboard could not be loaded");
    }
  }, []);

  useEffect(() => {
    void refreshDashboard();
    void refreshDocuments();
  }, [refreshDashboard, refreshDocuments]);

  // The dashboard's product list is the source of the choice. A stored id that
  // is not this tenant's (another session, or a deleted product) falls back to
  // the tenant's first product rather than querying a foreign 404.
  useEffect(() => {
    if (!dashboard?.products.length) return;
    if (!dashboard.products.some((entry) => entry.id === activeProductId())) {
      setActiveProductId(dashboard.products[0].id);
    }
  }, [dashboard]);

  // The claims of a version are read once, on the first drawer opened.
  const toggleVersion = useCallback(
    async (versionId: number) => {
      setOpenVersionId((current) => (current === versionId ? null : versionId));
      if (claims !== null) return;
      try {
        setClaims((await api.claims()).claims);
      } catch (exc) {
        setClaimsError(
          exc instanceof Error ? exc.message : "the claims for this version could not be loaded",
        );
      }
    },
    [claims],
  );

  const afterUpload = useCallback(async () => {
    await refreshDocuments();
    await refreshDashboard();
  }, [refreshDocuments, refreshDashboard]);

  const pending = useMemo(
    () =>
      documents.some((document) =>
        document.versions.some((version) => !TERMINAL_INGEST.has(version.ingest_status)),
      ),
    [documents],
  );

  // The strip and the numbers above it must move together: the dashboard carries
  // completeness, the publish-gate chip and the provider line, so it is read on
  // the same cadence — and once more when the queue drains, because the tick that
  // observes the last terminal status fetched the dashboard before it flipped.
  useEffect(() => {
    if (!pending) {
      if (wasPending.current) {
        wasPending.current = false;
        void refreshDocuments();
        void refreshDashboard();
      }
      return;
    }
    wasPending.current = true;
    const timer = setInterval(() => {
      void refreshDocuments();
      void refreshDashboard();
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [pending, refreshDocuments, refreshDashboard]);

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
            source; approvals and publication are human actions. Product id {productId}.
          </p>
        </div>
        <Navigation current="workspace" publicId={product?.public_id ?? null} />
        {dashboard && dashboard.products.length > 1 ? (
          <label className="flex items-center gap-2 text-xs text-slate-400">
            Product
            <select
              className="rounded border border-slate-700 bg-slate-900 px-2 py-1 text-slate-100"
              value={product?.id ?? ""}
              onChange={(event) => setActiveProductId(Number(event.target.value))}
            >
              {dashboard.products.map((entry) => (
                <option key={entry.id} value={entry.id}>
                  {entry.part_number} — {entry.name}
                </option>
              ))}
            </select>
          </label>
        ) : null}
      </header>

      <div className="mx-auto mt-8 max-w-5xl space-y-6">
        {error ? <ErrorBanner message={error} /> : null}
        {emptyTenant ? (
          <section className="rounded-lg border border-amber-500/50 bg-amber-500/10 p-5">
            <h2 className="text-lg font-semibold text-amber-100">
              This manufacturer has no product yet
            </h2>
            <p className="mt-1 max-w-3xl text-sm text-amber-100/80">
              A product is what documents, claims and a passport hang from, so there is nothing to
              show until this tenant has one. Create its first product (part number, name and the
              manufacturer it belongs to) and reload this page.
            </p>
          </section>
        ) : (
          <ProductCard product={product} />
        )}
        {product?.public_id ? <PassportQrCard publicId={product.public_id} /> : null}

        {emptyTenant ? null : <UploadPanel productId={productId} onUploaded={afterUpload} />}

        {emptyTenant ? null : (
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
            <ProcessingStrip
              claims={claims}
              claimsError={claimsError}
              documents={documents}
              onToggleVersion={(versionId) => void toggleVersion(versionId)}
              openVersionId={openVersionId}
            />
          </div>
        </section>
        )}

        {emptyTenant ? null : <AskBox />}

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

export default function Home() {
  return (
    <RequireSession>
      <Workspace />
    </RequireSession>
  );
}
