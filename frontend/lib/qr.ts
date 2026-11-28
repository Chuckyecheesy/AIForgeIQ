/**
 * Save the passport QR PNG from the public endpoint.
 *
 * ``<a download>`` is ignored for a cross-origin URL (API on ``:8000``, UI on
 * ``:3000``), so the PNG is fetched and saved from a blob; when the fetch is
 * blocked (CORS, offline) the image is opened instead of failing silently.
 */

import { passportQrUrl } from "@/lib/api";

export async function downloadPassportQr(publicId: string): Promise<void> {
  const qrUrl = passportQrUrl(publicId);
  try {
    const response = await fetch(qrUrl, { cache: "no-store" });
    if (!response.ok) throw new Error(`qr ${response.status}`);
    const href = URL.createObjectURL(await response.blob());
    const anchor = document.createElement("a");
    anchor.href = href;
    anchor.download = `passport-${publicId}-qr.png`;
    anchor.click();
    URL.revokeObjectURL(href);
  } catch {
    window.open(qrUrl, "_blank", "noopener");
  }
}
