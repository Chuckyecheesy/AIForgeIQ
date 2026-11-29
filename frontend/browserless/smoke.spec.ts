import { expect, test } from "@playwright/test";

/**
 * Browserless managed browsers — the minimal runnable example.
 *
 * One public page, rendered by a Browserless Chromium. The connection is the
 * `browserless` project's `connectOptions.wsEndpoint` in
 * `playwright.browserless.config.ts`, built from BROWSERLESS_TOKEN:
 *
 *   export BROWSERLESS_TOKEN=...        # https://browserless.io/account/
 *   npm run e2e:browserless
 *
 * Nothing this repository serves is involved: a managed browser runs in the
 * cloud and cannot reach the throwaway servers on 127.0.0.1.
 */
test.describe("Browserless", () => {
  test("renders a public page on a managed browser", async ({ page, browser }) => {
    const response = await page.goto("https://example.com/");
    expect(response?.ok()).toBe(true);
    await expect(page).toHaveTitle("Example Domain");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Example Domain");

    // What answered, so a run leaves evidence rather than a green tick.
    console.log(`Browserless answered ${page.url()} with Chromium ${browser.version()}`);
  });
});
