import { defineConfig, devices } from "@playwright/test";

const BACKEND = process.env.E2E_API_BASE ?? "http://127.0.0.1:8100";
// The suite's origin is the passport rewrite proxy, not `next dev` itself: a QR
// code's URL (`/passport/<id>`) has to be a real document load, because the
// buyer page reads its id from the address bar and no query string is there
// after a scan (D-103). See `e2e/support/passport-rewrite-proxy.mjs`.
const FRONTEND = "http://127.0.0.1:3100";
const DEV_SERVER = "http://127.0.0.1:3105";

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
      command: "npm run dev -- --port 3105",
      url: DEV_SERVER,
      reuseExistingServer: false,
      timeout: 180_000,
      env: {
        NEXT_PUBLIC_API_BASE: BACKEND,
        NEXT_PUBLIC_PRODUCT_ID: "1",
        // A developer's .env.local configures the real identity provider, which
        // puts a sign-in gate in front of the four operator routes; the suite
        // drives the demo surface, where the API resolves the seeded tenant
        // without a token. An exported empty value outranks .env.local, and
        // `authConfigured` is Boolean(url && key), so both must be blank.
        NEXT_PUBLIC_SUPABASE_URL: "",
        NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY: "",
      },
    },
    {
      // `/passport/<id>` → `/passport/?public_id=<id>` on the origin request,
      // as the CloudFront Function does; the path form stays in the address
      // bar. Everything else is forwarded unchanged.
      //
      // Expected noise: the browser's origin (`:3100`) is not the port `next
      // dev` listens on (`:3105`), so the dev server logs one `allowedDevOrigins`
      // cross-origin warning. It is a development-only notice from the server,
      // not a page error, and nothing in the suite depends on it.
      command: "node e2e/support/passport-rewrite-proxy.mjs",
      url: `${FRONTEND}/passport/`,
      reuseExistingServer: false,
      timeout: 180_000,
      env: { E2E_DEV_PORT: "3105", E2E_PROXY_PORT: "3100" },
    },
  ],
});
