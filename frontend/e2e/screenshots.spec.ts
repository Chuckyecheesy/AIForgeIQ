import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync } from "node:fs";
import path from "node:path";

import { expect, test, type APIRequestContext } from "@playwright/test";

const API = process.env.E2E_API_BASE ?? "http://127.0.0.1:8100";
const FIXTURES = path.resolve(__dirname, ".data/fixtures");
const REVISED = path.resolve(__dirname, ".data/revised");
const OUT = path.resolve(__dirname, "../../docs/screenshots/e2e");

/**
 * Documentation screenshots, not assertions. Opt in with `E2E_SCREENSHOTS=1`
 * so a normal `npm run e2e` run stays headless and writes nothing.
 */
test.skip(!process.env.E2E_SCREENSHOTS, "set E2E_SCREENSHOTS=1 to capture screenshots");

/** A revised draft DPP (1.40 kg) with the same file name, so it pairs as v2. */
function makeRevisedDraft(): string {
  mkdirSync(REVISED, { recursive: true });
  const script = [
    "from datetime import datetime",
    "from pathlib import Path",
    "from openpyxl import Workbook",
    "target = Path(" + JSON.stringify(REVISED) + ")",
    "wb = Workbook()",
    "ws = wb.active",
    "ws.title = 'AMB-230'",
    "rows = [('Field','Value'),('Product name','TIG-welded aluminium sensor bracket'),('Net mass (kg)','1.40'),('Carbon footprint per part','[TBD]'),('Substances of concern','[TBD]')]",
    "for i, (label, value) in enumerate(rows, start=1):",
    "    ws.cell(row=i, column=1, value=label)",
    "    ws.cell(row=i, column=2, value=value)",
    "wb.properties.creator = 'AIForgeIQ synthetic test fixtures'",
    "wb.properties.created = datetime(2026, 1, 1)",
    "wb.save(target / 'draft_dpp_data.xlsx')",
  ].join("\n");
  execFileSync("uv", ["run", "--project", "backend", "python", "-c", script], {
    cwd: path.resolve(__dirname, "../.."),
    stdio: "inherit",
  });
  return path.join(REVISED, "draft_dpp_data.xlsx");
}

/** Upload the revised file twice: probe, then confirm it as version 2. */
async function createChangeEvent(ctx: APIRequestContext): Promise<void> {
  const file = makeRevisedDraft();
  const upload = async (extra: Record<string, string>) =>
    ctx.post(`${API}/api/documents/upload`, {
      multipart: {
        product_id: "1",
        file: {
          name: "draft_dpp_data.xlsx",
          mimeType:
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
          buffer: readFileSync(file),
        },
        ...extra,
      },
    });

  const probe = await upload({});
  expect(probe.ok()).toBeTruthy();
  const body = await probe.json();
  expect(body.result).toBe("needs_confirmation");
  const documentId = body.matched_documents?.[0]?.document_id;
  expect(documentId, "the revised file must pair with the ingested draft").toBeTruthy();

  const confirmed = await upload({
    same_logical_document_id: String(documentId),
    confirm_as_new_version: "true",
  });
  expect(confirmed.status()).toBe(201);
}

test("capture the operator surfaces", async ({ page, request }) => {
  test.setTimeout(240_000);
  mkdirSync(OUT, { recursive: true });
  await page.setViewportSize({ width: 1440, height: 1000 });
  page.on("pageerror", (error) => console.error("[pageerror]", error.message));

  const visit = async (url: string) => {
    await page.goto(url, { waitUntil: "domcontentloaded" });
    await page.waitForLoadState("networkidle");
  };

  await visit("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  // Data arrives after hydration: wait for the real dashboard, not the skeleton.
  await expect(page.getByText(/fields verified ·/)).toBeVisible();
  await expect(page.getByText("Published passport · QR")).toBeVisible();
  await expect(page.locator("table tbody tr").first()).toBeVisible();
  await expect(page.getByText("idle · every version is terminal")).toBeVisible();
  await page.screenshot({ path: path.join(OUT, "knowledge-workspace.png"), fullPage: true });

  await visit("/evidence");
  await expect(page.getByRole("heading", { name: "Evidence Reconciliation" })).toBeVisible();
  await expect(page.getByText(/\d+ claims?$/)).toBeVisible();
  const filter = page.getByPlaceholder("Filter by field, value, status…");
  await expect(filter).toBeEditable();
  await filter.fill("1.42");
  await page.locator("ul li button").filter({ hasText: "net_mass_kg" }).first().click();
  await expect(page.getByText(/Net mass: 1\.42 kg/)).toBeVisible();
  await page.screenshot({ path: path.join(OUT, "evidence-intelligence.png"), fullPage: true });

  await visit("/research");
  await expect(page.getByRole("heading", { name: "Web Research" })).toBeVisible();
  await page.screenshot({ path: path.join(OUT, "web-research.png"), fullPage: true });

  await createChangeEvent(request);
  await visit("/change");
    await expect(
    page.getByRole("heading", { name: "Document revisions and their impact" }),
  ).toBeVisible();
  await expect(page.getByRole("heading", { name: "Change events" })).toBeVisible();
  await expect(page.getByText(/v1 → v2/)).toBeVisible();
  await page.screenshot({ path: path.join(OUT, "change-impact-center.png"), fullPage: true });
});
