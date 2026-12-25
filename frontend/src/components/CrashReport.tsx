import { movedPorts } from "../lib/ports";
import { useCallback, useEffect, useState } from "react";
import { AlertCircle, ArrowLeft, Check, Copy, History, Power, RefreshCw, RotateCcw, Skull } from "lucide-react";
import { HelpButton } from "./HelpButton";
import { ManualDownloads, type ManualDownload } from "./ManualDownloads";
import { useAuth } from "../lib/auth";
import { copyFailed, copyText } from "../lib/clipboard";
import { crashLabel, crashSummary, showsCrash, type CrashInfo } from "../lib/crash";
import type { ShowAlert, ShowConfirm, ShowToast } from "../lib/dialogs";
import { locale, msg, rich, t, type Msg } from "../lib/i18n";
import { fromBackend } from "../lib/backendTexts";

interface CrashReportData {
   report: {
      name: string;
      created: number;
      text: string;
      description: string | null;
      root_cause: string | null;
      suspects: string[];
   } | null;
   log_tail: string;
   rollback?: RollbackInfo | null;
   manual_downloads?: ManualDownload[];
}

interface SnapshotRef {
   name: string;
   reason: string;
   created: number;
}

interface RollbackMember {
   id: string;
   name: string;
   previous: string;
   current: string | null;
   modrinth: boolean;
}

type SuggestionStatus = "previous_version" | "added" | "unchanged" | "no_history" | "removed" | "unmatched";

interface RollbackSuggestion {
   suspect: string;
   id: string | null;
   name: string;
   status: SuggestionStatus;
   reason: string;
   current?: string;
   previous?: string;
   snapshot: SnapshotRef | null;
   available: boolean;
   group: RollbackMember[];
   blockers?: string[];
   notes: string[];
}

interface RollbackInfo {
   suggestions: RollbackSuggestion[];
   snapshot: SnapshotRef | null;
   changes: { id: string; name: string; change: "added" | "removed" | "updated"; previous?: string; current?: string }[];
}

interface Dialogs {
   showAlert: ShowAlert;
   showConfirm: ShowConfirm;
   showToast: ShowToast;
}

const STATUS_LABELS: Record<SuggestionStatus, Msg> = {
   previous_version: msg("Previous version recorded"),
   added: msg("Added after the snapshot"),
   unchanged: msg("Unchanged"),
   no_history: msg("No recorded history"),
   removed: msg("No longer installed"),
   unmatched: msg("Not matched to a mod"),
};

const version = (v?: string | null) => v || t("unknown version");
const snapshotLabel = (snap: SnapshotRef) => `${fromBackend(snap.reason)} (${new Date(snap.created * 1000).toLocaleString(locale())})`;

async function errorDetail(res: Response, fallback: string) {
   try {
      const body = await res.json();
      return typeof body.detail === "string" ? body.detail : fallback;
   } catch {
      return fallback;
   }
}

/** What Isopod can say about rolling back each suspect mod, and the two rollback scopes it offers. */
function RollbackSuggestions({ instanceId, info, onDone, showAlert, showConfirm, showToast }: { instanceId: string; info: RollbackInfo; onDone: () => void } & Dialogs) {
   const [busy, setBusy] = useState<string | null>(null);

   const rollBack = async (s: RollbackSuggestion) => {
      if (!s.snapshot || !s.id) return;
      const files = s.group.map(m => `${m.name} ${version(m.current)} → ${version(m.previous)}`).join("\n");
      const pinned = s.group.some(m => m.modrinth) ? ` ${t("Modrinth mods are pinned to these versions until you remove and re-add them.")}` : "";
      const confirmed = await showConfirm(
         `${t("Put these mod files back as they were in the snapshot \"{snapshot}\":", { snapshot: snapshotLabel(s.snapshot) })}\n\n${files}\n\n` +
         t("Only these files change. The world, config, and other mods stay as they are. Isopod takes a snapshot first so you can undo this. The server must be stopped.") + pinned,
         t("Roll Back Mod"),
         { confirmLabel: t("Roll back") },
      );
      if (!confirmed) return;
      setBusy(s.id);
      try {
         const res = await fetch(`/api/instances/${instanceId}/crash-report/rollback`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ mod_id: s.id, snapshot: s.snapshot.name }),
         });
         if (!res.ok) throw new Error(await errorDetail(res, t("Rollback failed")));
         const data: { restored: { name: string; version: string }[] } = await res.json();
         showToast(t("Rolled back {mods}. Start the server to test it.", { mods: data.restored.map(r => t("{from} to {to}", { from: r.name, to: version(r.version) })).join(", ") }));
         onDone();
      } catch (e) {
         await showAlert((e as Error).message, t("Rollback Error"));
      } finally {
         setBusy(null);
      }
   };

   const restoreSnapshot = async (snap: SnapshotRef) => {
      const confirmed = await showConfirm(
         t("Restore the whole snapshot \"{snapshot}\"? This puts the world, mods, config, and server settings back to how they were. Everything since then is lost, including world progress. The server must be stopped.", { snapshot: snapshotLabel(snap) }),
         t("Restore Snapshot"),
         { confirmLabel: t("Restore"), destructive: true },
      );
      if (!confirmed) return;
      setBusy(snap.name);
      try {
         const res = await fetch(`/api/instances/${instanceId}/backups/${encodeURIComponent(snap.name)}/restore`, { method: "POST" });
         if (!res.ok) throw new Error(await errorDetail(res, t("Restore failed")));
         showToast(t("Restored {name}.", { name: snap.name }) + movedPorts((await res.json()).moved_ports));
         onDone();
      } catch (e) {
         await showAlert((e as Error).message, t("Restore Error"));
      } finally {
         setBusy(null);
      }
   };

   return (
      <section aria-label={t("Rollback suggestions")} className="bg-panel border border-line-soft rounded-lg p-4 space-y-3">
         <div className="flex items-center gap-2">
            <History className="w-4 h-4 text-accent-text" />
            <h4 className="text-xs font-bold text-soft uppercase tracking-widest">{t("Rollback suggestions")}</h4>
            <HelpButton topic="crash-rollback" />
         </div>
         <p className="text-xs text-faint">
            {t("Isopod compares each suspect with the mod files recorded in snapshots taken before the crash. It only suggests versions it recorded, and changes nothing until you choose to.")}
         </p>

         <ul className="space-y-2">
            {info.suggestions.map(s => (
               <li key={s.suspect} aria-label={t("Suggestion for {name}", { name: s.name })} className="border border-line-soft rounded-md p-3 space-y-1.5 bg-inset">
                  <div className="flex flex-wrap items-center gap-2">
                     <span className="text-sm font-bold text-strong">{s.name}</span>
                     <span className={`text-[11px] font-bold uppercase tracking-wider rounded px-1.5 py-0.5 border ${s.status === "previous_version" ? "text-ok border-ok/30 bg-ok/10" : "text-muted border-line bg-surface"}`}>
                        {t(STATUS_LABELS[s.status])}
                     </span>
                  </div>
                  {s.status === "previous_version" && (
                     <div className="text-xs font-mono text-soft">
                        {version(s.current)} <span className="text-faint">{t("now")}</span> → {version(s.previous)} <span className="text-faint">{t("before")}</span>
                     </div>
                  )}
                  <p className="text-xs text-muted">{fromBackend(s.reason)}</p>
                  {s.snapshot && <p className="text-[11px] text-faint">{t("Evidence: snapshot {snapshot}", { snapshot: snapshotLabel(s.snapshot) })}</p>}
                  {s.group.length > 1 && (
                     <div className="text-xs text-muted">
                        {t("Rolled back together, because they depend on each other and changed after the snapshot:")}
                        <ul className="mt-1 ml-4 list-disc">
                           {s.group.map(m => (
                              <li key={m.id} className="font-mono text-[11px]">{m.name}: {m.current ? version(m.current) : t("not installed")} → {version(m.previous)}</li>
                           ))}
                        </ul>
                     </div>
                  )}
                  {(s.blockers ?? []).map(b => <p key={b} className="text-xs text-warn">{b}</p>)}
                  {s.notes.map(n => <p key={n} className="text-xs text-faint">{n}</p>)}
                  {s.status === "previous_version" && (
                     <button
                        type="button"
                        disabled={!s.available || busy !== null}
                        onClick={() => rollBack(s)}
                        title={s.available ? undefined : t("Isopod can't roll this mod back on its own; see the reasons above.")}
                        className="mt-1 flex items-center gap-1.5 px-3 py-1.5 rounded bg-accent-line/10 hover:bg-accent-line/20 border border-accent-line/40 text-accent-text text-xs font-bold transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
                     >
                        <RotateCcw className={`w-3.5 h-3.5 ${busy === s.id ? "animate-spin" : ""}`} />
                        {s.group.length > 1 ? t("Roll back {n} mods", { n: s.group.length }) : t("Roll back to {previous}", { previous: version(s.previous) })}
                     </button>
                  )}
               </li>
            ))}
         </ul>

         {info.snapshot && (
            <div className="border-t border-line-soft pt-3 space-y-2">
               {info.changes.length > 0 && (
                  <div>
                     <div className="text-[11px] font-bold text-muted uppercase tracking-widest">{t("Mods changed since the newest snapshot")}</div>
                     <ul aria-label={t("Mod changes")} className="mt-1 space-y-0.5">
                        {info.changes.map(c => (
                           <li key={c.id} className="text-[11px] font-mono text-muted">
                              {c.change === "updated" ? `${c.name}: ${version(c.previous)} → ${version(c.current)}` : `${c.name}: ${c.change}`}
                           </li>
                        ))}
                     </ul>
                  </div>
               )}
               <p className="text-xs text-faint">
                  {t("To undo everything instead, restore the whole snapshot {snapshot}. That also rolls back the world, so progress made since then is lost.", { snapshot: snapshotLabel(info.snapshot) })}
               </p>
               <button
                  type="button"
                  disabled={busy !== null}
                  onClick={() => restoreSnapshot(info.snapshot!)}
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded bg-raised hover:bg-hover border border-line text-soft text-xs font-bold transition-colors disabled:opacity-40"
               >
                  <History className="w-3.5 h-3.5" /> {t("Restore whole snapshot")}
               </button>
            </div>
         )}
      </section>
   );
}

/** Badge for how the server of an instance tile stopped. Recovered crashes don't get one. */
export function CrashBadge({ crash }: { crash?: CrashInfo | null }) {
   if (!showsCrash(crash)) return null;
   const harmless = crash.state === "isopod";
   // A tile has room for one short line
   const label = crash.state === "restarting" ? t("Crashed, restarting")
      : crash.state === "halted" && crash.oom_killed ? t("Out of memory") : crashLabel(crash);
   return (
      <span className={`h-5 max-w-full min-w-0 flex items-center gap-1 text-[11px] font-bold border rounded px-1 ${harmless ? "text-warn bg-warn/10 border-warn/30" : "text-danger bg-danger/10 border-danger/30"}`} title={crashSummary(crash)}>
         {harmless ? <Power className="w-3 h-3 shrink-0" /> : <Skull className="w-3 h-3 shrink-0" />}
         <span className="truncate" data-testid="crash-label">{label}</span>
      </span>
   );
}

const lineClass = (line: string) => {
   const trimmed = line.trim();
   if (trimmed.startsWith("Caused by:")) return "text-danger font-bold";
   if (/^[\w$.]+(Exception|Error|Throwable)\b/.test(trimmed)) return "text-danger";
   if (trimmed.startsWith("at ")) return "text-faint";
   if (trimmed.startsWith("--")) return "text-accent-text font-bold";
   if (trimmed.startsWith("Description:")) return "text-warn font-bold";
   return "text-soft";
};

export function CrashReportPanel({ instanceId, onBack, showAlert, showConfirm, showToast }: { instanceId: string; onBack: () => void } & Dialogs) {
   const { can } = useAuth();
   const [data, setData] = useState<CrashReportData | null>(null);
   const [error, setError] = useState<string | null>(null);
   const [isLoading, setIsLoading] = useState(true);
   const [copied, setCopied] = useState(false);

   const load = useCallback(async () => {
      setIsLoading(true);
      setError(null);
      try {
         const res = await fetch(`/api/instances/${instanceId}/crash-report`);
         if (!res.ok) throw new Error(t("Couldn't load the crash report."));
         setData(await res.json());
      } catch (e) {
         console.error("Failed to load crash report", e);
         setError(e instanceof Error ? e.message : String(e));
      } finally {
         setIsLoading(false);
      }
   }, [instanceId]);

   useEffect(() => { load(); }, [load]);

   const report = data?.report;
   const byHand = data?.manual_downloads ?? [];
   const logs = [
      report && `${report.name}\n\n${report.text.trimEnd()}`,
      data?.log_tail && `${t("Last log lines")}:\n\n${data.log_tail.trimEnd()}`,
   ].filter(Boolean).join("\n\n");

   const copyLogs = async () => {
      try {
         await copyText(`${logs}\n`);
         setCopied(true);
         setTimeout(() => setCopied(false), 2000);
      } catch (e) {
         console.error("Failed to copy the crash report", e);
         showAlert(copyFailed(), t("Couldn't Copy"));
      }
   };

   return (
      <div className="flex flex-col h-full bg-inset overflow-hidden">
         <div className="flex items-center justify-between gap-3 px-5 py-3 phone:gap-2 phone:px-3 phone:py-2 border-b border-line-soft bg-surface">
            <div className="flex items-center gap-3 phone:gap-2">
               <button type="button" onClick={onBack} className="flex items-center gap-1.5 text-xs text-muted hover:text-strong transition-colors">
                  <ArrowLeft className="w-4 h-4" /> {t("Console")}
               </button>
               <div className="flex items-center gap-2">
                  <Skull className="w-5 h-5 text-danger" />
                  <span className="text-base font-bold text-strong">{t("Crash Report")}</span>
                  <HelpButton topic="crash-report" />
               </div>
            </div>
            <div className="flex items-center gap-2.5">
               <button type="button" onClick={copyLogs} disabled={!logs} title={t("Copy the crash report and the last log lines")} className="flex items-center gap-1.5 px-3 py-1.5 bg-raised hover:bg-hover-strong text-body hover:text-strong border border-line rounded text-xs font-medium transition-colors disabled:opacity-50 disabled:pointer-events-none">
                  {copied ? <Check className="w-3.5 h-3.5 text-ok" /> : <Copy className="w-3.5 h-3.5" />}
                  <span className="phone:sr-only">{copied ? t("Copied") : t("Copy logs")}</span>
               </button>
               <button type="button" onClick={load} title={t("Load the newest crash report")} className="flex items-center gap-1.5 px-3 py-1.5 bg-raised hover:bg-hover-strong text-body hover:text-strong border border-line rounded text-xs font-medium transition-colors">
                  <RefreshCw className={`w-3.5 h-3.5 ${isLoading ? "animate-spin" : ""}`} />
                  <span className="phone:sr-only">{t("Refresh")}</span>
               </button>
            </div>
         </div>

         <div className="flex-1 overflow-auto p-5 space-y-4 scrollbar-custom">
            {error && <p className="text-sm text-danger">{error}</p>}
            {byHand.length > 0 && (
               <ManualDownloads instanceId={instanceId} mods={byHand} onAdded={load} showAlert={showAlert} showToast={showToast} />
            )}
            {!isLoading && !error && !report && !byHand.length && (
               <p className="text-sm text-muted">
                  {rich("No crash report found in <0>crash-reports/</0>. Crashes like running out of memory or a port already in use don't write one; the last log lines below usually show why the server stopped.", [<span className="font-mono" />])}
               </p>
            )}

            {report && (
               <>
                  <div className="bg-danger/5 border border-danger/30 rounded-lg p-4 space-y-2">
                     <div className="text-xs text-faint">
                        <span className="font-mono">{report.name}</span> · {new Date(report.created * 1000).toLocaleString(locale())}
                     </div>
                     {report.description && <div className="text-sm text-warn font-bold">{report.description}</div>}
                     <div className="flex items-start gap-2 text-sm">
                        <AlertCircle className="w-4 h-4 text-danger mt-0.5 flex-shrink-0" />
                        <div>
                           <div className="text-[11px] font-bold text-muted uppercase tracking-widest">{t("Root cause")}</div>
                           <div className="font-mono text-danger break-all">{report.root_cause || t("Not found in the report")}</div>
                        </div>
                     </div>
                     {report.suspects.length > 0 && (
                        <div>
                           <div className="text-[11px] font-bold text-muted uppercase tracking-widest">{t("Suspected mods")}</div>
                           <ul className="mt-1 flex flex-wrap gap-1.5">
                              {report.suspects.map(s => (
                                 <li key={s} className="font-mono text-xs text-danger bg-danger/10 border border-danger/20 rounded px-1.5 py-0.5">{s}</li>
                              ))}
                           </ul>
                        </div>
                     )}
                  </div>

                  {data?.rollback && can(instanceId, "backups") && data.rollback.suggestions.length > 0 && (
                     <RollbackSuggestions instanceId={instanceId} info={data.rollback} onDone={load} showAlert={showAlert} showConfirm={showConfirm} showToast={showToast} />
                  )}

                  <pre aria-label={t("Crash report text")} className="text-[11px] font-mono bg-sunken border border-line-soft rounded-lg p-4 overflow-auto whitespace-pre-wrap break-all">
                     {report.text.split("\n").map((line, i) => (
                        <div key={i} className={lineClass(line)}>{line || " "}</div>
                     ))}
                  </pre>
               </>
            )}

            {data?.log_tail && (
               <div>
                  <h4 className="text-xs font-bold text-muted uppercase tracking-widest mb-2">{t("Last log lines")}</h4>
                  <pre className="text-[11px] font-mono bg-sunken border border-line-soft rounded-lg p-4 overflow-auto whitespace-pre-wrap break-all">
                     {data.log_tail.split("\n").map((line, i) => (
                        <div key={i} className={lineClass(line)}>{line || " "}</div>
                     ))}
                  </pre>
               </div>
            )}
         </div>
      </div>
   );
}
