"use client";

import { useEffect, useState } from "react";

import { activeProductId, DEFAULT_PRODUCT_ID, productChangeEvent } from "./product";

/** The selected product, re-rendering when another surface changes it. */
export function useActiveProductId(): number {
  const [productId, setProductId] = useState(DEFAULT_PRODUCT_ID);

  useEffect(() => {
    setProductId(activeProductId());
    const sync = () => setProductId(activeProductId());
    window.addEventListener(productChangeEvent(), sync);
    return () => window.removeEventListener(productChangeEvent(), sync);
  }, []);

  return productId;
}
