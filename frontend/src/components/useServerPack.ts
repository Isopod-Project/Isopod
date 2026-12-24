import { useEffect, useState } from "react";
import { request } from "../lib/request";

/** What a CurseForge modpack server is installed from, and why it isn't the server pack (#240). */
export interface PackSource {
   source: "server" | "client" | null;
   reason: string | null;
   size?: number | null;
}

/** The answer, or null when it isn't one. */
export const asSource = (data: PackSource | null): PackSource | null => data?.source === "server" || data?.source === "client" ? data : null;

const UNKNOWN: PackSource = { source: "client", reason: "Isopod couldn't check whether this pack has a server pack." };

/** Whether a CurseForge pack version has a server pack Isopod can use. Null without a pack, "loading" until that's known. */
export function useServerPack(project: string | null, version: string | null): PackSource | "loading" | null {
   const key = project && version ? new URLSearchParams({ project, version }).toString() : null;
   const [result, setResult] = useState<{ key: string; source: PackSource } | null>(null);
   useEffect(() => {
      if (!key) return;
      let cancelled = false;
      const settle = (source: PackSource) => { if (!cancelled) setResult({ key, source }); };
      // Creating waits for this, so never for long
      const timer = setTimeout(() => settle(UNKNOWN), 30_000);
      request(`/api/modpacks/server-pack?${key}`)
         .then(data => settle(asSource(data) ?? UNKNOWN))
         .catch(() => settle(UNKNOWN))
         .finally(() => clearTimeout(timer));
      return () => { cancelled = true; clearTimeout(timer); };
   }, [key]);
   if (!key) return null;
   return result?.key === key ? result.source : "loading";
}
