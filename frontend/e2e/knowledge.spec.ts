import { expect, test } from "@playwright/test";

/**
 * Knowledge Workspace (`/`): the manufacturing company's side.
 *
 * The page is read-only against a seeded backend: product completeness, the
 * processing strip for ingested documents, the active provider line, and the
 * grounded Ask box.
 */
test.describe("Knowledge Workspace", () => {
  test("shows the tenant, the product and the ingested documents", async ({ page }) => {
    await page.goto("/");

    await expect(page.getByRole("heading", { level: 1 })).toContainText(
      "Avonbrook Precision Works (Example) Inc. — AMB-230",
    );
    await expect(page.getByText("Product · AMB-230")).toBeVisible();
    await expect(page.getByText(/fields verified/)).toBeVisible();

    const table = page.getByRole("table");
    await expect(table.getByText(/product_spec_sheet/)).toBeVisible();
    await expect(table.getByText(/draft_dpp_data/)).toBeVisible();
    await expect(table.getByRole("columnheader", { name: "Version" })).toHaveCount(0);
    await expect(table.getByText("complete").first()).toBeVisible();
    await expect(page.getByText("idle · every version is terminal")).toBeVisible();
  });

  test("reports the provider profiles that are actually answering", async ({ page }) => {
    await page.goto("/");
    await expect(
      page.getByText(/Active providers · llm: mock · judge: rulegrader/),
    ).toBeVisible();
  });

  test("answers from the corpus and cites its evidence", async ({ page }) => {
    await page.goto("/");

    await page
      .getByPlaceholder("What recycled content does the supplier declare?")
      .fill("What is the net mass of AMB-230?");
    await page.getByRole("button", { name: "Ask" }).click();

    await expect(page.getByText(/provider: mock · judge: rulegrader/)).toBeVisible();
    await expect(page.getByText(/evidence #\d+/).first()).toBeVisible();
  });

  test("navigates to Evidence Intelligence", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("navigation").getByRole("link", { name: "Evidence Intelligence" }).click();
    // `trailingSlash: true` (D-070) makes the route resolve at `/evidence/`,
    // which is also what the static export writes (`evidence/index.html`).
    await expect(page).toHaveURL(/\/evidence\/?$/);
    await expect(
      page.getByRole("heading", { name: "Evidence Reconciliation" }),
    ).toBeVisible();
  });
});
