"use client";

/**
 * Buyer Passport — the public route (no auth, phone-first, print-friendly).
 *
 * It reads exactly one endpoint, the allow-listed published projection, and
 * renders only what that payload carries: verified values, unit, scope
 * disclosures and gap notes. Evidence passages, claims, agent reports and
 * internal documents are never fetched or shown here (AT-015).
 */

import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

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

function humanize(field: string): string {
  const words = field.replace(/_/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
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

function SourceList({ sources }: { sources: PassportSource[] }) {
  return (
    <ul className="mt-1 space-y-0.5 text-xs text-slate-500">
      {sources.map((source, index) => (
        <li key={`${source.title}-${index}`}>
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
  return (
    <div className="flex flex-col gap-1 border-b border-slate-800 py-2 sm:flex-row sm:items-baseline sm:justify-between">
      <div>
        <p className="text-xs uppercase tracking-wide text-slate-500" data-print="label">
          {humanize(field)}
        </p>
        <p className="text-sm text-slate-100">
          {formatValue(entry.value)}
          {entry.unit ? <span className="ml-1 text-slate-400">{entry.unit}</span> : null}
        </p>
      </div>
      {disclosure || entry.evidence_scope ? (
        <span
          className={`self-start rounded border px-2 py-0.5 text-xs ${
            DISCLOSURE_STYLES[disclosure ?? "unknown"] ?? "border-slate-600 text-slate-300"
          }`}
        >
          {disclosure ?? entry.evidence_scope}
        </span>
      ) : null}
    </div>
  );
}

export default function BuyerPassportPage() {
  const [passport, setPassport] = useState<PublicPassport | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [xray, setXray] = useState(false);

  // Static shell plus one public fetch — never a server-side internal call.
  const params = useParams<{ public_id: string }>();
  const publicId = Array.isArray(params?.public_id) ? params.public_id[0] : params?.public_id;

  useEffect(() => {
    if (!publicId) return;
    let cancelled = false;
    const load = async () => {
      try {
        const response = await fetch(`${API_BASE}/api/passport/${publicId}`, {
          cache: "no-store",
        });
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
  }, [publicId]);

  if (loading) {
    return (
      <main className="min-h-screen bg-slate-950 px-6 py-12 text-slate-300">
        <p className="mx-auto max-w-3xl text-sm">Loading the published passport…</p>
      </main>
    );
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
          {passport.status_disclosures.length ? (
            <p className="mt-3 flex flex-wrap gap-2">
              {passport.status_disclosures.map((disclosure) => (
                <span
                  key={disclosure}
                  className="rounded border border-amber-500/60 px-2 py-0.5 text-xs text-amber-300"
                >
                  {disclosure}
                </span>
              ))}
            </p>
          ) : null}
        </section>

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
                      {xray && fieldSources.length ? <SourceList sources={fieldSources} /> : null}
                      {xray && entry.calculated ? (
                        <p className="pb-2 text-xs text-slate-600">
                          estimated — calculated deterministically from verified values
                        </p>
                      ) : null}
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
            {xray ? "Hide source & gap X-Ray" : "Show source & gap X-Ray"}
          </button>
          {xray ? (
            <div className="mt-3 space-y-2 text-sm text-slate-400">
              <p>
                Each value is published with its disclosure class (verified / supplier-declared /
                estimated) and, above, the document name, type and page/sheet reference it came
                from. Passages are never published: the X-Ray names the source, not the text. A
                field that is known but not verified is listed as under review rather than
                published.
              </p>
              {passport.gap_disclosures.length ? (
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
          This passport is an immutable published snapshot. It carries verified values only — no
          evidence passages, internal notes or agent output. Regulated determinations (origin,
          tariff classification, duty) are not made here.
        </footer>
      </div>
    </main>
  );
}
