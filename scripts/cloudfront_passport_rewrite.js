/**
 * CloudFront Function `passport-rewrite` — runtime `cloudfront-js-2.0`.
 *
 * Attach it to the distribution's default behavior as a **viewer request**
 * function, never to the `/api/*` behavior. It does two things:
 *
 * 1. `/passport/<public_id>` → `/passport/index.html?public_id=<id>`.
 *    A static export has one passport shell, not one page per id, so the printed
 *    URL, the QR codes and the backend's `qr_target` are rewritten here. That is
 *    what keeps a passport printed last month still resolving (D-070 item 4).
 * 2. `/evidence` → `/evidence/index.html` (and the same for every route).
 *    The export writes directory indexes, so a path that names no file has to be
 *    pointed at one. Anything with a dot in its last segment is left alone:
 *    `_next/static/...js` is content-hashed and must be served as named.
 *
 * Limits: 10 KB of source, no filesystem, no network, ~1 ms budget. This stays a
 * string rewrite on purpose; anything heavier belongs in the application.
 *
 * Deploy from the repository (the console path is §7 of
 * specs/v1/lambda-s3-setup.md):
 *
 *   aws cloudfront create-function --name passport-rewrite \
 *     --function-config '{"Comment":"passport + directory index rewrite","Runtime":"cloudfront-js-2.0"}' \
 *     --function-code fileb://scripts/cloudfront_passport_rewrite.js
 *   aws cloudfront publish-function --name passport-rewrite --if-match <ETag>
 *
 * then attach it to the default behavior's viewer-request association.
 */
function handler(event) {
  var request = event.request;
  var uri = request.uri;

  // The API behavior has its own origin. If this function is ever attached more
  // widely than intended, this keeps it from mangling API routes.
  if (uri.indexOf("/api/") === 0) {
    return request;
  }

  var passport = uri.match(/^\/passport\/([^\/]+)\/?$/);
  if (passport) {
    request.uri = "/passport/index.html";
    request.querystring.public_id = { value: passport[1] };
    return request;
  }

  if (uri.indexOf(".") === -1) {
    request.uri = uri.endsWith("/") ? uri + "index.html" : uri + "/index.html";
  }

  return request;
}
