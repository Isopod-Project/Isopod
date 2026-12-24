import { useRef, useState } from "react";
import { CheckCircle2, Download, ExternalLink, Upload } from "lucide-react";
import { useAuth } from "../lib/auth";
import type { ShowAlert, ShowToast } from "../lib/dialogs";

export interface ManualDownload {
   name: string;
   file: string;
   url: string;
   /** Whether the file is in the server's downloads folder */
   added: boolean;
}

/** The mods of a CurseForge pack whose authors don't allow automated downloads, with their pages and a way to add the files. */
export function ManualDownloads({ instanceId, mods, onAdded, showAlert, showToast }: {
   instanceId: string;
   mods: ManualDownload[];
   onAdded: () => Promise<void>;
   showAlert: ShowAlert;
   showToast: ShowToast;
}) {
   const { can } = useAuth();
   const [isUploading, setIsUploading] = useState(false);
   const input = useRef<HTMLInputElement>(null);
   const missing = mods.filter(m => !m.added).length;

   const upload = async (chosen: File[]) => {
      const files = chosen.filter(f => mods.some(m => m.file === f.name));
      const others = chosen.filter(f => !files.includes(f)).map(f => f.name);
      setIsUploading(true);
      try {
         if (files.length) {
            const form = new FormData();
            files.forEach(f => form.append("files", f));
            form.append("path", "data/downloads");
            const res = await fetch(`/api/instances/${instanceId}/files/upload`, { method: "POST", body: form });
            if (!res.ok) {
               const body = await res.json().catch(() => null);
               throw new Error(typeof body?.detail === "string" ? body.detail : "The files couldn't be uploaded.");
            }
            showToast(files.length === 1 ? `Added ${files[0].name}.` : `Added ${files.length} files.`);
            await onAdded();
         }
         if (others.length) {
            await showAlert(`Not in the list, so not added:\n\n${others.join("\n")}\n\nThe server needs exactly the files listed, with the same names. If your browser changed a name, for example by adding (1), change it back first.`, "Other Files");
         }
      } catch (e) {
         await showAlert((e as Error).message, "Upload Error");
      } finally {
         setIsUploading(false);
      }
   };

   return (
      <section aria-label="Mods to download by hand" className="bg-warn/5 border border-warn/30 rounded-lg p-4 space-y-3">
         <div className="flex items-center gap-2">
            <Download className="w-4 h-4 text-warn" />
            <h4 className="text-sm font-bold text-strong">{mods.length === 1 ? "1 mod has" : `${mods.length} mods have`} to be downloaded by hand</h4>
         </div>
         <p className="text-xs text-soft">
            {mods.length === 1 ? "Its author doesn't" : "Their authors don't"} allow automated downloads, so the pack can't install {mods.length === 1 ? "it" : "them"} by itself.
            Open each page, download the file, and add it here. Then start the server.
         </p>
         <ul className="space-y-2">
            {mods.map(m => (
               <li key={m.file} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5 border border-line-soft rounded-md p-3 bg-inset">
                  <div className="min-w-0">
                     <div className="text-sm font-bold text-strong break-words">{m.name}</div>
                     <div className="text-xs font-mono text-muted break-all">{m.file}</div>
                  </div>
                  <div className="flex items-center gap-3 text-xs font-bold">
                     {m.added && <span className="flex items-center gap-1 text-ok"><CheckCircle2 className="w-3.5 h-3.5" /> Added</span>}
                     <a href={m.url} target="_blank" rel="noreferrer" aria-label={`Download page of ${m.name}`} className="flex items-center gap-1 text-accent-text hover:underline">
                        Download page <ExternalLink className="w-3.5 h-3.5" />
                     </a>
                  </div>
               </li>
            ))}
         </ul>
         {can(instanceId, "files") ? (
            <div className="flex flex-wrap items-center gap-3">
               <input ref={input} type="file" multiple accept=".jar,.zip" aria-label="Downloaded files" className="hidden"
                  onChange={e => { const chosen = [...(e.target.files ?? [])]; e.target.value = ""; if (chosen.length) void upload(chosen); }} />
               <button type="button" disabled={isUploading} onClick={() => input.current?.click()}
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded bg-accent-line/10 hover:bg-accent-line/20 border border-accent-line/40 text-accent-text text-xs font-bold transition-colors disabled:opacity-40">
                  <Upload className="w-3.5 h-3.5" /> {isUploading ? "Adding..." : "Add downloaded files"}
               </button>
               <span role="status" className="text-xs text-muted">
                  {missing ? `${missing} still missing` : "All files are here. Start the server to go on."}
               </span>
            </div>
         ) : (
            <p className="text-xs text-muted">Adding them needs the Files permission. Ask whoever manages this Isopod.</p>
         )}
      </section>
   );
}
