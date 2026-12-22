import { useCallback, useEffect, useRef, useState } from "react";
import { AlertTriangle, Archive, Check, Download, History, RefreshCw, RotateCcw, Trash2 } from "lucide-react";
import type { Disk } from "./ResourceUsage";

interface BackupSettings {
   enabled: boolean;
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
}

// How the last scheduled backup went
interface ScheduledResult {
   time: number;
   result: "created" | "unchanged" | "failed" | "no_world";
   error?: string;
   // A manual backup has worked since the failure
   settled?: boolean;
}

export interface BackupFailure {
   time?: number;
   error?: string;
}

const DEFAULT_SETTINGS: BackupSettings = { enabled: false, interval_hours: 24, keep: 7, snapshot_keep: 3 };

interface BackupsPanelProps {
   instanceId: string;
   isRunning: boolean;
   // From the server's status, which is polled. The tab reloads when it changes.
   failure?: BackupFailure | null;
   // The disk the backups are on
   disk?: Disk;
   onBackedUp: () => void;
   showAlert: (message: string, title?: string) => Promise<void>;
   showConfirm: (message: string, title?: string) => Promise<boolean>;
}

const INTERVAL_PRESETS = [
   { label: "Every hour", hours: 1 },
   { label: "Every 6 hours", hours: 6 },
   { label: "Every 12 hours", hours: 12 },
   { label: "Daily", hours: 24 },
   { label: "Weekly", hours: 168 },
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

const formatTime = (seconds: number) => new Date(seconds * 1000).toLocaleString();

export function BackupFailedBadge({ failure }: { failure?: BackupFailure | null }) {
   if (!failure) return null;
   const when = failure.time ? ` on ${formatTime(failure.time)}` : "";
   return (
      <span className="mt-1 flex items-center gap-1 text-[10px] font-bold text-amber-400 bg-amber-500/10 border border-amber-500/30 rounded px-1.5 py-0.5" title={`The scheduled backup${when} failed: ${failure.error || "unknown error"}. See the Backups tab.`}>
         <AlertTriangle className="w-3 h-3" />
         Backup Failed
      </span>
   );
}

function LastScheduled({ last, enabled }: { last: ScheduledResult | null; enabled: boolean }) {
   if (last?.result === "failed") {
      return (
         <div role="status" className={`flex items-start gap-2 text-xs ${last.settled ? "text-neutral-400" : "text-amber-400"}`}>
            <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-px" />
            <span className="min-w-0 [overflow-wrap:anywhere]">The last scheduled backup failed on {formatTime(last.time)}: {last.error || "unknown error"}{last.settled && ". A manual backup has worked since."}</span>
         </div>
      );
   }
   let text = "No scheduled backup has been recorded yet.";
   if (last?.result === "created") text = `Last scheduled backup: ${formatTime(last.time)}, saved.`;
   else if (last?.result === "unchanged") text = `Last scheduled backup: ${formatTime(last.time)}, skipped because the world hasn't changed since the newest backup.`;
   else if (last?.result === "no_world") text = "There's no world to back up yet. The first backup is made once the server has created one.";
   else if (!enabled) return null;
   return <p role="status" className="text-xs text-neutral-500">{text}</p>;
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
         className={`${className} bg-[#141414] border border-[#3A3A3A] p-2.5 rounded focus:outline-none focus:border-[#3E8ED0] text-[#E0E0E0] text-sm`}
         value={draft ?? value}
         onChange={(e) => setDraft(e.target.value)}
         onBlur={commit}
         onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }}
      />
   );
}

export function BackupsPanel({ instanceId, isRunning, failure, disk, onBackedUp, showAlert, showConfirm }: BackupsPanelProps) {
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
         if (!res.ok) throw new Error(await errorDetail(res, "Failed to load backups"));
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
         if (!res.ok) throw new Error(await errorDetail(res, "Failed to save backup schedule"));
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
         void showAlert((e as Error).message, "Backup Error");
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
         if (!res.ok) throw new Error(await errorDetail(res, "Backup failed"));
         onBackedUp();
         await fetchBackups();
      } catch (e) {
         await showAlert((e as Error).message, "Backup Error");
      } finally {
         setIsBackingUp(false);
      }
   };

   const restoreBackup = async (name: string, isSnapshot: boolean) => {
      const confirmed = await showConfirm(
         isSnapshot
            ? `Restore ${name}? This puts the world, mods, config, and server settings back to how they were before the update. Everything since then is lost.`
            : `Restore ${name}? This reverts the world to this backup. Everything since then is lost, so consider backing up first.`,
         isSnapshot ? "Restore Snapshot" : "Restore Backup",
      );
      if (!confirmed) return;
      setBusyName(name);
      try {
         const res = await fetch(`/api/instances/${instanceId}/backups/${encodeURIComponent(name)}/restore`, { method: "POST" });
         if (!res.ok) throw new Error(await errorDetail(res, "Restore failed"));
         await showAlert(`Restored ${name}.`, "Backups");
      } catch (e) {
         await showAlert((e as Error).message, "Restore Error");
      } finally {
         setBusyName(null);
      }
   };

   const deleteBackup = async (name: string) => {
      const confirmed = await showConfirm(`Delete ${name}? This cannot be undone.`, "Delete Backup");
      if (!confirmed) return;
      setBusyName(name);
      try {
         const res = await fetch(`/api/instances/${instanceId}/backups/${encodeURIComponent(name)}`, { method: "DELETE" });
         if (!res.ok) throw new Error(await errorDetail(res, "Delete failed"));
         await fetchBackups();
      } catch (e) {
         await showAlert((e as Error).message, "Backup Error");
      } finally {
         setBusyName(null);
      }
   };

   const isPreset = INTERVAL_PRESETS.some(p => p.hours === settings.interval_hours);

   const renderItem = (b: BackupItem, isSnapshot: boolean) => (
      <div key={b.name} className="px-4 py-3 flex items-center justify-between gap-3 border-b border-[#2D2D2D] last:border-b-0">
         <div className="min-w-0">
            {isSnapshot && <div className="text-sm text-[#E0E0E0]">{b.reason}</div>}
            <div className={isSnapshot ? "text-[11px] text-neutral-400" : "font-mono text-sm text-[#E0E0E0]"}>{new Date(b.created * 1000).toLocaleString()}</div>
            <div className="text-[11px] text-neutral-500 truncate" title={b.name}>{b.name} · {formatSize(b.size)}</div>
         </div>
         <div className="flex items-center gap-1.5 shrink-0">
            <a
               href={`/api/instances/${instanceId}/backups/${encodeURIComponent(b.name)}`}
               download
               className="p-1.5 rounded border border-[#3A3A3A] text-neutral-400 hover:text-white hover:bg-[#323232] transition-all"
               title={isSnapshot ? "Download snapshot" : "Download backup"}
            >
               <Download className="w-3.5 h-3.5" />
            </a>
            <button
               type="button"
               onClick={() => restoreBackup(b.name, isSnapshot)}
               disabled={isRunning || busyName === b.name}
               className="flex items-center gap-1.5 px-2.5 py-1.5 rounded border border-[#3A3A3A] text-sky-400 hover:bg-sky-500/10 transition-all disabled:opacity-50 disabled:cursor-not-allowed disabled:hover:bg-transparent text-xs font-bold"
               title={isRunning ? "Stop the server to restore" : isSnapshot ? "Roll back to before this update" : "Revert the world to this backup"}
            >
               <RotateCcw className="w-3.5 h-3.5" />
               Restore
            </button>
            <button
               type="button"
               onClick={() => deleteBackup(b.name)}
               disabled={busyName === b.name}
               className="p-1.5 rounded border border-red-500/20 bg-[#3D2525]/30 text-red-400 hover:bg-red-500/20 transition-all disabled:opacity-50"
               title={isSnapshot ? "Delete snapshot" : "Delete backup"}
            >
               <Trash2 className="w-3.5 h-3.5" />
            </button>
         </div>
      </div>
   );

   const restoreHint = isRunning && <p className="text-xs text-amber-400">Stop the server to restore one of these.</p>;

   return (
      <div className="flex flex-col h-full p-10 overflow-auto animate-in fade-in slide-in-from-bottom-4 duration-300">
         <div className="max-w-2xl mx-auto w-full space-y-10">
            <div>
               <div className="flex items-center gap-3 mb-2">
                  <Archive className="w-8 h-8 text-[#3E8ED0]" />
                  <h3 className="text-2xl font-bold text-white">World Backups</h3>
               </div>
               <p className="text-neutral-500 text-sm">
                  Schedule automatic backups of this instance's worlds. The oldest are removed once the limit is reached.
                  You can change where backups are stored under Settings &rarr; General.
               </p>
               {location && (
                  <p className="text-xs text-neutral-500 mt-2">
                     Saved to <span className="font-mono text-neutral-400 break-all">{location}</span>
                     {disk && <span className={disk.low ? "text-amber-400 message-warning" : ""}> · {formatSize(disk.free)} free on this disk</span>}
                  </p>
               )}
            </div>

            {loadError && (
               <div role="alert" className="bg-red-500/5 border border-red-500/30 rounded-lg p-4 flex items-center justify-between gap-4">
                  <div className="min-w-0 text-sm text-red-300 [overflow-wrap:anywhere]">
                     <span className="font-bold">Couldn't load the backups.</span> {loadError}
                  </div>
                  <button
                     type="button"
                     onClick={retry}
                     disabled={isLoading}
                     className="shrink-0 flex items-center gap-1.5 px-3 py-1.5 rounded border border-[#3A3A3A] text-neutral-300 hover:text-white hover:bg-[#323232] transition-all disabled:opacity-50 text-xs font-bold"
                  >
                     <RefreshCw className={`w-3.5 h-3.5 ${isLoading ? "animate-spin" : ""}`} />
                     Retry
                  </button>
               </div>
            )}

            {!hasLoaded ? (
               !loadError && <div className="p-8 text-center text-neutral-500 italic text-sm">Loading backups...</div>
            ) : (<>
            {/* Schedule */}
            <div className="bg-[#242424] border border-[#3A3A3A] rounded-lg p-6 space-y-5">
               <label className="flex items-center justify-between cursor-pointer">
                  <div>
                     <div className="text-sm font-bold text-white">Automatic backups</div>
                     <div className="text-xs text-neutral-500">Back up the world on a schedule while Isopod is running.</div>
                  </div>
                  <input
                     type="checkbox"
                     aria-label="Automatic backups"
                     className="w-5 h-5 accent-[#3E8ED0]"
                     checked={settings.enabled}
                     onChange={(e) => saveSettings({ enabled: e.target.checked })}
                  />
               </label>

               <div className="grid grid-cols-2 gap-4">
                  <div>
                     <label htmlFor="backup-interval" className="block text-xs font-bold text-neutral-400 uppercase tracking-widest mb-2">Frequency</label>
                     <select
                        id="backup-interval"
                        className="w-full bg-[#141414] border border-[#3A3A3A] p-2.5 rounded focus:outline-none focus:border-[#3E8ED0] text-[#E0E0E0] text-sm"
                        value={settings.interval_hours}
                        onChange={(e) => saveSettings({ interval_hours: Number(e.target.value) })}
                     >
                        {!isPreset && <option value={settings.interval_hours}>Every {settings.interval_hours} hours</option>}
                        {INTERVAL_PRESETS.map(p => (
                           <option key={p.hours} value={p.hours}>{p.label}</option>
                        ))}
                     </select>
                  </div>
                  <div>
                     <label htmlFor="backup-keep" className="block text-xs font-bold text-neutral-400 uppercase tracking-widest mb-2">Backups to keep</label>
                     <CountInput id="backup-keep" min={1} className="w-full" value={settings.keep} onSave={(keep) => saveSettings({ keep })} />
                  </div>
               </div>

               <LastScheduled last={lastScheduled} enabled={settings.enabled} />

               <div className="flex justify-end h-4 text-xs text-neutral-500" aria-live="polite">
                  {saveState === "saving" && (
                     <span className="flex items-center gap-1.5"><RefreshCw className="w-3 h-3 animate-spin" /> Saving…</span>
                  )}
                  {saveState === "saved" && (
                     <span className="flex items-center gap-1.5 text-emerald-400"><Check className="w-3 h-3" /> Schedule saved</span>
                  )}
               </div>
            </div>

            {/* Backup list */}
            <div className="space-y-3">
               <div className="flex items-center justify-between">
                  <div>
                     <h4 className="text-sm font-bold text-white">Saved backups</h4>
                     <p className="text-xs text-neutral-500">
                        {worlds.length > 0 ? `Worlds included: ${worlds.join(", ")}` : "No world folders found yet. Start the server once to generate the world."}
                     </p>
                  </div>
                  <button
                     type="button"
                     onClick={backupNow}
                     disabled={isBackingUp || worlds.length === 0}
                     className="px-4 py-2 bg-emerald-500/10 hover:bg-emerald-500/20 text-emerald-400 border border-emerald-500/20 rounded-lg font-bold text-xs transition-all flex items-center gap-2 disabled:opacity-50 disabled:cursor-not-allowed"
                  >
                     <Archive className={`w-3.5 h-3.5 ${isBackingUp ? "anim-pulse-stepped" : ""}`} />
                     {isBackingUp ? "Backing up..." : "Back Up Now"}
                  </button>
               </div>

               {backups.length > 0 && restoreHint}

               <div className="bg-[#242424] border border-[#3A3A3A] rounded-lg overflow-hidden">
                  {backups.length === 0 ? (
                     <div className="p-8 text-center text-neutral-500 italic text-sm">{loadError ? "Unknown until the list loads." : "No backups yet."}</div>
                  ) : (
                     backups.map(b => renderItem(b, false))
                  )}
               </div>
            </div>

            {/* Pre-update snapshots */}
            <div className="space-y-3">
               <div className="flex items-end justify-between gap-4">
                  <div>
                     <h4 className="text-sm font-bold text-white flex items-center gap-2"><History className="w-4 h-4 text-[#3E8ED0]" /> Pre-update snapshots</h4>
                     <p className="text-xs text-neutral-500">
                        Taken automatically before you change the Minecraft version, loader, or mods. A snapshot holds the world, mods, config, and server settings, so restoring it undoes the whole update.
                     </p>
                  </div>
                  <div className="shrink-0">
                     <label htmlFor="snapshot-keep" className="block text-xs font-bold text-neutral-400 uppercase tracking-widest mb-2 whitespace-nowrap">Snapshots to keep</label>
                     <CountInput id="snapshot-keep" min={0} className="w-28" value={settings.snapshot_keep} onSave={(snapshot_keep) => saveSettings({ snapshot_keep })} />
                  </div>
               </div>
               {savedSettings.snapshot_keep === 0 && (
                  <p className="text-xs text-amber-400">Snapshots are off. Set a number above 0 to take them again.</p>
               )}

               {snapshots.length > 0 && restoreHint}

               <div className="bg-[#242424] border border-[#3A3A3A] rounded-lg overflow-hidden">
                  {snapshots.length === 0 ? (
                     <div className="p-8 text-center text-neutral-500 italic text-sm">{loadError ? "Unknown until the list loads." : "No snapshots yet."}</div>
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
