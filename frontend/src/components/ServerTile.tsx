import type { MouseEvent } from "react";
import { Check, Gamepad2, MoreVertical } from "lucide-react";
import { formatBytes } from "../lib/utils";
import { serverTypeName } from "../lib/serverTypes";
import { showsCrash, type CrashInfo } from "../lib/crash";
import { CrashBadge } from "./CrashReport";
import { BackupFailedBadge, type BackupFailure } from "./BackupsPanel";
import { ModpackUpdateBadge, type ModpackUpdate } from "./ModpackPanel";
import { PlayerCount, type PlayerList } from "./OnlinePlayers";
import { msg, t } from "../lib/i18n";

interface TileStatus {
   is_running: boolean;
   is_ready: boolean;
   is_paused?: boolean;
   startup_status?: string;
   type?: string;
   version?: string;
   modpack_loader?: string | null;
   crash?: CrashInfo | null;
   backup_failure?: BackupFailure | null;
   modpack_update?: ModpackUpdate | null;
}

interface ServerTileProps {
   name: string;
   iconUrl?: string;
   selected: boolean;
   /** One of several to act on together, which isn't the same as being open */
   picked: boolean;
   status?: TileStatus;
   connectionLost: boolean;
   memoryUsed?: number;
   players?: PlayerList;
   onSelect: (e: MouseEvent) => void;
   onContextMenu: (e: MouseEvent) => void;
   /** The same menu from a button, for keyboards and touch */
   onOpenMenu?: (e: MouseEvent) => void;
   menuOpen: boolean;
}

// One word, because colour alone doesn't tell everyone apart
const LOOKS = {
   unknown: { word: msg("Unknown"), text: "text-muted", dot: "bg-faint" },
   offline: { word: msg("Offline"), text: "text-muted", dot: "bg-faint" },
   online: { word: msg("Online"), text: "text-ok", dot: "bg-ok-mark" },
   sleeping: { word: msg("Sleeping"), text: "text-info", dot: "bg-info-mark" },
   starting: { word: msg("Starting"), text: "text-warn", dot: "bg-warn-mark anim-pulse-stepped" },
   stopping: { word: msg("Stopping"), text: "text-warn", dot: "bg-warn-mark anim-pulse-stepped" },
   restarting: { word: msg("Restarting"), text: "text-warn", dot: "bg-warn-mark anim-pulse-stepped" },
};

const lookOf = (status: TileStatus | undefined, connectionLost: boolean) => {
   if (!status || connectionLost) return LOOKS.unknown;
   if (status.startup_status === "Stopping...") return LOOKS.stopping;
   if (status.startup_status === "Restarting...") return LOOKS.restarting;
   if (!status.is_running) return LOOKS.offline;
   return status.is_paused ? LOOKS.sleeping : status.is_ready ? LOOKS.online : LOOKS.starting;
};

/** A server on the dashboard. Everything has its place from the top down, so tiles in a row line up. */
export function ServerTile({ name, iconUrl, selected, picked, status, connectionLost, memoryUsed, players, onSelect, onContextMenu, onOpenMenu, menuOpen }: ServerTileProps) {
   const look = lookOf(status, connectionLost);
   const running = !!status?.is_running && !connectionLost;
   const crashed = !connectionLost && showsCrash(status?.crash);
   const version = !status?.version || status.version === "Unknown" ? "" : /^latest$/i.test(status.version) ? "latest" : status.version;
   // A modpack's loader says more than that it's a pack, and there's little room
   const what = status?.type ? `${serverTypeName(status.modpack_loader || status.type)} ${version}`.trim() : "";
   return (
      <div className="relative" onContextMenu={onContextMenu}>
      <button
         type="button"
         aria-pressed={selected}
         aria-description={picked ? t("Selected") : undefined}
         data-testid="server-tile"
         onClick={onSelect}
         className={`flex flex-col items-center justify-start px-1 py-3 rounded cursor-pointer transition-all w-[144px] select-none border ${picked ? "border-dashed border-info" : "border-transparent"} ${selected ? "bg-accent-line/20 ring-2 ring-accent-line shadow-sm" : "hover:bg-hover-strong"}`}
      >
         <span className="relative mb-2 flex items-center justify-center w-[72px] h-[72px] bg-bar rounded shadow-inner shrink-0">
            {iconUrl
               ? <img src={iconUrl} alt="" className="w-16 h-16 object-contain rounded" />
               : <Gamepad2 className={`w-10 h-10 ${running ? look.text : "text-faint"}`} />}
            <span className={`absolute bottom-1 right-1 w-3 h-3 rounded-full border-2 border-line ${look.dot}`} />
         </span>
         {/* Two lines, also if the name only needs one */}
         <span className="w-full min-w-0 min-h-[2.5em] flex items-center justify-center text-xs font-medium leading-tight">
            <span className="min-w-0 text-center line-clamp-2 [overflow-wrap:anywhere]" title={name}>{name}</span>
         </span>
         {/* As high for a word as for the badge */}
         <span className="mt-1 h-5 w-full flex items-center justify-center">
            {crashed
               ? <CrashBadge crash={status?.crash} />
               : <span className={`text-[11px] font-bold ${look.text}`} data-testid="tile-status">{t(look.word)}</span>}
         </span>
         {what && <span className="mt-0.5 w-full text-[11px] text-muted text-center truncate" title={what} data-testid="tile-type">{what}</span>}
         {running && (memoryUsed !== undefined || players?.available) && (
            <span className="mt-0.5 flex flex-wrap items-center justify-center gap-x-2">
               <PlayerCount list={players} />
               {memoryUsed !== undefined && <span className="text-[11px] text-faint font-mono" title={t("RAM in use")}>{formatBytes(memoryUsed)}</span>}
            </span>
         )}
         {!connectionLost && <BackupFailedBadge failure={status?.backup_failure} />}
         {!connectionLost && <ModpackUpdateBadge update={status?.modpack_update} />}
      </button>
      {picked && (
         <span className="pointer-events-none absolute top-1.5 left-1.5 p-0.5 rounded bg-accent text-on-solid" data-testid="tile-picked">
            <Check className="w-3.5 h-3.5" />
         </span>
      )}
      {onOpenMenu && <button
         type="button"
         onClick={onOpenMenu}
         title={t("Actions")}
         aria-label={t("Actions for {name}", { name })}
         aria-haspopup="menu"
         aria-expanded={menuOpen}
         className="absolute top-1 right-1 p-1 pointer-coarse:p-3 rounded text-faint hover:text-strong hover:bg-hover transition-colors"
      >
         <MoreVertical className="w-4 h-4" />
      </button>}
      </div>
   );
}
