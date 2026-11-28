import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync } from "node:fs";
import path from "node:path";

import { request, type APIRequestContext } from "@playwright/test";

const API = process.env.E2E_API_BASE ?? "http://127.0.0.1:8100";
const REPO_ROOT = path.resolve(__dirname, "../..");
const FIXTURES = path.resolve(__dirname, ".data/fixtures");
const TERMINAL = new Set(["complete", "failed", "unparseable", "parked"]);

type ApiClaim = { id: number; field_key: string; status: string; value: unknown };

/** Playwright may start the webServer before or after this hook. */
async function waitForBackend(ctx: APIRequestContext): Promise<void> {
  for (let attempt = 0; attempt < 120; attempt += 1) {
    try {
      const response = await ctx.get(`${API}/api/health`);
      if (response.ok()) return;
    } catch {
      // not listening yet
    }
    await new Promise((resolve) => setTimeout(resolve, 1000));
  }
  throw new Error(`backend did not become healthy at ${API}`);
}

function makeFixtures(): void {
  mkdirSync(FIXTURES, { recursive: true });
  const script = [
    "from pathlib import Path",
    "from tests.fixtures.make_fixtures import make_product_spec_sheet_pdf, make_draft_dpp_xlsx",
    `target = Path(${JSON.stringify(FIXTURES)})`,
    "make_product_spec_sheet_pdf(target)",
    "make_draft_dpp_xlsx(target)",
  ].join("\n");
  execFileSync("uv", ["run", "--project", "backend", "python", "-c", script], {
    cwd: REPO_ROOT,
    stdio: "inherit",
  });
}

async function upload(ctx: APIRequestContext, filename: string): Promise<number> {
  const response = await ctx.post(`${API}/api/documents/upload`, {
    multipart: {
      product_id: "1",
      file: {
        name: filename,
        mimeType: filename.endsWith(".pdf")
          ? "application/pdf"
          : "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        buffer: readFileSync(path.join(FIXTURES, filename)),
      },
    },
  });
  if (!response.ok()) {
    throw new Error(`upload of ${filename} failed: ${response.status()} ${await response.text()}`);
  }
  const body = await response.json();
  return Number(body.version_id);
}

/** Ingest the two documents and wait until every version is terminal. */
async function ingest(ctx: APIRequestContext, versionIds: number[]): Promise<void> {
  const response = await ctx.post(`${API}/api/products/1/process`);
  if (!response.ok()) {
    throw new Error(`process failed: ${response.status()} ${await response.text()}`);
  }
  const deadline = Date.now() + 120_000;
  const pending = new Set(versionIds);
  while (pending.size && Date.now() < deadline) {
    const documents = await (await ctx.get(`${API}/api/documents`)).json();
    const status = new Map<number, string>(
      documents.documents.flatMap(
        (document: { versions: { id: number; ingest_status: string }[] }) =>
          document.versions.map(
            (version) => [version.id, version.ingest_status] as [number, string],
          ),
      ),
    );
    for (const id of [...pending]) {
      if (TERMINAL.has(status.get(id) ?? "")) pending.delete(id);
    }
    if (pending.size) await new Promise((resolve) => setTimeout(resolve, 300));
  }
  if (pending.size) throw new Error(`ingestion never finished: ${[...pending].join(", ")}`);

  // The Evidence page is only meaningful once the conflicting mass claims exist.
  const claimsDeadline = Date.now() + 60_000;
  while (Date.now() < claimsDeadline) {
    const claims = await (await ctx.get(`${API}/api/products/1/claims`)).json();
    const masses = (claims.claims as { field_key: string }[]).filter(
      (claim) => claim.field_key === "net_mass_kg",
    );
    if (masses.length >= 2) return;
    await new Promise((resolve) => setTimeout(resolve, 300));
  }
  throw new Error("the two net_mass_kg claims never appeared");
}

async function claims(ctx: APIRequestContext): Promise<ApiClaim[]> {
  const body = await (await ctx.get(`${API}/api/products/1/claims`)).json();
  return body.claims as ApiClaim[];
}

async function approve(ctx: APIRequestContext, claimId: number): Promise<void> {
  const response = await ctx.post(`${API}/api/claims/${claimId}/approve`, {
    data: { actor: "operator" },
  });
  if (!response.ok()) {
    throw new Error(`approve ${claimId} failed: ${response.status()} ${await response.text()}`);
  }
}

async function manualClaim(
  ctx: APIRequestContext,
  fieldKey: string,
  value: string,
): Promise<number> {
  const response = await ctx.post(`${API}/api/claims`, {
    data: {
      product_id: 1,
      field_key: fieldKey,
      value,
      evidence_scope: "product_level",
    },
  });
  if (!response.ok()) {
    throw new Error(
      `manual claim ${fieldKey} failed: ${response.status()} ${await response.text()}`,
    );
  }
  return Number((await response.json()).id);
}

/**
 * Verify one claim per block and publish, so the buyer page has a snapshot.
 *
 * Identity and materials come from the ingested spec sheet; origin and
 * sustainability have no supporting fixture, so they are operator assertions
 * (uncited, which the publish gate allows). The competing 1.24 kg draft claim
 * stays unapproved, so it can never reach the public projection.
 */
async function publishPassport(ctx: APIRequestContext): Promise<void> {
  const ensure = async (fieldKey: string, fallbackValue?: string) => {
    const current = await claims(ctx);
    const existing = current.find((claim) => claim.field_key === fieldKey);
    const id = existing?.id ?? (await manualClaim(ctx, fieldKey, fallbackValue as string));
    if (existing?.status !== "verified") await approve(ctx, id);
  };

  await ensure("product_name");
  await ensure("main_materials");
  await ensure("country_of_manufacture", "Canada");
  await ensure("recycled_content", "30");

  const response = await ctx.post(`${API}/api/products/1/passport/publish`, {
    data: { actor: "operator" },
  });
  if (response.status() !== 201) {
    throw new Error(`publish failed: ${response.status()} ${await response.text()}`);
  }
}

export default async function globalSetup(): Promise<void> {
  const ctx = await request.newContext();
  try {
    await waitForBackend(ctx);
    makeFixtures();
    const versions = [
      await upload(ctx, "product_spec_sheet.pdf"),
      await upload(ctx, "draft_dpp_data.xlsx"),
    ];
    await ingest(ctx, versions);
    await publishPassport(ctx);
  } finally {
    await ctx.dispose();
  }
}
