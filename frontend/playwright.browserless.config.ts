import { defineConfig, devices } from "@playwright/test";

/**
 * Browserless managed browsers — https://docs.browserless.io/baas/quick-start.
 *
 * The one Playwright workflow connected to Browserless: the public-page example
 * in `browserless/`, run with `npm run e2e:browserless`. It is a config of its
 * own because `playwright.config.ts` exists to drive the throwaway backend and
 * frontend this repository serves, and a managed browser runs in the cloud — it
 * cannot reach 127.0.0.1. That suite therefore keeps the bundled browser.
 *
 * BROWSERLESS_TOKEN is read from the process environment only: Playwright never
 * loads `.env`, so the token is an `export` in the shell and never a file in
 * this repository. An absent token is a hard error rather than a silent local
 * run, which would prove nothing about Browserless.
 *
 * The URL is the Playwright-native path (`/chromium/playwright`), not CDP, so
 * Playwright's own protocol is spoken and `page.route()` and friends behave as
 * they do locally. Change the region here (`production-lon`, `production-ams`).
 */
const BROWSERLESS_ENDPOINT = "wss://production-sfo.browserless.io";
const BROWSERLESS_TOKEN = (process.env.BROWSERLESS_TOKEN ?? "").trim();

if (!BROWSERLESS_TOKEN) {
  throw new Error(
    "BROWSERLESS_TOKEN is not set. Export a token from https://browserless.io/account/ " +
      "to run this workflow; `npm run e2e` runs the local suite with no account.",
  );
}

export default defineConfig({
  testDir: "./browserless",
  timeout: 60_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  projects: [
    {
      name: "browserless",
      use: {
        ...devices["Desktop Chrome"],
        connectOptions: {
          wsEndpoint: `${BROWSERLESS_ENDPOINT}/chromium/playwright?token=${encodeURIComponent(BROWSERLESS_TOKEN)}`,
        },
      },
    },
  ],
});
