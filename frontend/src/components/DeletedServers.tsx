import { useCallback, useEffect, useState } from "react";
import { RefreshCw, RotateCcw, Trash2 } from "lucide-react";
import { formatBytes } from "../lib/utils";
import type { ShowAlert, ShowConfirm, ShowToast } from "../lib/dialogs";

// Servers deleted in the last days, which can still be restored (#323)

type DeletedServer = {
   token: string;
   id: string;
   name: string;
   deleted_at: number;
   removed_at: number;
   backups: number;
   size: number;
   restorable: boolean;
   error: string | null;
};

type Props = {
   onRestored: () => void;
   confirm: ShowConfirm;
   showAlert: ShowAlert;
   showToast: ShowToast;
};

function timeLeft(seconds: number) {
   const hours = Math.max(0, (seconds * 1000 - Date.now()) / 3_600_000);
   if (hours < 1) return "Removed within the hour";
   const [n, unit] = hours < 48 ? [Math.round(hours), "hour"] : [Math.round(hours / 24), "day"];
   return `Removed in ${n} ${unit}${n === 1 ? "" : "s"}`;
}

async function request(url: string, method = "GET") {
   let res: Response;
   try {
      res = await fetch(url, { method });
   } catch {
      throw new Error("Can't reach Isopod.");
   }
   const body = await res.json().catch(() => null);
   if (!res.ok) throw new Error(typeof body?.detail === "string" ? body.detail : "Something went wrong. Try again.");
   return body;
}

export function DeletedServers({ onRestored, confirm, showAlert, showToast }: Props) {
   const [servers, setServers] = useState<DeletedServer[] | null>(null);
   const [busy, setBusy] = useState<string | null>(null);
   const [message, setMessage] = useState("");

   const load = useCallback(async () => {
      try {
         setServers((await request("/api/trash")).servers);
      } catch (e) {
         setMessage(`Couldn't load the deleted servers. ${(e as Error).message}`);
      }
   }, []);

   useEffect(() => { load(); }, [load]);

   const run = async (key: string, failed: string, work: () => Promise<void>) => {
      setBusy(key);
      setMessage("");
      let problem = "";
      try {
         await work();
      } catch (e) {
         problem = (e as Error).message;
      }
      await load();
      setBusy(null);
      if (problem) await showAlert(problem, failed);
   };

   const restore = (server: DeletedServer) => run(server.token, "Restore Failed", async () => {
      try {
         const { name, moved_ports } = await request(`/api/trash/${server.token}/restore`, "POST");
         const ports = moved_ports.map(([from, to]: number[]) => `${from} to ${to}`).join(", ");
         if (ports) void showAlert(`${name} is back. Another server uses its port now, so it moved from ${ports}.`, "Server Restored", "info");
         else showToast(`${name} is back.`);
      } finally {
         onRestored();
      }
   });

   const remove = async (chosen: DeletedServer[]) => {
      const what = chosen.length === 1 ? chosen[0].name : `all ${chosen.length} deleted servers`;
      if (!await confirm(`Remove ${what} with all worlds and backups? This can't be undone.`, "Remove permanently", { confirmLabel: "Remove", destructive: true })) return;
      await run(chosen.length === 1 ? chosen[0].token : "all", "Couldn't Remove Everything", async () => {
         const problems: string[] = [];
         for (const server of chosen) {
            try {
               await request(`/api/trash/${server.token}`, "DELETE");
            } catch (e) {
               problems.push(`${server.name}: ${(e as Error).message}`);
            }
         }
         if (problems.length) throw new Error(problems.join("\n"));
         showToast(`Removed ${what}.`);
      });
   };

   const button = "flex items-center gap-2 px-3 py-1.5 rounded-lg border border-line hover:bg-hover text-sm font-bold shrink-0 disabled:opacity-50";

   return (
      <div className="space-y-6 animate-in slide-in-from-bottom-2 duration-300">
         <div className="flex items-start justify-between gap-4">
            <div>
               <h3 className="text-lg font-bold mb-1">Deleted Servers</h3>
               <p className="text-sm text-faint">A deleted server stays here for 7 days with its worlds and backups, and takes up space until then.</p>
            </div>
            {servers && servers.length > 1 && (
               <button type="button" className={button} disabled={busy !== null} onClick={() => remove(servers)}>
                  {busy === "all" ? <RefreshCw className="w-4 h-4 animate-spin" /> : <Trash2 className="w-4 h-4" />} Remove all
               </button>
            )}
         </div>

         {message && <p role="alert" className="text-sm break-words text-danger">{message}</p>}
         {!servers && !message && <p className="text-sm text-faint">Loading…</p>}
         {servers?.length === 0 && <p className="text-sm text-faint">No deleted servers.</p>}

         <ul className="space-y-3">
            {servers?.map(server => (
               <li key={server.token} className="flex flex-wrap items-center justify-between gap-4 p-4 bg-surface rounded-lg border border-line">
                  <div className="min-w-0 grow basis-60">
                     <div className="font-bold text-sm truncate">{server.name}</div>
                     <div className="text-xs text-faint">
                        Deleted {new Date(server.deleted_at * 1000).toLocaleString()} · {formatBytes(server.size)} · {server.backups} backup{server.backups === 1 ? "" : "s"}
                     </div>
                     {server.error
                        ? <div className="text-xs text-danger break-words">{server.error}</div>
                        : <div className="text-xs text-faint">{timeLeft(server.removed_at)}</div>}
                  </div>
                  <div className="flex flex-wrap gap-2">
                     {server.restorable && (
                        <button type="button" className={button} disabled={busy !== null} onClick={() => restore(server)} aria-label={`Restore ${server.name}`}>
                           {busy === server.token ? <RefreshCw className="w-4 h-4 animate-spin" /> : <RotateCcw className="w-4 h-4" />} Restore
                        </button>
                     )}
                     <button type="button" className={button} disabled={busy !== null} onClick={() => remove([server])} aria-label={`Remove ${server.name}`}>
                        <Trash2 className="w-4 h-4" /> {server.restorable ? "Remove" : "Try again"}
                     </button>
                  </div>
               </li>
            ))}
         </ul>
      </div>
   );
}
