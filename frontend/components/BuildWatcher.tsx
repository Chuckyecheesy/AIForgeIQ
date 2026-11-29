"use client";

/**
 * Reloads the page when the edge starts serving a different build.
 *
 * Without this, a tab that was open across a deploy keeps running the old
 * JavaScript against a new HTML page and a new API. The check is cheap (one
 * `version.json` fetch a minute, plus one whenever the tab becomes visible) and
 * it fails closed: if `version.json` is missing or unreadable, nothing happens.
 */

import { useEffect } from "react";

import { deployedBuild, loadedBuild, needsReload } from "@/lib/version";

const RELOAD_KEY = "aiforgeiq:reloaded-for";

export function BuildWatcher() {
  useEffect(() => {
    // `next dev` has no version.json and no deploy to keep up with.
    if (loadedBuild === "local") return;
    let stopped = false;

    const check = async () => {
      const deployed = await deployedBuild();
      if (stopped || !needsReload(loadedBuild, deployed) || deployed === null) {
        return;
      }
      // The edge can serve the new version.json a few seconds before the HTML
      // invalidation lands. Reloading once per *deployed* build keeps that from
      // becoming a reload loop, while a later deploy still triggers a reload.
      try {
        if (window.sessionStorage.getItem(RELOAD_KEY) === deployed) return;
        window.sessionStorage.setItem(RELOAD_KEY, deployed);
      } catch {
        // Storage can be unavailable (private mode); reload once per load.
      }
      window.location.reload();
    };

    void check();
    const timer = window.setInterval(() => void check(), 60_000);
    const onVisible = () => {
      if (document.visibilityState === "visible") void check();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      stopped = true;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, []);

  return null;
}
