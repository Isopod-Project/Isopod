import { movedPorts } from "../lib/ports";
import { useCallback, useEffect, useRef, useState } from "react";
import { AlertTriangle, Archive, Check, Download, History, RefreshCw, RotateCcw, Trash2 } from "lucide-react";
import type { Disk } from "./ResourceUsage";
import type { ShowAlert, ShowConfirm, ShowToast } from "../lib/dialogs";
import type { ModText } from "../lib/modText";
import { locale, msg, rich, t } from "../lib/i18n";
import { fromBackend } from "../lib/backendTexts";

interface BackupSettings {
   enabled: boolean;
   on_start: boolean;
   interval_hours: number;
   keep: number;
   snapshot_keep: number;
}

interface BackupItem {
   name: string;
   size: number;
   created: number;
   // Snapshots only: what change they were taken before
   reason?: string;
   // Backups only: made because the server was about to start
   on_start?: boolean;
}

// How the last scheduled backup went
interface ScheduledResult {
   time: number;
   result: "created" | "unchanged" | "failed" | "no_world";
   error?: string;
   // A later backup has worked
   settled?: boolean;
}

export interface BackupFailure {
   time?: number;
   error?: string;
   // The one before a start failed, not a scheduled one
   on_start?: boolean;
}

const DEFAULT_SETTINGS: BackupSettings = { enabled: false, on_start: false, interval_hours: 24, keep: 7, snapshot_keep: 3 };

interface BackupsPanelProps {
   instanceId: string;
   isRunning: boolean;
   canDownload: boolean;
   // From the server's status, which is polled. The tab reloads when it changes.
   failure?: BackupFailure | null;
   // The disk the backups are on
   disk?: Disk;
   onBackedUp: () => void;
   // Says plugins instead of mods on a plugin server
   modText: ModText;
   showAlert: ShowAlert;
   showConfirm: ShowConfirm;
   showToast: ShowToast;
}

const INTERVAL_PRESETS = [
   { label: msg("Every hour"), hours: 1 },
   { label: msg("Every 6 hours"), hours: 6 },
   { label: msg("Every 12 hours"), hours: 12 },
   { label: msg("Daily"), hours: 24 },
   { label: msg("Weekly"), hours: 168 },
];

const formatSize = (bytes: number) => {
   if (bytes < 1024) return `${bytes} B`;
   if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
   if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
   return `${(bytes / (1024 * 1024 * 1024)).toFixed(2)} GB`;
};

const errorDetail = async (res: Response, fallback: string) => {
   try {
      const data = await res.json();
      return data.detail || fallback;
   } catch {
      return fallback;
   }
};

const formatTime = (seconds: number) => new Date(seconds * 1000).toLocaleString(locale());

export function BackupFailedBadge({ failure }: { failure?: BackupFailure | null }) {
   if (!failure) return null;
   const error = failure.error || t("unknown error"), time = failure.time ? formatTime(failure.time) : "";
   const what = failure.on_start
      ? time ? t("The backup before the start on {time} failed: {error}. See the Backups tab.", { time, error }) : t("The backup before the start failed: {error}. See the Backups tab.", { error })
      : time ? t("The scheduled backup on {time} failed: {error}. See the Backups tab.", { time, error }) : t("The scheduled backup failed: {error}. See the Backups tab.", { error });
   return (
      <span className="mt-1 flex items-center gap-1 text-[11px] font-bold text-warn bg-warn/10 border border-warn/30 rounded px-1.5 py-0.5" title={what}>
         <AlertTriangle className="w-3 h-3" />
         {t("Backup Failed")}
      </span>
   );
}

function LastScheduled({ last, enabled }: { last: ScheduledResult | null; enabled: boolean }) {
   if (last?.result === "failed") {
      return (
         <div role="status" className={`flex items-start gap-2 text-xs ${last.settled ? "text-muted" : "text-warn"}`}>
            <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-px" />
            <span className="min-w-0 [overflow-wrap:anywhere]">{t("The last scheduled backup failed on {time}: {error}", { time: formatTime(last.time), error: last.error || t("unknown error") })}{last.settled && `. ${t("A later backup has worked.")}`}</span>
         </div>
      );
   }
   let text = t("No scheduled backup has been recorded yet.");
   if (last?.result === "created") text = t("Last scheduled backup: {time}, saved.", { time: formatTime(last.time) });
   else if (last?.result === "unchanged") text = t("Last scheduled backup: {time}, skipped because the world hasn't changed since the newest backup.", { time: formatTime(last.time) });
   else if (last?.result === "no_world") text = t("There's no world to back up yet. The first backup is made once the server has created one.");
   else if (!enabled) return null;
   return <p role="status" className="text-xs text-faint">{text}</p>;
}

// Keeps what is being typed to itself, so the box can be emptied. Anything invalid goes back to the saved number.
function CountInput({ id, min, value, className, onSave }: { id: string; min: number; value: number; className: string; onSave: (value: number) => void }) {
   const [draft, setDraft] = useState<string | null>(null);
   const commit = () => {
      const typed = Number(draft);
      if (draft !== null && draft.trim() !== "" && Number.isInteger(typed) && typed >= min && typed !== value) onSave(typed);
      setDraft(null);
   };
   return (
      <input
         id={id}
         type="number"
         min={min}
         className={`${className} bg-sunken border border-line p-2.5 rounded focus:outline-none focus:border-accent-line text-body text-sm`}
         value={draft ?? value}
         onChange={(e) => setDraft(e.target.value)}
         onBlur={commit}
         onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }}
      />
   );
}

export function BackupsPanel({ modText, instanceId, isRunning, canDownload, failure, disk, onBackedUp, showAlert, showConfirm, showToast }: BackupsPanelProps) {
   const [settings, setSettings] = useState<BackupSettings>(DEFAULT_SETTINGS);
   const [backups, setBackups] = useState<BackupItem[]>([]);
   const [snapshots, setSnapshots] = useState<BackupItem[]>([]);
   const [worlds, setWorlds] = useState<string[]>([]);
   const [location, setLocation] = useState("");
   const [lastScheduled, setLastScheduled] = useState<ScheduledResult | null>(null);
   const [isLoading, setIsLoading] = useState(true);
   const [hasLoaded, setHasLoaded] = useState(false);
   const [loadError, setLoadError] = useState<string | null>(null);
   // Last schedule the server accepted, restored if a save fails
   const [savedSettings, setSavedSettings] = useState<BackupSettings>(DEFAULT_SETTINGS);
   const [saveState, setSaveState] = useState<"idle" | "saving" | "saved">("idle");
   // The newest schedule change still being saved, and the end of the queue of saves
   const unsaved = useRef<BackupSettings | null>(null);
   const lastSave = useRef<Promise<void>>(Promise.resolve());
   const [isBackingUp, setIsBackingUp] = useState(false);
   const [busyName, setBusyName] = useState<string | null>(null);

   const fetchBackups = useCallback(async () => {
      try {
         const res = await fetch(`/api/instances/${instanceId}/backups`);
         if (!res.ok) throw new Error(await errorDetail(res, t("Failed to load backups")));
         const data = await res.json();
         if (data.settings) {
            const loaded = { ...DEFAULT_SETTINGS, ...data.settings };
            if (!unsaved.current) setSettings(loaded);
            setSavedSettings(loaded);
         }
         setBackups(Array.isArray(data.backups) ? data.backups : []);
         setSnapshots(Array.isArray(data.snapshots) ? data.snapshots : []);
         setWorlds(Array.isArray(data.worlds) ? data.worlds : []);
         setLocation(data.location || "");
         setLastScheduled(data.last_scheduled || null);
         setLoadError(null);
         setHasLoaded(true);
      } catch (e) {
         setLoadError((e as Error).message);
      } finally {
         setIsLoading(false);
      }
   }, [instanceId]);

   const failedAt = failure?.time;
   useEffect(() => {
      fetchBackups();
   }, [fetchBackups, failedAt]);

   const retry = () => {
      setIsLoading(true);
      fetchBackups();
   };

   const sendSettings = async (next: BackupSettings) => {
      try {
         const res = await fetch(`/api/instances/${instanceId}/backups/settings`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(next),
         });
         if (!res.ok) throw new Error(await errorDetail(res, t("Failed to save backup settings")));
         const saved = await res.json();
         setSavedSettings(saved);
         if (unsaved.current !== next) return;
         unsaved.current = null;
         setSettings(saved);
         setSaveState("saved");
         // Lowering the snapshot limit prunes old snapshots
         if (saved.snapshot_keep !== savedSettings.snapshot_keep) await fetchBackups();
      } catch (e) {
         if (unsaved.current === next) {
            unsaved.current = null;
            setSettings(savedSettings);
            setSaveState("idle");
            // An earlier change may have been saved since
            await fetchBackups();
         }
         void showAlert((e as Error).message, t("Backup Error"));
      }
   };

   // Every schedule change is saved immediately, one after another. Each request holds the whole
   // schedule, so a slow earlier one must not arrive last or put its answer over a newer change.
   const saveSettings = (change: Partial<BackupSettings>) => {
      const next = { ...(unsaved.current ?? settings), ...change };
      unsaved.current = next;
      setSettings(next);
      setSaveState("saving");
      lastSave.current = lastSave.current.then(() => (unsaved.current === next ? sendSettings(next) : undefined));
   };

   const backupNow = async () => {
      setIsBackingUp(true);
      try {
         const res = await fetch(`/api/instances/${instanceId}/backups`, { method: "POST" });
         if (!res.ok) throw new Error(await errorDetail(res, t("Backup failed")));
         showToast(t("Backup created."));
         onBackedUp();
         await fetchBackups();
      } catch (e) {
         await showAlert((e as Error).message, t("Backup Error"));
      } finally {
         setIsBackingUp(false);
      }
   };

   const restoreBackup = async (name: string, isSnapshot: boolean) => {
      const confirmed = await showConfirm(
         isSnapshot
            ? t("Restore {name}? This puts the world, mods, config, and server settings back to how they were before the update. Everything since then is lost.", { name })
            : t("Restore {name}? This reverts the world to this backup. Everything since then is lost, so consider backing up first.", { name }),
         isSnapshot ? t("Restore Snapshot") : t("Restore Backup"),
         { confirmLabel: t("Restore"), destructive: true },
      );
      if (!confirmed) return;
      setBusyName(name);
      try {
         const res = await fetch(`/api/instances/${instanceId}/backups/${encodeURIComponent(name)}/restore`, { method: "POST" });
         if (!res.ok) throw new Error(await errorDetail(res, t("Restore failed")));
         showToast(t("Restored {name}.", { name }) + movedPorts((await res.json()).moved_ports));
      } catch (e) {
         await showAlert((e as Error).message, t("Restore Error"));
      } finally {
         setBusyName(null);
      }
   };

   const deleteBackup = async (name: string) => {
      const confirmed = await showConfirm(t("Delete {name}? This cannot be undone.", { name }), t("Delete Backup"), { confirmLabel: t("Delete"), destructive: true });
      if (!confirmed) return;
      setBusyName(name);
      try {
         const res = await fetch(`/api/instances/${instanceId}/backups/${encodeURIComponent(name)}`, { method: "DELETE" });
         if (!res.ok) throw new Error(await errorDetail(res, t("Delete failed")));
         showToast(t("Deleted {name}.", { name }));
         await fetchBackups();
      } catch (e) {
         await showAlert((e as Error).message, t("Backup Error"));
      } finally {
         setBusyName(null);
      }
   };

   const isPreset = INTERVAL_PRESETS.some(p => p.hours === settings.interval_hours);

   const renderItem = (b: BackupItem, isSnapshot: boolean) => (
      <div key={b.name} className="px-4 py-3 flex items-center justify-between gap-3 border-b border-line-soft last:border-b-0">
         <div className="min-w-0">
            {isSnapshot && <div className="text-sm text-body">{fromBackend(b.reason)}</div>}
            <div className={isSnapshot ? "text-[11px] text-muted" : "font-mono text-sm text-body"}>{new Date(b.created * 1000).toLocaleString(locale())}
               {b.on_start && <span className="ml-2 font-sans text-[11px] font-bold text-info bg-info/10 border border-info/30 rounded px-1.5 py-0.5">{t("Before a start")}</span>}
            </div>
            <div className="text-[11px] text-faint truncate" title={b.name}>{b.name} · {formatSize(b.size)}</div>
         </div>
         <div className="flex items-center gap-1.5 shrink-0">
            {canDownload && <a
               href={`/api/instances/${instanceId}/backups/${encodeURIComponent(b.name)}`}
               download
               className="p-1.5 rounded border border-line text-muted hover:text-strong hover:bg-hover transition-all"
               title={isSnapshot ? t("Download snapshot") : t("Download backup")}
            >
               <Download className="w-3.5 h-3.5" />
            </a>}
            <button
               type="button"
               onClick={() => restoreBackup(b.name, isSnapshot)}
               disabled={isRunning || busyName === b.name}
               className="flex items-center gap-1.5 px-2.5 py-1.5 rounded border border-line text-info hover:bg-info/10 transition-all disabled:opacity-50 disabled:cursor-not-allowed disabled:hover:bg-transparent text-xs font-bold"
               title={isRunning ? t("Stop the server to restore") : isSnapshot ? t("Roll back to before this update") : t("Revert the world to this backup")}
            >
               <RotateCcw className="w-3.5 h-3.5" />
               {t("Restore")}
            </button>
            <button
               type="button"
               onClick={() => deleteBackup(b.name)}
               disabled={busyName === b.name}
               className="p-1.5 rounded border border-danger/20 bg-danger/10 text-danger hover:bg-danger/20 transition-all disabled:opacity-50"
               title={isSnapshot ? t("Delete snapshot") : t("Delete backup")}
            >
               <Trash2 className="w-3.5 h-3.5" />
            </button>
         </div>
      </div>
   );

   const restoreHint = isRunning && <p className="text-xs text-warn">{t("Stop the server to restore one of these.")}</p>;

   return (
      <div className="flex flex-col h-full p-10 overflow-auto animate-in fade-in slide-in-from-bottom-4 duration-300">
         <div className="max-w-2xl mx-auto w-full space-y-10">
            <div>
               <div className="flex items-center gap-3 mb-2">
                  <Archive className="w-8 h-8 text-accent-text" />
                  <h3 className="text-2xl font-bold text-strong">{t("World Backups")}</h3>
               </div>
               <p className="text-faint text-sm">
                  {t("Schedule automatic backups of this instance's worlds. The oldest are removed once the limit is reached. You can change where backups are stored under Settings → General.")}
               </p>
               {location && (
                  <p className="text-xs text-faint mt-2">
                     {rich("Saved to <0>{location}</0>", [<span className="font-mono text-muted break-all" />], { location })}
                     {disk && <span className={disk.low ? "text-warn text-warn" : ""}> {t("· {free} free on this disk", { free: formatSize(disk.free) })}</span>}
                  </p>
               )}
            </div>

            {loadError && (
               <div role="alert" className="bg-danger/5 border border-danger/30 rounded-lg p-4 flex items-center justify-between gap-4">
                  <div className="min-w-0 text-sm text-danger [overflow-wrap:anywhere]">
                     <span className="font-bold">{t("Couldn't load the backups.")}</span> {loadError}
                  </div>
                  <button
                     type="button"
                     onClick={retry}
                     disabled={isLoading}
                     className="shrink-0 flex items-center gap-1.5 px-3 py-1.5 rounded border border-line text-soft hover:text-strong hover:bg-hover transition-all disabled:opacity-50 text-xs font-bold"
                  >
                     <RefreshCw className={`w-3.5 h-3.5 ${isLoading ? "animate-spin" : ""}`} />
                     {t("Retry")}
                  </button>
               </div>
            )}

            {!hasLoaded ? (
               !loadError && <div className="p-8 text-center text-faint italic text-sm">{t("Loading backups...")}</div>
            ) : (<>
            {/* Schedule */}
            <div className="bg-surface border border-line rounded-lg p-6 space-y-5">
               <label className="flex items-center justify-between cursor-pointer">
                  <div>
                     <div className="text-sm font-bold text-strong">{t("Automatic backups")}</div>
                     <div className="text-xs text-faint">{t("Back up the world on a schedule while Isopod is running.")}</div>
                  </div>
                  <input
                     type="checkbox"
                     aria-label={t("Automatic backups")}
                     className="w-5 h-5 accent-accent-line"
                     checked={settings.enabled}
                     onChange={(e) => saveSettings({ enabled: e.target.checked })}
                  />
               </label>

               <div className="grid grid-cols-2 gap-4">
                  <div>
                     <label htmlFor="backup-interval" className="block text-xs font-bold text-muted uppercase tracking-widest mb-2">{t("Frequency")}</label>
                     <select
                        id="backup-interval"
                        className="w-full bg-sunken border border-line p-2.5 rounded focus:outline-none focus:border-accent-line text-body text-sm"
                        value={settings.interval_hours}
                        onChange={(e) => saveSettings({ interval_hours: Number(e.target.value) })}
                     >
                        {!isPreset && <option value={settings.interval_hours}>{t("Every {interval_hours} hours", { interval_hours: settings.interval_hours })}</option>}
                        {INTERVAL_PRESETS.map(p => (
                           <option key={p.hours} value={p.hours}>{t(p.label)}</option>
                        ))}
                     </select>
                  </div>
                  <div>
                     <label htmlFor="backup-keep" className="block text-xs font-bold text-muted uppercase tracking-widest mb-2">{t("Backups to keep")}</label>
                     <CountInput id="backup-keep" min={1} className="w-full" value={settings.keep} onSave={(keep) => saveSettings({ keep })} />
                  </div>
               </div>

               <LastScheduled last={lastScheduled} enabled={settings.enabled} />

               <label className="flex items-center justify-between gap-4 cursor-pointer pt-5 border-t border-line">
                  <div>
                     <div className="text-sm font-bold text-strong">{t("Back up on start")}</div>
                     <div className="text-xs text-faint">{t("Back up the world each time you start the server, right before it loads. Skipped if the newest backup is less than 10 minutes old or the world hasn't changed. These count toward the backups to keep.")}</div>
                  </div>
                  <input
                     type="checkbox"
                     aria-label={t("Back up on start")}
                     className="w-5 h-5 shrink-0 accent-accent-line"
                     checked={settings.on_start}
                     onChange={(e) => saveSettings({ on_start: e.target.checked })}
                  />
               </label>
               {failure?.on_start && (
                  <div role="status" className="flex items-start gap-2 text-xs text-warn">
                     <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-px" />
                     <span className="min-w-0 [overflow-wrap:anywhere]">{failure.time ? t("A backup before starting failed on {time}: {error}", { time: formatTime(failure.time), error: failure.error || t("unknown error") })
                        : t("A backup before starting failed: {error}", { error: failure.error || t("unknown error") })}</span>
                  </div>
               )}

               <div className="flex justify-end h-4 text-xs text-faint" aria-live="polite">
                  {saveState === "saving" && (
                     <span className="flex items-center gap-1.5"><RefreshCw className="w-3 h-3 animate-spin" /> {t("Saving…")}</span>
                  )}
                  {saveState === "saved" && (
                     <span className="flex items-center gap-1.5 text-ok"><Check className="w-3 h-3" /> {t("Saved")}</span>
                  )}
               </div>
            </div>

            {/* Backup list */}
            <div className="space-y-3">
               <div className="flex items-center justify-between">
                  <div>
                     <h4 className="text-sm font-bold text-strong">{t("Saved backups")}</h4>
                     <p className="text-xs text-faint">
                        {worlds.length > 0 ? t("Worlds included: {worlds}", { worlds: worlds.join(", ") }) : t("No world folders found yet. Start the server once to generate the world.")}
                     </p>
                  </div>
                  <button
                     type="button"
                     onClick={backupNow}
                     disabled={isBackingUp || worlds.length === 0}
                     className="px-4 py-2 bg-ok/10 hover:bg-ok/20 text-ok border border-ok/20 rounded-lg font-bold text-xs transition-all flex items-center gap-2 shrink-0 whitespace-nowrap disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                     <Archive className={`w-3.5 h-3.5 ${isBackingUp ? "anim-pulse-stepped" : ""}`} />
                     {isBackingUp ? t("Backing up...") : t("Back Up Now")}
                  </button>
               </div>

               {backups.length > 0 && restoreHint}

               <div className="bg-surface border border-line rounded-lg overflow-hidden">
                  {backups.length === 0 ? (
                     <div className="p-8 text-center text-faint italic text-sm">{loadError ? t("Unknown until the list loads.") : t("No backups yet.")}</div>
                  ) : (
                     backups.map(b => renderItem(b, false))
                  )}
               </div>
            </div>

            {/* Pre-update snapshots */}
            <div className="space-y-3">
               <div className="flex max-sm:flex-wrap items-end justify-between gap-4">
                  <div>
                     <h4 className="text-sm font-bold text-strong flex items-center gap-2"><History className="w-4 h-4 text-accent-text" /> {t("Pre-update snapshots")}</h4>
                     <p className="text-xs text-faint">
                        {modText("Taken automatically before you change the Minecraft version, loader, or mods. A snapshot holds the world, mods, config, and server settings, so restoring it undoes the whole update.")}
                     </p>
                  </div>
                  <div className="shrink-0">
                     <label htmlFor="snapshot-keep" className="block text-xs font-bold text-muted uppercase tracking-widest mb-2 whitespace-nowrap">{t("Snapshots to keep")}</label>
                     <CountInput id="snapshot-keep" min={0} className="w-28" value={settings.snapshot_keep} onSave={(snapshot_keep) => saveSettings({ snapshot_keep })} />
                  </div>
               </div>
               {savedSettings.snapshot_keep === 0 && (
                  <p className="text-xs text-warn">{t("Snapshots are off. Set a number above 0 to take them again.")}</p>
               )}

               {snapshots.length > 0 && restoreHint}

               <div className="bg-surface border border-line rounded-lg overflow-hidden">
                  {snapshots.length === 0 ? (
                     <div className="p-8 text-center text-faint italic text-sm">{loadError ? t("Unknown until the list loads.") : t("No snapshots yet.")}</div>
                  ) : (
                     snapshots.map(b => renderItem(b, true))
                  )}
               </div>
            </div>
            </>)}
         </div>
      </div>
   );
}
