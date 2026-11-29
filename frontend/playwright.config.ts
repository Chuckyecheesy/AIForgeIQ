import { defineConfig, devices } from "@playwright/test";

const BACKEND = process.env.E2E_API_BASE ?? "http://127.0.0.1:8100";
const FRONTEND = "http://127.0.0.1:3100";

/**
 * Frontend E2E for the two operator surfaces: the Knowledge Workspace (`/`)
 * and Evidence Intelligence (`/evidence`).
 *
 * Both servers are started here so a run is self-contained: the backend on a
 * throwaway SQLite database (`scripts/e2e_backend.sh`), the frontend pointed at
 * it through `NEXT_PUBLIC_API_BASE`. State matters (documents are ingested and a
 * claim is approved), so the suite runs serially.
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  globalSetup: "./e2e/global-setup",
  use: {
    baseURL: FRONTEND,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: "bash scripts/e2e_backend.sh",
      cwd: "..",
      url: `${BACKEND}/api/health`,
      reuseExistingServer: false,
      timeout: 180_000,
    },
    {
      command: "npm run dev -- --port 3100",
      url: FRONTEND,
      reuseExistingServer: false,
      timeout: 180_000,
      env: {
        NEXT_PUBLIC_API_BASE: BACKEND,
        NEXT_PUBLIC_PRODUCT_ID: "1",
      },
    },
  ],
});
