import { expect, test, type APIRequestContext } from "@playwright/test";

const API = process.env.E2E_API_BASE ?? "http://127.0.0.1:8100";

async function publishedPublicId(request: APIRequestContext): Promise<string> {
  const dashboard = await (await request.get(`${API}/api/dashboard`)).json();
  const publicId = dashboard.products?.[0]?.public_id;
  expect(publicId, "global setup must publish a passport").toBeTruthy();
  return String(publicId);
}

/**
 * Buyer Passport (`/passport?public_id=<id>`): the customs/buyer side.
 *
 * The route is a static shell keyed by the public id (D-070); `/passport/<id>`
 * remains the printed URL and the QR target, and both forms must load one page
 * (D-103). The suite's origin applies the deployed rewrite (`e2e/support/passport-rewrite-proxy.mjs`),
 * so `page.goto("/passport/<id>")` performs a real document load with the path
 * form still in the address bar — the state a phone is in after a scan.
 *
 * It reads only the allow-listed published projection, so this suite also
 * checks that internal material — claims, passages, costs, the superseded draft
 * value — cannot appear on the page.
 */
test.describe("Buyer Passport", () => {
  test("renders the published projection with its blocks, labels and QR", async ({
    page,
    request,
  }) => {
    const publicId = await publishedPublicId(request);
    await page.goto(`/passport?public_id=${publicId}`);

    await expect(page.getByText(/Digital Product Passport · version 1/)).toBeVisible();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      "TIG-welded aluminium sensor bracket",
    );
    await expect(page.getByText("Avonbrook Precision Works (Example) Inc.")).toBeVisible();
    await expect(page.getByRole("heading", { name: "Passport completeness" })).toBeVisible();

    for (const block of ["Identity", "Materials", "Origin & manufacturing", "Sustainability"]) {
      await expect(page.getByRole("heading", { name: block })).toBeVisible();
    }

    // The approved values, not the drafts.
    await expect(page.getByText("6061-T6 aluminium angle 50x50x6")).toBeVisible();
    await expect(page.getByText("Canada", { exact: true })).toBeVisible();
    await expect(page.getByText("Recycled content")).toBeVisible();

    await expect(page.getByRole("heading", { name: "How to read the labels" })).toBeVisible();
    await expect(
      page.getByRole("img", { name: `QR code for this passport (${publicId})` }),
    ).toBeVisible();
  });

  test("never exposes internal data or the unapproved draft value", async ({ page, request }) => {
    const publicId = await publishedPublicId(request);
    await page.goto(`/passport?public_id=${publicId}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

    const body = await page.locator("body").innerText();
    expect(body).not.toContain("1.24"); // the draft's superseded mass
    expect(body).not.toContain("net_mass_kg");
    expect(body).not.toContain("material_purchase_cost");
    expect(body).not.toContain("evidence #");
    expect(body).not.toContain("needs_review");
    expect(body.toLowerCase()).not.toContain("supplier_declaration");
    expect(body).not.toContain("Net mass: 1.42 kg");
  });

  test("an unknown public id reports that the passport cannot be loaded", async ({ page }) => {
    await page.goto("/passport?public_id=not-a-real-public-id");
    await expect(
      page.getByText("This passport link is not published, or was never issued."),
    ).toBeVisible();
  });

  test("a scanned /passport/<id> URL renders that passport (QR path form)", async ({
    page,
    request,
  }) => {
    // D-103: the id must be read from the path. Reading only the query string
    // left every scanned code on "Loading the published passport…" forever,
    // because the edge rewrite never reaches the browser's address bar.
    const publicId = await publishedPublicId(request);
    await page.goto(`/passport/${publicId}`);

    expect(new URL(page.url()).search, "a scanned code carries no query string").toBe("");
    await expect(page.getByText(/Digital Product Passport · version 1/)).toBeVisible();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(
      "TIG-welded aluminium sensor bracket",
    );
    await expect(page.getByText("Avonbrook Precision Works (Example) Inc.")).toBeVisible();
    await expect(
      page.getByRole("img", { name: `QR code for this passport (${publicId})` }),
    ).toBeVisible();
  });

  test("a scanned /passport/<id> that is unknown reports it cannot be loaded", async ({
    page,
    request,
  }) => {
    // A bare or invented path segment is a broken link, not a request to wait
    // on: the loading state must never outlive a fetch that is never made.
    await page.goto("/passport/not-a-real-public-id");
    await expect(
      page.getByText("This passport link is not published, or was never issued."),
    ).toBeVisible();
  });
});
