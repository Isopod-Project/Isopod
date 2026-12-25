import { DialogPanel } from "./DialogPanel";
import { useEffect, useState } from "react";
import { RefreshCw, Trash2 } from "lucide-react";
import { rich, t, tn } from "../lib/i18n";

type Props = {
   id: string;
   name: string;
   onExport: () => void;
   onCancel: () => void;
   onDelete: (permanent: boolean) => Promise<void>;
};


/** Asks before a server is deleted, and says what goes with it (#323). */
export function DeleteServerDialog({ id, name, onExport, onCancel, onDelete }: Props) {
   const [permanent, setPermanent] = useState(false);
   const [deleting, setDeleting] = useState(false);
   // null until it's known
   const [backups, setBackups] = useState<{ saved: number; snapshots: number } | null>(null);
   const [countFailed, setCountFailed] = useState(false);
   const [attempt, setAttempt] = useState(0);

   useEffect(() => {
      let closed = false;
      setCountFailed(false);
      fetch(`/api/instances/${id}/backups`)
         .then(res => { if (!res.ok) throw new Error(); return res.json(); })
         .then(({ deleted_with_server: { backups: saved, snapshots } }) => {
            if (!closed) setBackups({ saved, snapshots });
         })
         .catch(() => { if (!closed) setCountFailed(true); });
      return () => { closed = true; };
   }, [id, attempt]);

   const saved = backups?.saved ? tn(backups.saved, "{n} backup", "{n} backups") : "";
   const snapshots = backups?.snapshots ? tn(backups.snapshots, "{n} snapshot", "{n} snapshots") : "";
   const what = backups === null ? t("its world, files and any backups")
      : saved && snapshots ? t("its world, files, {saved} and {snapshots}", { saved, snapshots })
      : saved || snapshots ? t("its world, files and {backups}", { backups: saved || snapshots }) : t("its world and files. It has no backups");

   // What can't be undone waits until it's known what goes
   const submit = async () => {
      setDeleting(true);
      await onDelete(permanent);
      setDeleting(false);
   };

   return (
      <div
         onMouseDown={(e) => { if (e.target === e.currentTarget && !deleting) onCancel(); }}
         className="fixed inset-0 z-[1000] flex items-center justify-center bg-overlay p-4 animate-in fade-in duration-200"
      >
         <DialogPanel labelledBy="delete-server-title" className="bg-raised border border-line rounded-lg shadow-2xl w-full max-w-md overflow-hidden">
            <h3 id="delete-server-title" className="px-6 py-4 border-b border-line bg-surface font-bold text-strong flex items-center gap-2">
               <Trash2 className="w-4 h-4 text-danger shrink-0" /> <span className="truncate">{t("Delete {name}?", { name })}</span>
            </h3>
            <div className="p-6 space-y-4 text-sm text-soft">
               <p>
                  {permanent
                     ? <>{rich("This removes <0/>. <1>It can't be undone.</1>", [what, <strong className="text-danger" />])}</>
                     : <>{rich("This stops the server and removes <0/>. You can restore it for 7 days under Settings > Deleted Servers.", [what])}</>}
               </p>
               <label className="flex items-start gap-3 cursor-pointer">
                  <input type="checkbox" className="mt-0.5" checked={permanent} disabled={deleting} onChange={(e) => setPermanent(e.target.checked)} />
                  <span>{t("Delete permanently now, to free up the space")}</span>
               </label>
               {permanent && countFailed && (
                  <p role="alert" className="text-danger">
                     {rich("Couldn't count its backups. Check that the backup folder is connected. <0>Try again</0>", [<button type="button" className="underline font-bold" onClick={() => setAttempt(n => n + 1)} />])}
                  </p>
               )}
            </div>
            <div className="px-6 py-4 border-t border-line bg-surface flex justify-end gap-3">
               <button type="button" onClick={onExport} disabled={deleting} className="mr-auto px-4 py-2 rounded text-sm font-bold text-muted hover:text-strong border border-line-strong disabled:opacity-50">
                  {t("Export first")}
               </button>
               <button type="button" autoFocus onClick={onCancel} disabled={deleting} className="px-4 py-2 rounded text-sm font-bold text-muted hover:text-strong disabled:opacity-50">
                  {t("Cancel")}
               </button>
               <button type="button" onClick={submit} disabled={deleting || (permanent && backups === null)} className="flex items-center gap-2 px-4 py-2 rounded bg-danger-solid hover:bg-danger-solid-hover text-on-solid text-sm font-bold disabled:opacity-50">
                  {deleting && <RefreshCw className="w-4 h-4 animate-spin" />}
                  {deleting ? t("Deleting…") : permanent ? t("Delete permanently") : t("Delete")}
               </button>
            </div>
         </DialogPanel>
      </div>
   );
}
