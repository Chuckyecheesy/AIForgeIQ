/**
 * The active product, shared by every operator surface.
 *
 * V0 hardcoded one product id from `NEXT_PUBLIC_PRODUCT_ID`. A signed-in tenant
 * may own several products, so the dashboard's product list becomes the source
 * and this module holds the choice: in memory for the current tab, in
 * `localStorage` so a navigation keeps it. The env value stays only as the
 * fallback for a demo/before-the-dashboard-loads call.
 */

export const DEFAULT_PRODUCT_ID = Number(process.env.NEXT_PUBLIC_PRODUCT_ID ?? "1");

const STORAGE_KEY = "aiforgeiq.product_id";
const EVENT = "aiforgeiq:product";

let current: number | null = null;

export function activeProductId(): number {
  if (current !== null) return current;
  if (typeof window !== "undefined") {
    const stored = Number(window.localStorage.getItem(STORAGE_KEY));
    if (Number.isFinite(stored) && stored > 0) {
      current = stored;
      return current;
    }
  }
  return DEFAULT_PRODUCT_ID;
}

export function setActiveProductId(productId: number): void {
  if (!Number.isFinite(productId) || productId <= 0) return;
  current = productId;
  if (typeof window === "undefined") return;
  window.localStorage.setItem(STORAGE_KEY, String(productId));
  window.dispatchEvent(new Event(EVENT));
}

export function clearActiveProductId(): void {
  current = null;
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(STORAGE_KEY);
  window.dispatchEvent(new Event(EVENT));
}

export function productChangeEvent(): string {
  return EVENT;
}
