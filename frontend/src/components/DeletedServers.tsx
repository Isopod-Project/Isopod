import { useCallback, useEffect, useState } from "react";
import { RefreshCw, RotateCcw, Trash2 } from "lucide-react";
import { request } from "../lib/request";
import { formatBytes } from "../lib/utils";
import type { ShowAlert, ShowConfirm, ShowToast } from "../lib/dialogs";
import { locale, t, tn } from "../lib/i18n";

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
   if (hours < 1) return t("Removed within the hour");
   return hours < 48 ? tn(Math.round(hours), "Removed in {n} hour", "Removed in {n} hours") : tn(Math.round(hours / 24), "Removed in {n} day", "Removed in {n} days");
}

export function DeletedServers({ onRestored, confirm, showAlert, showToast }: Props) {
   const [servers, setServers] = useState<DeletedServer[] | null>(null);
   const [busy, setBusy] = useState<string | null>(null);
   const [message, setMessage] = useState("");

   const load = useCallback(async () => {
      try {
         setServers((await request("/api/trash")).servers);
      } catch (e) {
         setMessage(t("Couldn't load the deleted servers. {message}", { message: (e as Error).message }));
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

   const restore = (server: DeletedServer) => run(server.token, t("Restore Failed"), async () => {
      try {
         const { name, moved_ports } = await request(`/api/trash/${server.token}/restore`, "POST");
         const ports = moved_ports.map(([from, to]: number[]) => t("{from} to {to}", { from, to })).join(", ");
         if (ports) void showAlert(t("{name} is back. Another server uses its port now, so it moved from {ports}.", { name, ports }), t("Server Restored"), "info");
         else showToast(t("{name} is back.", { name }));
      } finally {
         onRestored();
      }
   });

   const remove = async (chosen: DeletedServer[]) => {
      const one = chosen.length === 1, vars = { name: chosen[0].name, count: chosen.length };
      if (!await confirm(one ? t("Remove {name} with all worlds and backups? This can't be undone.", vars) : t("Remove all {count} deleted servers with all worlds and backups? This can't be undone.", vars), t("Remove permanently"), { confirmLabel: t("Remove"), destructive: true })) return;
      await run(chosen.length === 1 ? chosen[0].token : "all", t("Couldn't Remove Everything"), async () => {
         const problems: string[] = [];
         for (const server of chosen) {
            try {
               await request(`/api/trash/${server.token}`, "DELETE");
            } catch (e) {
               problems.push(`${server.name}: ${(e as Error).message}`);
            }
         }
         if (problems.length) throw new Error(problems.join("\n"));
         showToast(one ? t("Removed {name}.", vars) : t("Removed all {count} deleted servers.", vars));
      });
   };

   const button = "flex items-center gap-2 px-3 py-1.5 rounded-lg border border-line hover:bg-hover text-sm font-bold shrink-0 disabled:opacity-50";

   return (
      <div className="space-y-6 animate-in slide-in-from-bottom-2 duration-300">
         <div className="flex items-start justify-between gap-4">
            <div>
               <h3 className="text-lg font-bold mb-1">{t("Deleted Servers")}</h3>
               <p className="text-sm text-faint">{t("A deleted server stays here for 7 days with its worlds and backups, and takes up space until then.")}</p>
            </div>
            {servers && servers.length > 1 && (
               <button type="button" className={button} disabled={busy !== null} onClick={() => remove(servers)}>
                  {busy === "all" ? <RefreshCw className="w-4 h-4 animate-spin" /> : <Trash2 className="w-4 h-4" />} {t("Remove all")}
               </button>
            )}
         </div>

         {message && <p role="alert" className="text-sm break-words text-danger">{message}</p>}
         {!servers && !message && <p className="text-sm text-faint">{t("Loading…")}</p>}
         {servers?.length === 0 && <p className="text-sm text-faint">{t("No deleted servers.")}</p>}

         <ul className="space-y-3">
            {servers?.map(server => (
               <li key={server.token} className="flex flex-wrap items-center justify-between gap-4 p-4 bg-surface rounded-lg border border-line">
                  <div className="min-w-0 grow basis-60">
                     <div className="font-bold text-sm truncate">{server.name}</div>
                     <div className="text-xs text-faint">
                        {tn(server.backups, "Deleted {time} · {size} · {n} backup", "Deleted {time} · {size} · {n} backups", { time: new Date(server.deleted_at * 1000).toLocaleString(locale()), size: formatBytes(server.size) })}
                     </div>
                     {server.error
                        ? <div className="text-xs text-danger break-words">{server.error}</div>
                        : <div className="text-xs text-faint">{timeLeft(server.removed_at)}</div>}
                  </div>
                  <div className="flex flex-wrap gap-2">
                     {server.restorable && (
                        <button type="button" className={button} disabled={busy !== null} onClick={() => restore(server)} aria-label={t("Restore {name}", { name: server.name })}>
                           {busy === server.token ? <RefreshCw className="w-4 h-4 animate-spin" /> : <RotateCcw className="w-4 h-4" />} {t("Restore")}
                        </button>
                     )}
                     <button type="button" className={button} disabled={busy !== null} onClick={() => remove([server])} aria-label={t("Remove {name}", { name: server.name })}>
                        <Trash2 className="w-4 h-4" /> {server.restorable ? t("Remove") : t("Try again")}
                     </button>
                  </div>
               </li>
            ))}
         </ul>
      </div>
   );
}
