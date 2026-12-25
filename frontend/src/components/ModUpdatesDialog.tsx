import { useState } from "react";
import { AlertTriangle, ArrowRight, Box, Check, ChevronRight, ExternalLink, RefreshCw, X } from "lucide-react";
import { DialogPanel } from "./DialogPanel";
import { HelpButton } from "./HelpButton";
import { Markdown } from "./Markdown";
import { RequestError } from "../lib/request";
import type { ModUpdate, UpdateCheck, UpdateJob } from "./useModUpdates";
import type { ModText } from "../lib/modText";
import { locale, t } from "../lib/i18n";
import { fromBackend } from "../lib/backendTexts";

interface Props {
   check: UpdateCheck;
   job: UpdateJob | null;
   isRunning: boolean;
   /** Says plugins instead of mods on a plugin server */
   modText: ModText;
   onApply: (filenames: string[]) => Promise<void>;
   /** Goes from how it went back to the list */
   onBack: () => void;
   onClose: () => void;
}

function Note({ warn, children }: { warn?: boolean; children: React.ReactNode }) {
   return (
      <p className={`text-xs flex items-start gap-1.5 ${warn ? "text-warn" : "text-muted"}`}>
         {warn && <AlertTriangle aria-hidden className="w-3.5 h-3.5 shrink-0 mt-px" />}
         <span className="min-w-0 break-words">{children}</span>
      </p>
   );
}

function UpdateRow({ update, checked, disabled, onCheck, modText }: { update: ModUpdate; checked: boolean; disabled: boolean; onCheck: (checked: boolean) => void; modText: Props["modText"] }) {
   const [open, setOpen] = useState(false);
   const site = update.provider === "curseforge" ? "CurseForge" : "Modrinth";
   return (
      <li className="px-4 py-3 flex items-start gap-3">
         <input
            type="checkbox"
            checked={checked}
            disabled={disabled || !!update.blocked}
            onChange={(e) => onCheck(e.target.checked)}
            aria-label={t("Update {name}", { name: update.name })}
            className="mt-2 w-4 h-4 shrink-0 accent-accent-line cursor-pointer disabled:cursor-not-allowed"
         />
         <div className="w-8 h-8 shrink-0 rounded bg-raised border border-line overflow-hidden flex items-center justify-center phone:hidden">
            {update.icon_url ? <img src={update.icon_url} alt="" className="w-full h-full object-cover" /> : <Box className="w-4 h-4 text-faint" />}
         </div>
         <div className="flex-1 min-w-0 space-y-1">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-sm">
               <span className="font-bold text-strong break-words min-w-0">{update.name}</span>
               {!update.enabled && <span className="text-[11px] text-faint">{t("Turned off")}</span>}
               {update.version_type !== "release" && (
                  <span className="text-[11px] font-bold uppercase tracking-wider border rounded px-1.5 py-px text-warn border-warn/30">{update.version_type}</span>
               )}
            </div>
            <div className="font-mono text-xs flex flex-wrap items-center gap-1.5">
               <span className="text-muted break-all">{update.current}</span>
               <ArrowRight aria-label={t("to")} className="w-3 h-3 text-faint shrink-0" />
               <span className="text-ok font-bold break-all">{update.latest}</span>
            </div>
            {update.blocked && <Note warn>{update.blocked}</Note>}
            {update.conflicts.length > 0 && <Note warn>{t("Its authors say it doesn't work with {conflicts}, which you have installed.", { conflicts: update.conflicts.join(", ") })}</Note>}
            {update.turned_off.length > 0 && <Note warn>{t("It now needs {mods}, which is turned off.", { mods: update.turned_off.join(", ") })}</Note>}
            {update.newer.map(n => (
               <Note key={n.name} warn>{t("Made for {name} {version}, and you have {installed}.", { name: n.name, version: n.version, installed: n.installed })}{n.can_update && ` ${t("Update {name} too.", { name: n.name })}`}</Note>
            ))}
            {update.needs.length > 0 && <Note>{t("Also installs {mods}, which it now needs.", { mods: update.needs.map(n => `${n.name} ${n.version}`).join(", ") })}</Note>}
            {update.needs_later.length > 0 && <Note>{t("Before you turn it on again, add {mods}, which it now needs.", { mods: update.needs_later.join(", ") })}</Note>}
            {update.dropped.length > 0 && <Note>{modText("It no longer needs {names}. Other mods may.", { names: update.dropped.join(", ") })}</Note>}
            {update.pinned && <Note>{t("It's held at {current}. After the update it's held at the new version.", { current: update.current })}</Note>}
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
               {update.changelog && (
                  <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} aria-label={t("What's new in {name} {latest}", { name: update.name, latest: update.latest })} className="flex items-center gap-1 text-muted hover:text-strong transition-colors">
                     <ChevronRight className={`w-3.5 h-3.5 transition-transform ${open ? "rotate-90" : ""}`} /> {t("What's New")}
                  </button>
               )}
               {update.url && /^https:\/\//.test(update.url) && (
                  <a href={update.url} target="_blank" rel="noopener noreferrer" aria-label={t("{name} on {site}", { name: update.name, site })} className="flex items-center gap-1 text-info hover:underline">
                     {t("View on {site}", { site })} <ExternalLink className="w-3 h-3" />
                  </a>
               )}
               {update.date && <span className="text-faint">{new Date(update.date).toLocaleDateString(locale())}</span>}
            </div>
            {open && (
               <div className="max-h-60 overflow-y-auto scrollbar-custom text-xs text-soft bg-inset border border-line rounded p-3 space-y-2 break-words">
                  <Markdown text={update.changelog} />
               </div>
            )}
         </div>
      </li>
   );
}

function progressText(job: UpdateJob): string {
   if (job.step === "backup") return t("Taking a snapshot...");
   if (job.step === "install") return t("Putting the new files in place...");
   return job.name ? t("Downloading {name} ({done} of {total})...", { name: job.name, done: Math.min(job.done + 1, job.total), total: job.total }) : t("Downloading...");
}

function Result({ job }: { job: UpdateJob }) {
   return (
      <div className="p-4 space-y-4 text-sm">
         {job.error && <p role="alert" className="text-danger flex items-start gap-2"><X className="w-4 h-4 shrink-0 mt-0.5" /><span>{job.error}</span></p>}
         {job.updated.length > 0 && (
            <div>
               <h4 className="font-bold text-ok mb-1">{t("Updated")}</h4>
               <ul className="space-y-0.5 text-xs text-soft">
                  {job.updated.map(u => <li key={u.name} className="break-words"><Check aria-hidden className="inline w-3.5 h-3.5 text-ok mr-1" />{u.name} {u.from} → {u.to}</li>)}
                  {job.added.map(name => <li key={name}><Check aria-hidden className="inline w-3.5 h-3.5 text-ok mr-1" />{t("{name} (new)", { name })}</li>)}
               </ul>
            </div>
         )}
         {job.failed.length > 0 && (
            <div role="alert">
               <h4 className="font-bold text-danger mb-1">{t("Not updated")}</h4>
               <ul className="space-y-1 text-xs text-soft">
                  {job.failed.map(f => <li key={f.name} className="break-words"><strong className="text-strong">{f.name}</strong>: {f.reason}</li>)}
               </ul>
            </div>
         )}
      </div>
   );
}

/** The newer versions a check found, to pick from, and how installing them goes. */
export function ModUpdatesDialog({ check, job, isRunning, modText, onApply, onBack, onClose }: Props) {
   // One that may break something is only updated if someone ticks it
   const [unticked, setUnticked] = useState<Set<string>>(() => new Set(check.updates.filter(u => u.conflicts.length > 0).map(u => u.filename)));
   const [isStarting, setIsStarting] = useState(false);
   const [error, setError] = useState("");
   const isUpdating = !!job?.running;
   const result = job && !job.running ? job : null;
   const possible = check.updates.filter(u => !u.blocked);
   const chosen = possible.filter(u => !unticked.has(u.filename));

   const tick = (names: string[], on: boolean) => setUnticked(prev => {
      const next = new Set(prev);
      for (const name of names) {
         if (on) next.delete(name);
         else next.add(name);
      }
      return next;
   });

   const start = async () => {
      setIsStarting(true);
      setError("");
      try {
         await onApply(chosen.map(u => u.filename));
      } catch (e) {
         setError(e instanceof RequestError ? e.message : t("Something went wrong. Try again."));
      } finally {
         setIsStarting(false);
      }
   };

   const allChosen = chosen.length === possible.length;
   return (
      <div className="fixed inset-0 z-[1500] flex items-center justify-center bg-overlay backdrop-blur-sm p-4">
         <DialogPanel labelledBy="mod-updates-title" onEscape={onClose} className="w-full max-w-2xl max-h-[85dvh] flex flex-col bg-raised border border-line rounded-lg shadow-2xl overflow-hidden">
            <div className="px-5 py-4 border-b border-line flex items-center gap-3">
               <div className="flex-1 min-w-0">
                  <h3 id="mod-updates-title" className="text-lg font-bold text-strong">{modText("Mod Updates")}</h3>
                  <p className="text-xs text-muted">
                     {result ? (isRunning && result.updated.length > 0 ? t("Restart the server to load the new versions.") : "")
                        : check.updates.length > 0 ? t("Newer versions for Minecraft {mc_version}.", { mc_version: check.mc_version }) : modText("No newer versions for Minecraft {version}. Mods checked: {count}.", { version: check.mc_version, count: check.checked })}
                  </p>
               </div>
               <HelpButton topic="mod-updates" />
               <button type="button" onClick={onClose} aria-label={t("Close")} className="p-1.5 rounded text-muted hover:text-strong hover:bg-hover"><X className="w-5 h-5" /></button>
            </div>

            <div className="flex-1 min-h-0 overflow-y-auto scrollbar-custom bg-panel">
               {result ? <Result job={result} /> : (
                  <>
                     {possible.length > 1 && (
                        <label className="px-4 py-2 flex items-center gap-3 text-xs text-muted border-b border-line-soft bg-surface cursor-pointer">
                           <input
                              type="checkbox"
                              className="w-4 h-4 accent-accent-line"
                              disabled={isUpdating}
                              checked={allChosen}
                              ref={(box) => { if (box) box.indeterminate = !allChosen && chosen.length > 0; }}
                              onChange={(e) => tick(possible.map(u => u.filename), e.target.checked)}
                           />
                           {t("Select all")}
                        </label>
                     )}
                     <ul className="divide-y divide-line-soft">
                        {check.updates.map(update => (
                           <UpdateRow key={update.filename} update={update} modText={modText} disabled={isUpdating} checked={!update.blocked && !unticked.has(update.filename)} onCheck={(on) => tick([update.filename], on)} />
                        ))}
                     </ul>
                     {check.skipped.length > 0 && (
                        <details className="px-4 py-3 text-xs text-muted border-t border-line-soft" open={check.updates.length === 0}>
                           <summary className="cursor-pointer font-bold text-soft">{t("Not checked ({n})", { n: check.skipped.length })}</summary>
                           <ul className="mt-2 space-y-1">
                              {check.skipped.map(s => <li key={s.filename} className="break-words"><strong className="text-soft">{s.name}</strong>: {fromBackend(s.reason)}</li>)}
                           </ul>
                        </details>
                     )}
                  </>
               )}
            </div>

            <div className="px-5 py-3 bg-surface border-t border-line flex flex-wrap items-center justify-end gap-3">
               {isUpdating ? (
                  <div className="flex-1 min-w-48" role="status">
                     <p className="text-xs text-soft mb-1.5 truncate">{progressText(job)}</p>
                     <div role="progressbar" aria-label={modText("Mod update progress")} aria-valuemin={0} aria-valuemax={job.total} aria-valuenow={job.done} className="h-1.5 rounded-full bg-control overflow-hidden">
                        <div className="h-full bg-accent transition-all duration-300" style={{ width: `${job.total ? (job.done / job.total) * 100 : 0}%` }} />
                     </div>
                  </div>
               ) : error ? <p role="alert" className="flex-1 min-w-48 text-xs text-danger">{error}</p>
                  : !result && possible.length > 0 && <p className="flex-1 min-w-48 text-xs text-faint">{isRunning ? t("The server loads them the next time it starts.") : ""}</p>}
               <button type="button" onClick={result && check.updates.length > 0 ? onBack : onClose} className="px-4 py-2 text-xs font-bold text-muted hover:text-strong transition-colors">
                  {result && check.updates.length > 0 ? t("Back to the List") : isUpdating ? t("Hide") : t("Close")}
               </button>
               {!result && possible.length > 0 && (
                  <button
                     type="button"
                     onClick={() => void start()}
                     disabled={isUpdating || isStarting || chosen.length === 0}
                     className="flex items-center gap-2 px-4 py-2 rounded bg-accent hover:bg-accent-hover text-on-solid font-bold text-xs transition-all disabled:opacity-60 disabled:cursor-not-allowed"
                  >
                     {(isUpdating || isStarting) && <RefreshCw className="w-3.5 h-3.5 animate-spin" />}
                     {isUpdating ? t("Updating...") : allChosen ? t("Update All ({n})", { n: chosen.length }) : t("Update Selected ({n})", { n: chosen.length })}
                  </button>
               )}
            </div>
         </DialogPanel>
      </div>
   );
}
