import { expect, test } from "@playwright/test";

/**
 * Evidence Intelligence (`/evidence`): the review side.
 *
 * The seeded corpus has two competing `net_mass_kg` claims (1.42 kg from the
 * spec sheet, 1.24 kg from the draft DPP), so this surface exercises the
 * publish gate, the claim list, verbatim cited passages, and a human approval.
 */
/** The block keys the API serves, in the words the review surface prints. */
const BLOCK_LABELS: Record<string, string> = {
  identity: "Identity",
  materials: "Materials",
  origin: "Origin & manufacturing",
  sustainability: "Sustainability",
  internal: "Internal — never public",
};

test.describe("Evidence Intelligence", () => {
  test("every claim row and every conflict card names its passport block", async ({ page }) => {
    // The mapping is the server's (`field_blocks` on the product summary), not
    // a copy in the test: a chip that drifts from it is the defect.
    const apiBase = process.env.E2E_API_BASE ?? "http://127.0.0.1:8100";
    const product = (await (await page.request.get(`${apiBase}/api/products/1`)).json()) as {
      field_blocks: Record<string, string>;
    };
    const labelFor = (field: string) => BLOCK_LABELS[product.field_blocks[field] ?? "internal"];

    await page.goto("/evidence");

    const rows = page.getByTestId("claim-row");
    await expect(rows.first()).toBeVisible();
    const rowCount = await rows.count();
    expect(rowCount).toBeGreaterThan(0);
    for (let index = 0; index < rowCount; index += 1) {
      const row = rows.nth(index);
      const field = await row.getAttribute("data-field");
      expect(field, "a claim row without its field key").toBeTruthy();
      await expect(row.getByTestId("claim-block")).toHaveText(labelFor(field as string));
    }

    // The seeded conflict is the 1.42 / 1.24 kg pair on net_mass_kg.
    const cards = page.getByTestId("conflict-card");
    await expect(cards.first()).toBeVisible();
    const cardCount = await cards.count();
    expect(cardCount).toBeGreaterThan(0);
    for (let index = 0; index < cardCount; index += 1) {
      const card = cards.nth(index);
      const field = await card.getAttribute("data-field");
      expect(field, "a conflict card without its field key").toBeTruthy();
      await expect(card.getByTestId("conflict-block")).toHaveText(labelFor(field as string));
    }
    await expect(
      page
        .locator('[data-testid="conflict-card"][data-field="net_mass_kg"]')
        .getByTestId("conflict-block"),
    ).toHaveText("Materials");
  });

  test("shows the publish gate and the claims with their cited passage", async ({ page }) => {
    await page.goto("/evidence");

    await expect(
      page.getByRole("heading", { name: "Evidence Reconciliation" }),
    ).toBeVisible();
    await expect(page.getByText(/Publish would be refused for:|Every block has internal support/)).toBeVisible();
    await expect(page.getByRole("heading", { name: "Claims & cited passages" })).toBeVisible();

    // The spec sheet's 1.42 kg claim; the draft DPP adds the competing 1.24 kg.
    const filter = page.getByPlaceholder("Filter by field, block, value, status…");
    await filter.fill("1.42");
    const tableRow = page.locator("ul li button").filter({ hasText: "net_mass_kg" }).first();
    await expect(tableRow).toBeVisible();
    await tableRow.click();

    await expect(page.getByText(/Net mass: 1\.42 kg/)).toBeVisible();
    await expect(page.getByText(/evidence #\d+/)).toBeVisible();
    await expect(page.getByText(/p\.1/)).toBeVisible();

    // A passage is judged as evidence *for the claim* — one referent across the
    // row, and never worded as if the value itself had been verified (D-105).
    await expect(page.getByText("Judge this passage:")).toBeVisible();
    await expect(page.getByRole("button", { name: "Supports the claim" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Contradicts the claim" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Doesn't support the claim" })).toBeVisible();
  });

  test("filters claims by value", async ({ page }) => {
    await page.goto("/evidence");
    const filter = page.getByPlaceholder("Filter by field, block, value, status…");
    await expect(filter).toBeVisible();
    await filter.fill("1.24");
    await expect(page.getByText("1 claim")).toBeVisible();

    await filter.fill("no-such-claim-value");
    await expect(page.getByText("No claim matches that filter.")).toBeVisible();
  });

  test("a human accepts the reconciliation and the claim becomes human-approved", async ({
    page,
  }) => {
    await page.goto("/evidence");

    const assessment = page
      .locator("article")
      .filter({ hasText: "net_mass_kg" })
      .filter({ hasText: "Proposed" })
      .first();
    await expect(assessment).toBeVisible();
    // Accept approves the assessment's new claim: the spec sheet's 1.42 kg.
    await assessment.getByRole("button", { name: "Accept" }).click();

    const filter = page.getByPlaceholder("Filter by field, block, value, status…");
    await filter.fill("1.42");
    await expect(
      page.locator("ul li button").filter({ hasText: "Human-approved" }).first(),
    ).toBeVisible();
  });
});
