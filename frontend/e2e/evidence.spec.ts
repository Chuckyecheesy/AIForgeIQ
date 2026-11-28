import { expect, test } from "@playwright/test";

/**
 * Evidence Intelligence (`/evidence`): the review side.
 *
 * The seeded corpus has two competing `net_mass_kg` claims (1.42 kg from the
 * spec sheet, 1.24 kg from the draft DPP), so this surface exercises the
 * publish gate, the claim list, verbatim cited passages, and a human approval.
 */
test.describe("Evidence Intelligence", () => {
  test("shows the publish gate and the claims with their cited passage", async ({ page }) => {
    await page.goto("/evidence");

    await expect(
      page.getByRole("heading", { name: "Evidence Reconciliation" }),
    ).toBeVisible();
    await expect(page.getByText(/Publish would be refused for:|Every block has internal support/)).toBeVisible();
    await expect(page.getByRole("heading", { name: "Claims & cited passages" })).toBeVisible();

    // The spec sheet's 1.42 kg claim; the draft DPP adds the competing 1.24 kg.
    const filter = page.getByPlaceholder("Filter by field, value, status…");
    await filter.fill("1.42");
    const tableRow = page.locator("ul li button").filter({ hasText: "net_mass_kg" }).first();
    await expect(tableRow).toBeVisible();
    await tableRow.click();

    await expect(page.getByText(/Net mass: 1\.42 kg/)).toBeVisible();
    await expect(page.getByText(/evidence #\d+/)).toBeVisible();
    await expect(page.getByText(/p\.1/)).toBeVisible();
  });

  test("filters claims by value", async ({ page }) => {
    await page.goto("/evidence");
    const filter = page.getByPlaceholder("Filter by field, value, status…");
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

    const filter = page.getByPlaceholder("Filter by field, value, status…");
    await filter.fill("1.42");
    await expect(
      page.locator("ul li button").filter({ hasText: "Human-approved" }).first(),
    ).toBeVisible();
  });
});
