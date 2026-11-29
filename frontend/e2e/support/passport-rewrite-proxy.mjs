/**
 * The CloudFront Function's rewrite, as a local origin server for the E2E suite.
 *
 * `scripts/cloudfront_passport_rewrite.js` is a *viewer-request* function: it
 * rewrites the request CloudFront sends to the origin and leaves the browser's
 * own URL untouched. The Next.js dev server has no `/passport/<id>` route, so a
 * test that navigates to the URL a QR code encodes cannot reach the shell at
 * all — and mocking the document with `page.route()` is not the same thing:
 * Chrome treats a synthesized response as a public address space, so the page's
 * fetch to the loopback API is refused before it is even sent. The rewrite has
 * to happen on the request, which means a server in front of the dev server.
 *
 * With this proxy the suite's origin is one HTTP origin throughout: `/passport/<id>`
 * is a real document load, the address bar keeps the path form and has no query
 * string, and the buyer page has to resolve its id from the path exactly as it
 * does after a phone scan (D-103). Every other request is forwarded verbatim, so
 * the operator routes, assets and the HMR socket behave as they did before.
 *
 * Deliberately not emulated: the function's directory-index rule. `next dev`
 * already serves `/passport/` and `/evidence` itself, so the passport rule is
 * the only one the suite needs. This proxy is test scaffolding; the function
 * that ships stays `scripts/cloudfront_passport_rewrite.js`.
 */
import { createServer, request as httpRequest } from "node:http";
import { connect } from "node:net";

const UPSTREAM_HOST = "127.0.0.1";
const UPSTREAM_PORT = Number(process.env.E2E_DEV_PORT ?? 3105);
const LISTEN_PORT = Number(process.env.E2E_PROXY_PORT ?? 3100);
const RETRY_DELAY_MS = 300;
const MAX_ATTEMPTS = 10;

/**
 * `/passport/<id>` → `/passport/?public_id=<id>`, for the origin only.
 *
 * The id reaches the origin as a query parameter, exactly as the deployed
 * function sends it; the browser never sees it, which is the state the test is
 * about. API paths are left alone.
 */
function rewrite(rawUrl) {
  const queryAt = rawUrl.indexOf("?");
  const path = queryAt === -1 ? rawUrl : rawUrl.slice(0, queryAt);
  const query = queryAt === -1 ? "" : rawUrl.slice(queryAt + 1);
  const match = path.match(/^\/passport\/([^/]+)\/?$/);
  if (!match) return rawUrl;
  const params = [`public_id=${match[1]}`];
  if (query) params.push(query);
  return `/passport/?${params.join("&")}`;
}

function forward(req, res, attempt = 0) {
  const upstream = httpRequest(
    {
      host: UPSTREAM_HOST,
      port: UPSTREAM_PORT,
      method: req.method,
      path: rewrite(req.url ?? "/"),
      // The browser's own `Host` is kept (a reverse proxy convention). Rewriting
      // it to the upstream port would make Next treat every request as a
      // cross-origin dev request and print an `allowedDevOrigins` warning.
      headers: req.headers,
    },
    (upstreamRes) => {
      res.writeHead(upstreamRes.statusCode ?? 502, upstreamRes.headers);
      upstreamRes.pipe(res);
    },
  );

  upstream.on("error", () => {
    // The dev server compiles on its first request and may still be binding:
    // retry a stateless request rather than reporting the suite broken.
    const stateless = req.method === "GET" || req.method === "HEAD";
    if (stateless && attempt < MAX_ATTEMPTS) {
      setTimeout(() => forward(req, res, attempt + 1), RETRY_DELAY_MS);
      return;
    }
    if (!res.headersSent) res.writeHead(502, { "content-type": "text/plain" });
    res.end("the Next.js dev server is not answering yet");
  });

  req.pipe(upstream);
}

const server = createServer((req, res) => forward(req, res));

// `next dev` keeps its HMR socket here; without piping upgrades the console
// fills with connection errors and slow reloads can stall a page.
server.on("upgrade", (req, socket, head) => {
  const upstream = connect(UPSTREAM_PORT, UPSTREAM_HOST, () => {
    const lines = [`${req.method} ${req.url} HTTP/1.1`];
    for (let index = 0; index < req.rawHeaders.length; index += 2) {
      lines.push(`${req.rawHeaders[index]}: ${req.rawHeaders[index + 1]}`);
    }
    upstream.write(`${lines.join("\r\n")}\r\n\r\n`);
    if (head?.length) upstream.write(head);
    upstream.pipe(socket);
    socket.pipe(upstream);
  });
  upstream.on("error", () => socket.destroy());
  socket.on("error", () => upstream.destroy());
});

server.listen(LISTEN_PORT, UPSTREAM_HOST, () => {
  process.stdout.write(
    `passport rewrite proxy on http://${UPSTREAM_HOST}:${LISTEN_PORT} → ${UPSTREAM_PORT}\n`,
  );
});
