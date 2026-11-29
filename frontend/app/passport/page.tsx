"use client";

/**
 * Buyer Passport — the public route (no auth, phone-first, print-friendly).
 *
 * It reads exactly one endpoint, the allow-listed published projection, and
 * renders only what that payload carries: verified values, unit, scope
 * disclosures and gap notes. Evidence passages, claims, agent reports and
 * internal documents are never fetched or shown here (AT-015).
 */

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { passportQrUrl, type PassportField, type PassportSource, type PublicPassport } from "@/lib/api";
import { downloadPassportQr } from "@/lib/qr";

const API_BASE = (
  process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000"
).replace(/\/$/, "");

const BLOCK_TITLES: Record<string, string> = {
  identity: "Identity",
  materials: "Materials",
  origin: "Origin & manufacturing",
  sustainability: "Sustainability",
};

const DISCLOSURE_STYLES: Record<string, string> = {
  verified: "border-emerald-600/60 text-emerald-300",
  "supplier-declared": "border-amber-500/60 text-amber-300",
  estimated: "border-sky-500/60 text-sky-300",
  unknown: "border-slate-600 text-slate-300",
};

/**
 * One vocabulary, one form: `<class> · <what makes it that class>`.
 *
 * The same helper builds the chip beside a value, the summary at the top of the
 * passport and the printed key, so the page cannot drift into two names for the
 * same thing (specs/frontend-specification.md, docs/decisions-log.md D-039).
 */
type Disclosure = { className: string; label: string };

function disclosureFor(
  disclosure: string | null | undefined,
  scope: string | null | undefined,
): Disclosure {
  if (disclosure === "estimated") {
    return { className: DISCLOSURE_STYLES.estimated, label: "Estimated" };
  }
  if (
    disclosure === "supplier-declared" ||
    scope === "supplier_typical" ||
    scope === "supplier_lot"
  ) {
    return {
      className: DISCLOSURE_STYLES["supplier-declared"],
      label: scope === "supplier_lot" ? "Supplier-declared · lot" : "Supplier-declared · typical",
    };
  }
  if (disclosure === "verified" || scope === "product_level") {
    return { className: DISCLOSURE_STYLES.verified, label: "Verified" };
  }
  return { className: DISCLOSURE_STYLES.unknown, label: "Under review" };
}

const DISCLOSURE_KEY: (Disclosure & { meaning: string })[] = [
  {
    className: DISCLOSURE_STYLES.verified,
    label: "Verified",
    meaning:
      "Stated for this product in the manufacturer's own documents, then approved by a person.",
  },
  {
    className: DISCLOSURE_STYLES["supplier-declared"],
    label: "Supplier-declared · typical",
    meaning:
      "The supplier's own figure for the grade they produce. It describes their material, not this finished product.",
  },
  {
    className: DISCLOSURE_STYLES["supplier-declared"],
    label: "Supplier-declared · lot",
    meaning:
      "The supplier's own figure for one batch of material. It describes that batch, not every part made from it.",
  },
  {
    className: DISCLOSURE_STYLES.estimated,
    label: "Estimated",
    meaning:
      "Worked out by a fixed formula from verified values (carbon per part = carbon per kg × mass), not measured.",
  },
  {
    className: DISCLOSURE_STYLES.unknown,
    label: "Under review",
    meaning:
      "The corpus knows this field but this snapshot does not publish it — no approved value yet.",
  },
];

/**
 * The payload's own status list, in the same words as the field chips. It is
 * used only for a notice the fields cannot carry (a certification still in
 * progress), so the summary and the chips can never disagree.
 */
const STATUS_DISCLOSURES: Record<string, Disclosure> = {
  "supplier-typical value": {
    className: DISCLOSURE_STYLES["supplier-declared"],
    label: "Supplier-declared · typical",
  },
  "supplier-lot value": {
    className: DISCLOSURE_STYLES["supplier-declared"],
    label: "Supplier-declared · lot",
  },
  "estimated (calculated)": {
    className: DISCLOSURE_STYLES.estimated,
    label: "Estimated",
  },
  // A certification in progress is a status note, not a class of evidence.
  "ISO 9001 — in progress": {
    className: DISCLOSURE_STYLES.unknown,
    label: "ISO 9001 in progress",
  },
};

/** Everything this snapshot discloses beyond plain product-level facts. */
function disclosureSummary(passport: PublicPassport): Disclosure[] {
  const entries: Disclosure[] = [];
  const seen = new Set<string>();
  const add = (entry: Disclosure) => {
    if (entry.label === "Verified" || seen.has(entry.label)) return;
    seen.add(entry.label);
    entries.push(entry);
  };
  for (const block of Object.values(passport.blocks)) {
    for (const [field, value] of Object.entries(block.fields)) {
      add(disclosureFor(passport.disclosure_classes[field], value.evidence_scope));
    }
  }
  for (const status of passport.status_disclosures) {
    add(STATUS_DISCLOSURES[status] ?? { className: DISCLOSURE_STYLES.unknown, label: status });
  }
  return entries;
}

/** Acronyms keep their capitals: `hs_code` prints "HS code", not "Hs code". */
const ACRONYMS: Record<string, string> = { hs: "HS" };

function humanize(field: string): string {
  return field
    .replace(/_/g, " ")
    .split(" ")
    .map((word, index) =>
      index === 0
        ? (ACRONYMS[word] ?? word.charAt(0).toUpperCase() + word.slice(1))
        : word,
    )
    .join(" ");
}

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

function formatTime(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toLocaleString();
}

/**
 * The key to the labels, printed with the passport so a reader who receives it
 * on paper can tell a product-level fact from a supplier figure from a
 * calculated estimate without asking anyone.
 */
function DisclosureKey() {
  return (
    <section className="rounded-lg border border-slate-800 p-5">
      <h2 className="text-sm font-semibold">How to read the labels</h2>
      <p className="mt-1 text-xs text-slate-500">
        Each published value carries one label. They answer one question: how strong is the
        evidence behind the number?
      </p>
      {/*
       * Two columns from `sm` up with a fixed label column, so every meaning
       * starts at the same x — on paper the key is a table, not a ragged list.
       */}
      <dl className="mt-3 space-y-2 sm:space-y-2">
        {DISCLOSURE_KEY.map((entry) => (
          <div
            key={entry.label}
            className="flex flex-col gap-1 sm:grid sm:grid-cols-[15rem_minmax(0,1fr)] sm:items-baseline sm:gap-3"
          >
            <dt className="sm:pr-1">
              <span className={`inline-block rounded border px-2 py-0.5 text-xs ${entry.className}`}>
                {entry.label}
              </span>
            </dt>
            <dd className="text-xs text-slate-400">{entry.meaning}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

/**
 * The published source line for one field: document name, type and position.
 *
 * It sits under the value it supports, always visible, so a chip is never a bare
 * claim: the reader can see where the number came from without hunting for a
 * toggle. It names the source; it never carries its text.
 */
function SourceList({ sources }: { sources: PassportSource[] }) {
  return (
    <ul className="mt-1 space-y-0.5 text-xs text-slate-500" data-print="label">
      {sources.map((source, index) => (
        <li key={`${source.title}-${index}`} className="break-words">
          <span className="text-slate-600">source · </span>
          {source.host ? `${source.title} · ${source.host}` : source.title}
          <span className="text-slate-600">
            {source.doc_type ? ` · ${source.doc_type}` : ""}
            {source.refs.length ? ` · ${source.refs.join(" · ")}` : ""}
          </span>
        </li>
      ))}
    </ul>
  );
}

function FieldRow({ field, entry, disclosure }: { field: string; entry: PassportField; disclosure: string | null }) {
  const chip = disclosureFor(disclosure, entry.evidence_scope);
  return (
    <div className="flex flex-col gap-1 border-b border-slate-800 py-2 sm:flex-row sm:items-baseline sm:justify-between sm:gap-4">
      <div className="min-w-0">
        <p className="text-xs uppercase tracking-wide text-slate-500" data-print="label">
          {humanize(field)}
        </p>
        <p className="break-words text-sm text-slate-100">
          {formatValue(entry.value)}
          {entry.unit ? <span className="ml-1 text-slate-400">{entry.unit}</span> : null}
        </p>
      </div>
      {disclosure || entry.evidence_scope ? (
        <span
          className={`self-start shrink-0 whitespace-nowrap rounded border px-2 py-0.5 text-xs ${chip.className}`}
        >
          {chip.label}
        </span>
      ) : null}
    </div>
  );
}

/**
 * The public id from the address bar, in either form the passport is reached.
 *
 * Internal links and local development use `?public_id=<id>`. A QR code, a
 * printed passport and the projection's own `qr_target` use `/passport/<id>`,
 * and the CloudFront Function rewrites that only for the *origin* request — so
 * when a scanned code hydrates this shell the browser's own URL still has the
 * path form and no query string at all (D-070). Reading the query alone left
 * every scanned code on the loading state forever.
 */
function publicIdFromLocation(queryId: string | null): string | undefined {
  if (queryId) return queryId;
  if (typeof window === "undefined") return undefined;
  // The query is read from the address bar too: `useSearchParams` can still be
  // empty on the first client effect, and the id must not be called missing
  // merely because hydration has not caught up.
  const fromQuery = new URLSearchParams(window.location.search).get("public_id");
  if (fromQuery) return fromQuery;
  const match = window.location.pathname.match(/^\/passport\/([^/]+)\/?$/);
  if (!match) return undefined;
  let segment = match[1];
  try {
    segment = decodeURIComponent(segment);
  } catch {
    // A malformed escape is not an id; the request answers 404 for it.
  }
  // The static export's own file name is the shell, not a passport id.
  if (!segment || segment === "index.html" || segment === "index") return undefined;
  return segment;
}

function LoadingState() {
  return (
    <main className="min-h-screen bg-slate-950 px-6 py-12 text-slate-300">
      <p className="mx-auto max-w-3xl text-sm">Loading the published passport…</p>
    </main>
  );
}

function BuyerPassport() {
  const [passport, setPassport] = useState<PublicPassport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [xray, setXray] = useState(false);

  // Static shell plus one public fetch — never a server-side internal call.
  //
  // A static export cannot emit one page per id, so the same shell is reached as
  // `/passport/?public_id=<id>` (internal links) and as `/passport/<id>` (QR
  // codes, printed passports, `qr_target`); the id is resolved from both.
  const searchParams = useSearchParams();
  const queryId = searchParams.get("public_id");

  useEffect(() => {
    const publicId = publicIdFromLocation(queryId);
    if (!publicId) {
      // A bare shell is a broken link, not something to wait on: the loading
      // state must never outlive a request that will not be made.
      setError("This passport link is not published, or was never issued.");
      setLoading(false);
      return;
    }
    let cancelled = false;
    const load = async () => {
      try {
        const response = await fetch(
          `${API_BASE}/api/passport/${encodeURIComponent(publicId)}`,
          { cache: "no-store" },
        );
        if (cancelled) return;
        if (response.status === 404) {
          setError("This passport link is not published, or was never issued.");
          return;
        }
        if (!response.ok) {
          setError(`The passport could not be loaded (${response.status}).`);
          return;
        }
        setPassport((await response.json()) as PublicPassport);
      } catch {
        if (!cancelled) setError("The passport service is unreachable right now.");
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, [queryId]);

  if (loading) {
    return <LoadingState />;
  }

  if (error || !passport) {
    return (
      <main className="min-h-screen bg-slate-950 px-6 py-12 text-slate-300">
        <div className="mx-auto max-w-3xl">
          <h1 className="text-xl font-semibold text-slate-100">Digital Product Passport</h1>
          <p className="mt-3 rounded border border-amber-500/50 bg-amber-500/10 px-3 py-2 text-sm text-amber-200">
            {error ?? "This passport could not be found."}
          </p>
        </div>
      </main>
    );
  }

  const disclosures = disclosureSummary(passport);
  // Under-review fields, grouped under the same four cards as the values:
  // sustainability's open fields belong with sustainability, not in one run.
  const underReviewGroups = Object.entries(passport.blocks)
    .map(([block, counts]) => ({ block, fields: counts.under_review ?? [] }))
    .filter((group) => group.fields.length > 0);

  return (
    <main className="passport-print min-h-screen bg-slate-950 px-6 py-10 text-slate-100">
      <div className="mx-auto max-w-3xl space-y-6">
        <header>
          <p className="text-xs uppercase tracking-widest text-slate-500">
            Digital Product Passport · version {passport.version}
          </p>
          <h1 className="mt-1 text-2xl font-semibold">{passport.product.name}</h1>
          <p className="mt-1 text-sm text-slate-400">
            {passport.product.part_number}
            {passport.product.customer_part_number
              ? ` · customer part ${passport.product.customer_part_number}`
              : ""}
          </p>
          <p className="mt-1 text-sm text-slate-400">
            {passport.manufacturer?.name ?? "Manufacturer not disclosed"}
            {passport.manufacturer?.legal_address ? ` · ${passport.manufacturer.legal_address}` : ""}
          </p>
          <p className="mt-1 text-xs text-slate-500">Published {formatTime(passport.published_at)}</p>
        </header>

        <section className="rounded-lg border border-slate-800 p-5">
          <div className="flex items-baseline justify-between">
            <h2 className="text-sm font-semibold">Passport completeness</h2>
            <span className="text-sm text-slate-300">{passport.completeness_pct}%</span>
          </div>
          <div className="mt-2 h-1.5 rounded bg-slate-800" data-print="bar-track">
            <div
              className="h-1.5 rounded bg-emerald-500"
              data-print="bar-fill"
              style={{ width: `${Math.min(100, passport.completeness_pct)}%` }}
            />
          </div>
          <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
            {Object.entries(passport.blocks).map(([block, counts]) => (
              <div key={block} className="rounded border border-slate-800 p-2">
                <p className="text-xs text-slate-500" data-print="label">
                  {BLOCK_TITLES[block] ?? block}
                </p>
                <p className="text-sm text-slate-200">
                  {counts.verified}/{counts.total}
                </p>
              </div>
            ))}
          </div>
          {disclosures.length ? (
            <div className="mt-4 border-t border-slate-800 pt-3">
              <p
                className="text-xs uppercase tracking-wide text-slate-500"
                data-print="label"
              >
                Disclosures
              </p>
              <ul className="mt-2 flex flex-wrap gap-2">
                {disclosures.map((entry) => (
                  <li
                    key={entry.label}
                    className={`rounded border px-2 py-0.5 text-xs ${entry.className}`}
                  >
                    {entry.label}
                  </li>
                ))}
              </ul>
              <p className="mt-2 text-xs text-slate-500">
                The same labels appear beside each value — the key below explains them.
              </p>
            </div>
          ) : null}
        </section>

        <DisclosureKey />

        {Object.entries(passport.blocks).map(([block, counts]) => (
          <section key={block} className="rounded-lg border border-slate-800 p-5">
            <h2 className="text-sm font-semibold">{BLOCK_TITLES[block] ?? block}</h2>
            <div className="mt-2">
              {Object.entries(counts.fields).length ? (
                Object.entries(counts.fields).map(([field, entry]) => {
                  const fieldSources = passport.sources?.[field] ?? [];
                  return (
                    <div key={field}>
                      <FieldRow
                        disclosure={passport.disclosure_classes[field] ?? null}
                        entry={entry}
                        field={field}
                      />
                      {fieldSources.length ? <SourceList sources={fieldSources} /> : null}
                    </div>
                  );
                })
              ) : (
                <p className="py-2 text-sm text-slate-500">
                  No verified value published for this block yet.
                </p>
              )}
            </div>
          </section>
        ))}

        {/*
         * Closed, this section is only its toggle, so it does not print at all:
         * an empty box on paper. Open, the explanation and the under-review list
         * print, which is the part a reader can use.
         */}
        <section
          className="rounded-lg border border-slate-800 p-5"
          data-print={xray ? undefined : "interactive"}
        >
          <button
            className="rounded border border-slate-700 px-3 py-1 text-sm text-slate-200"
            data-print="interactive"
            onClick={() => setXray((value) => !value)}
            type="button"
          >
            {xray ? "Hide under-review fields" : "Show under-review fields"}
          </button>
          {xray ? (
            <div className="mt-3 space-y-2 text-sm text-slate-400">
              <p>
                Every published value names its source directly beneath it: the document, its type
                and the page — or the sheet, row and column — the value came from. Passages are
                never published: the passport names the source, not the text. This list is the
                other side of the ledger: fields the corpus already knows but this snapshot does
                not publish, so they read as under review rather than as a value.
              </p>
              {underReviewGroups.length ? (
                <div className="grid gap-2 sm:grid-cols-2">
                  {underReviewGroups.map(({ block, fields }) => (
                    <div key={block} className="rounded border border-slate-800 p-2">
                      <p
                        className="text-xs uppercase tracking-wide text-slate-500"
                        data-print="label"
                      >
                        {BLOCK_TITLES[block] ?? block}
                      </p>
                      <ul className="mt-1 list-inside list-disc text-xs">
                        {fields.map((field) => (
                          <li key={field}>{humanize(field)}</li>
                        ))}
                      </ul>
                    </div>
                  ))}
                </div>
              ) : passport.gap_disclosures.length ? (
                // Older snapshots carry only the flat strings; keep them
                // readable rather than showing an empty panel.
                <ul className="list-inside list-disc text-xs">
                  {passport.gap_disclosures.map((entry) => (
                    <li key={entry}>{entry}</li>
                  ))}
                </ul>
              ) : (
                <p className="text-xs">No field is currently under review.</p>
              )}
            </div>
          ) : null}
        </section>

        {/*
         * The page is printed and handed on, so the QR travels with it. It is
         * the same public endpoint the operator UI saves: no new data, and the
         * encoded target is the stable public_id, not this version's URL.
         */}
        <section className="rounded-lg border border-slate-800 p-5 print:border-slate-400">
          <h2 className="text-sm font-semibold">Scan or hand this on</h2>
          <div className="mt-3 flex flex-wrap items-center gap-4">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              alt={`QR code for this passport (${passport.public_id})`}
              className="h-32 w-32 rounded bg-white p-1"
              data-print="qr-plate"
              height={128}
              src={passportQrUrl(passport.public_id)}
              width={128}
            />
            <div className="space-y-1 text-xs text-slate-400">
              <p>
                This code always opens the latest published version of this passport, so a printed
                copy does not freeze it at the version it was printed from.
              </p>
              {passport.qr_target ? (
                <p className="break-all font-mono text-slate-300">{passport.qr_target}</p>
              ) : null}
              <button
                className="mt-1 rounded border border-slate-700 px-3 py-1 text-slate-200 print:hidden"
                data-print="interactive"
                onClick={() => void downloadPassportQr(passport.public_id)}
                type="button"
              >
                Download QR PNG
              </button>
            </div>
          </div>
        </section>

        <footer className="pb-6 text-xs text-slate-500">
          This passport is an immutable published snapshot. It carries approved values only — no
          evidence passages, internal notes or agent output. Regulated determinations (origin,
          tariff classification, duty) are not made here.
        </footer>
      </div>
    </main>
  );
}

/**
 * `useSearchParams` needs a Suspense boundary above it, otherwise the export
 * has nothing to render while the query string is unavailable at build time.
 */
export default function BuyerPassportPage() {
  return (
    <Suspense fallback={<LoadingState />}>
      <BuyerPassport />
    </Suspense>
  );
}
