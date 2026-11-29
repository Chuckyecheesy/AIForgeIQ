import type { NextConfig } from "next";

/**
 * Static export (D-070): every page is already a client component, so there is
 * no server runtime, no ISR and no image optimisation to lose. `next build`
 * emits `out/`, which is synced to S3 behind CloudFront.
 *
 * `trailingSlash` matters for the public passport: `/passport/<public_id>` is
 * rewritten by a CloudFront Function to `/passport/?public_id=<id>`, and the
 * export only contains `passport/index.html` when trailing slashes are on.
 */
const nextConfig: NextConfig = {
  output: "export",
  trailingSlash: true,
};

export default nextConfig;
