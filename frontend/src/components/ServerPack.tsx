import { useEffect, useState } from "react";
import { AlertCircle, Info, RefreshCw } from "lucide-react";
import { request } from "../lib/request";
import { formatBytes } from "../lib/utils";
import { asSource, type PackSource } from "./useServerPack";
import { t } from "../lib/i18n";
import { fromBackend } from "../lib/backendTexts";

/** For the modpack picker, before the server is created. */
export function ServerPackNotice({ pack }: { pack: PackSource | "loading" | null }) {
   if (!pack) return null;
   if (pack === "loading") {
      return (
         <p role="status" className="flex items-center gap-1.5 text-[11px] text-faint">
            <RefreshCw className="w-3 h-3 flex-shrink-0 animate-spin" /> {t("Looking for a server pack...")}
         </p>
      );
   }
   if (pack.source === "server") {
      return (
         <p role="status" className="flex items-start gap-1.5 text-[11px] text-muted">
            <Info className="w-3 h-3 mt-0.5 flex-shrink-0" />
            <span>{pack.size ? t("Isopod will install this pack's server pack, the version its author made for servers ({size}).", { size: formatBytes(pack.size) }) : t("Isopod will install this pack's server pack, the version its author made for servers.")}</span>
         </p>
      );
   }
   return (
      <p role="status" className="flex items-start gap-1.5 text-[11px] text-warn">
         <AlertCircle className="w-3 h-3 mt-0.5 flex-shrink-0" />
         <span>{fromBackend(pack.reason)} {t("Isopod will use the client pack and filter out known client-only mods.")}</span>
      </p>
   );
}

/** For the Mods tab of a server. `refresh` changes when a start may have changed the answer. */
export function InstalledPackSource({ instanceId, refresh }: { instanceId: string; refresh: unknown }) {
   const [found, setFound] = useState<{ instanceId: string; pack: PackSource | null } | null>(null);
   useEffect(() => {
      let cancelled = false;
      request(`/api/instances/${encodeURIComponent(instanceId)}/modpack-source`)
         .then(data => { if (!cancelled) setFound({ instanceId, pack: asSource(data) }); })
         // It's only a note
         .catch(() => { if (!cancelled) setFound(null); });
      return () => { cancelled = true; };
   }, [instanceId, refresh]);
   const pack = found?.instanceId === instanceId ? found.pack : null;
   if (!pack) return null;
   return (
      <p className="px-5 py-2 border-b border-line-soft bg-surface flex items-start gap-2 text-xs text-muted" data-testid="modpack-source">
         <Info className="w-3.5 h-3.5 mt-px flex-shrink-0" />
         <span>
            {pack.source === "server"
               ? t("The modpack is installed from its server pack.")
               : `${t("The modpack is installed from the client pack, without known client-only mods.")} ${fromBackend(pack.reason)}`.trim()}
         </span>
      </p>
   );
}
