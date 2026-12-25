import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { AlertTriangle, CalendarClock, Pencil, Plus, RefreshCw, Trash2 } from "lucide-react";
import { Switch } from "./Switch";
import type { ShowAlert, ShowConfirm } from "../lib/dialogs";
import { request, send } from "../lib/request";
import { ACTION_LABELS, dayName, describeTimes, draftOf, newDraft, timesOf, timeZones, type IntervalUnit, type Schedule, type ScheduleAction, type ScheduleDraft } from "../lib/schedules";
import { locale, rich, t } from "../lib/i18n";

type Scope = "server" | "all";
type Lists = Record<Scope, Schedule[]>;

interface SchedulesPanelProps {
   instanceId: string;
   showAlert: ShowAlert;
   showConfirm: ShowConfirm;
}

const REFRESH = 20_000;
const field = "bg-sunken border border-line p-2.5 rounded focus:outline-none focus:border-accent-line text-body text-sm";
const fieldLabel = "block text-xs font-bold text-muted uppercase tracking-widest mb-2";
const errorText = (e: unknown) => e instanceof Error ? e.message : t("Something went wrong. Try again.");
const formatTime = (seconds: number) => new Date(seconds * 1000).toLocaleString(locale(), { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
const titleOf = (s: Schedule) => s.name || (s.action === "command" ? s.command : t(ACTION_LABELS[s.action]));

/** When the schedule in the form would run, asked from Isopod because it knows its own clock and time zones. */
function NextRuns({ draft }: { draft: ScheduleDraft }) {
   const times = timesOf(draft);
   const key = typeof times === "string" ? null : JSON.stringify(times);
   const [answer, setAnswer] = useState<{ key: string; next?: number[]; error?: string } | null>(null);
   useEffect(() => {
      if (!key) return;
      let stale = false;
      const timer = setTimeout(() => {
         request("/api/schedules/preview", "POST", JSON.parse(key)).then(
            (data) => { if (!stale) setAnswer({ key, next: Array.isArray(data?.next) ? data.next : [] }); },
            (e) => { if (!stale) setAnswer({ key, error: errorText(e) }); });
      }, 300);
      return () => { stale = true; clearTimeout(timer); };
   }, [key]);
   const current = answer?.key === key ? answer : null;
   return (
      <p role="status" className={`text-xs min-h-4 ${current?.error ? "text-warn" : "text-faint"}`}>
         {typeof times === "string" ? times : current?.error ?? (current?.next?.length ? t("Next: {next}", { next: current.next.map(formatTime).join(" · ") }) : "")}
      </p>
   );
}

interface ScheduleFormProps {
   editing?: Schedule;
   scope: Scope;
   onSave: (scope: Scope, body: object) => Promise<void>;
   onCancel: () => void;
}

function ScheduleForm({ editing, scope: startScope, onSave, onCancel }: ScheduleFormProps) {
   const [draft, setDraft] = useState<ScheduleDraft>(() => editing ? draftOf(editing) : newDraft());
   const [scope, setScope] = useState(startScope);
   const [problem, setProblem] = useState("");
   const [saving, setSaving] = useState(false);
   const [zones] = useState(() => timeZones(draft.timezone));
   const set = (change: Partial<ScheduleDraft>) => { setDraft(d => ({ ...d, ...change })); setProblem(""); };

   const submit = async (e: FormEvent) => {
      e.preventDefault();
      const times = timesOf(draft);
      if (typeof times === "string") return setProblem(times);
      if (draft.action === "command" && !draft.command.trim()) return setProblem(t("Type the command to run."));
      setSaving(true);
      try {
         await onSave(scope, { name: draft.name, action: draft.action, command: draft.command, enabled: editing?.enabled ?? true, ...times });
      } catch (error) {
         setProblem(errorText(error));
         setSaving(false);
      }
   };

   return (
      <form onSubmit={submit} aria-label={editing ? t("Edit schedule") : t("New schedule")} className="bg-surface border border-line rounded-lg p-6 space-y-5">
         <div className="grid grid-cols-2 phone:grid-cols-1 gap-4">
            <div>
               <label htmlFor="schedule-action" className={fieldLabel}>{t("Action")}</label>
               <select id="schedule-action" autoFocus className={`${field} w-full`} value={draft.action} onChange={e => set({ action: e.target.value as ScheduleAction })}>
                  {Object.entries(ACTION_LABELS).map(([value, label]) => <option key={value} value={value}>{t(label)}</option>)}
               </select>
            </div>
            <div>
               <label htmlFor="schedule-scope" className={fieldLabel}>{t("For")}</label>
               <select id="schedule-scope" className={`${field} w-full disabled:opacity-60`} value={scope} disabled={!!editing} onChange={e => setScope(e.target.value as Scope)}>
                  <option value="server">{t("This server")}</option>
                  <option value="all">{t("All servers")}</option>
               </select>
            </div>
         </div>

         {draft.action === "command" && (
            <div>
               <label htmlFor="schedule-command" className={fieldLabel}>{t("Command")}</label>
               <input id="schedule-command" className={`${field} w-full font-mono`} maxLength={1000} placeholder={t("say Server restarting in 5 minutes")} value={draft.command} onChange={e => set({ command: e.target.value })} />
               <p className="text-xs text-faint mt-1.5">{t("Typed as in the console, without a / in front.")}</p>
            </div>
         )}
         {scope === "all" && draft.action === "start" && <p className="text-xs text-warn">{t("This starts every server you have, one after another. Check that your computer has enough memory for all of them.")}</p>}

         <div>
            <label htmlFor="schedule-when" className={fieldLabel}>{t("When")}</label>
            <div className="flex flex-wrap items-center gap-2">
               <select id="schedule-when" className={field} value={draft.when} onChange={e => set({ when: e.target.value as ScheduleDraft["when"] })}>
                  <option value="clock">{t("At a time of day")}</option>
                  <option value="interval">{t("Every so often")}</option>
                  <option value="cron">{t("Cron expression")}</option>
               </select>
               {draft.when === "clock" && <input type="time" aria-label={t("Time")} className={field} value={draft.time} onChange={e => set({ time: e.target.value })} />}
               {draft.when === "interval" && (<>
                  <span className="text-sm text-muted">{t("every")}</span>
                  <input type="number" min={1} aria-label={t("How many")} className={`${field} w-24`} value={draft.every} onChange={e => set({ every: e.target.value })} />
                  <select aria-label={t("Unit")} className={field} value={draft.unit} onChange={e => set({ unit: e.target.value as IntervalUnit })}>
                     <option value="minutes">{t("minutes")}</option>
                     <option value="hours">{t("hours")}</option>
                     <option value="days">{t("days")}</option>
                  </select>
               </>)}
               {draft.when === "cron" && <input aria-label={t("Cron expression")} className={`${field} font-mono flex-1 min-w-48`} spellCheck={false} maxLength={200} value={draft.cron} onChange={e => set({ cron: e.target.value })} />}
            </div>
            {draft.when === "clock" && (
               <div role="group" aria-label={t("Days")} className="flex flex-wrap gap-1.5 mt-3">
                  {[0, 1, 2, 3, 4, 5, 6].map(day => {
                     const on = draft.days.includes(day);
                     return (
                        <button key={day} type="button" aria-pressed={on} aria-label={dayName(day)}
                           onClick={() => set({ days: on ? draft.days.filter(d => d !== day) : [...draft.days, day] })}
                           className={`px-2.5 py-1.5 rounded text-xs font-bold border transition-colors ${on ? "bg-accent text-on-solid border-accent-line" : "border-line text-muted hover:bg-hover"}`}>
                           {dayName(day, "short")}
                        </button>
                     );
                  })}
               </div>
            )}
            {draft.when === "cron" && <p className="text-xs text-faint mt-1.5">{rich("Minute, hour, day of the month, month, day of the week. For example, <0>0 */6 * * *</0> is every 6 hours, on the hour.", [<span className="font-mono" />])}</p>}
         </div>

         {draft.when !== "interval" && (
            <div>
               <label htmlFor="schedule-zone" className={fieldLabel}>{t("Time zone")}</label>
               <select id="schedule-zone" className={`${field} w-full`} value={draft.timezone} onChange={e => set({ timezone: e.target.value })}>
                  {zones.map(zone => <option key={zone} value={zone}>{zone.replaceAll("_", " ")}</option>)}
               </select>
            </div>
         )}
         {!problem && <NextRuns draft={draft} />}

         <div>
            <label htmlFor="schedule-name" className={fieldLabel}>{t("Name (optional)")}</label>
            <input id="schedule-name" className={`${field} w-full`} maxLength={60} placeholder={t("Nightly restart")} value={draft.name} onChange={e => set({ name: e.target.value })} />
         </div>

         {problem && <p role="alert" className="text-sm text-danger [overflow-wrap:anywhere]">{problem}</p>}
         <div className="flex justify-end gap-2">
            <button type="button" onClick={onCancel} disabled={saving} className="px-4 py-2 rounded bg-control hover:bg-hover-strong text-body text-sm font-bold disabled:opacity-50">{t("Cancel")}</button>
            <button type="submit" disabled={saving} className="px-4 py-2 rounded bg-accent hover:bg-accent-hover text-on-solid text-sm font-bold disabled:opacity-50">{saving ? t("Saving...") : editing ? t("Save Schedule") : t("Add Schedule")}</button>
         </div>
      </form>
   );
}

function LastRun({ last }: { last: Schedule["last"] }) {
   if (!last) return null;
   const failed = last.result === "failed";
   return (
      <div className={`flex items-start gap-1.5 text-xs ${failed ? "text-warn" : "text-faint"}`}>
         {failed && <AlertTriangle className="w-3.5 h-3.5 shrink-0 mt-px" />}
         <span className="min-w-0 [overflow-wrap:anywhere]">
            {{ done: t("Last ran"), skipped: t("Skipped"), failed: t("Failed") }[last.result]} {formatTime(last.time)}{last.text && `: ${last.text}`}
         </span>
      </div>
   );
}

/** Restarts, starts, stops and console commands at set times (#63). */
export function SchedulesPanel({ instanceId, showAlert, showConfirm }: SchedulesPanelProps) {
   const [lists, setLists] = useState<Lists | null>(null);
   const [loadError, setLoadError] = useState("");
   const [form, setForm] = useState<{ scope: Scope; schedule?: Schedule } | null>(null);
   const [busy, setBusy] = useState<string | null>(null);
   // Another form mustn't open until this one is saved, or it would close with it
   const [saving, setSaving] = useState(false);
   // Goes up with every change, so that a list asked for before it isn't shown after it
   const changes = useRef(0);

   const load = useCallback(async () => {
      const asked = changes.current;
      try {
         const data = await request(`/api/instances/${instanceId}/schedules`);
         if (asked !== changes.current) return;
         setLists({ server: Array.isArray(data?.server) ? data.server : [], all: Array.isArray(data?.all) ? data.all : [] });
         setLoadError("");
      } catch (e) {
         if (asked === changes.current) setLoadError(errorText(e));
      }
   }, [instanceId]);

   useEffect(() => {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- only sets state once Isopod has answered
      void load();
      const timer = setInterval(() => void load(), REFRESH);
      return () => clearInterval(timer);
   }, [load]);

   const change = useCallback(async (scope: Scope, method: string, id?: string, body?: object) => {
      changes.current++;
      try {
         await send(`${scope === "all" ? "/api" : `/api/instances/${instanceId}`}/schedules${id ? `/${id}` : ""}`, method, body);
      } finally {
         changes.current++;
         await load();
      }
   }, [instanceId, load]);

   const act = async (id: string, what: () => Promise<void>) => {
      setBusy(id);
      try {
         await what();
      } catch (e) {
         void showAlert(errorText(e), t("Schedule Error"));
      } finally {
         setBusy(null);
      }
   };

   const toggle = (scope: Scope, s: Schedule, enabled: boolean) => act(s.id, () => {
      const { name, action, command, cron, timezone, every, unit } = s;
      return change(scope, "PUT", s.id, { name, action, command, cron, timezone, every, unit, enabled });
   });

   const remove = async (scope: Scope, s: Schedule) => {
      if (!await showConfirm(t("Delete “{name}”?", { name: titleOf(s) }) + (scope === "all" ? ` ${t("It's for all servers.")}` : ""), t("Delete Schedule"), { confirmLabel: t("Delete"), destructive: true })) return;
      await act(s.id, () => change(scope, "DELETE", s.id));
      if (form?.schedule?.id === s.id) setForm(null);
   };

   const save = useCallback(async (scope: Scope, body: object) => {
      setSaving(true);
      try {
         await change(scope, form?.schedule ? "PUT" : "POST", form?.schedule?.id, body);
         setForm(null);
      } finally {
         setSaving(false);
      }
   }, [change, form]);

   const renderForm = () => form && (
      <ScheduleForm
         key={form.schedule?.id ?? "new"}
         editing={form.schedule}
         scope={form.scope}
         onSave={save}
         onCancel={() => setForm(null)}
      />
   );

   const renderList = (scope: Scope, title: string, empty: string) => (
      <section aria-label={title}>
         <h4 className="text-xs font-bold text-muted uppercase tracking-widest mb-3">{title}</h4>
         {!lists?.[scope].length ? <p className="text-sm text-faint">{empty}</p> : (
            <ul className="space-y-3">
               {lists[scope].map(s => form?.schedule?.id === s.id ? <li key={s.id}>{renderForm()}</li> : (
                  <li key={s.id} className="bg-surface border border-line rounded-lg px-4 py-3 flex items-start gap-4">
                     <div className="pt-0.5"><Switch small label={titleOf(s)} checked={s.enabled} disabled={busy === s.id} onChange={on => void toggle(scope, s, on)} /></div>
                     <div className="min-w-0 flex-1 space-y-1">
                        <div className={`text-sm font-bold [overflow-wrap:anywhere] ${s.enabled ? "text-strong" : "text-muted"} ${!s.name && s.action === "command" ? "font-mono" : ""}`}>{titleOf(s)}</div>
                        <div className="text-xs text-muted [overflow-wrap:anywhere]">
                           {describeTimes(s)}
                           {s.name && <> · {s.action === "command" ? <span className="font-mono">{s.command}</span> : t(ACTION_LABELS[s.action])}</>}
                        </div>
                        <div className="text-xs text-faint">{s.enabled ? s.next_at && t("Next: {next}", { next: formatTime(s.next_at) }) : t("Off")}</div>
                        <LastRun last={s.last} />
                     </div>
                     <div className="flex items-center gap-1.5 shrink-0">
                        <button type="button" title={t("Edit schedule")} aria-label={t("Edit {name}", { name: titleOf(s) })} disabled={busy === s.id || saving} onClick={() => setForm({ scope, schedule: s })}
                           className="p-1.5 rounded border border-line text-muted hover:text-strong hover:bg-hover transition-all disabled:opacity-50"><Pencil className="w-3.5 h-3.5" /></button>
                        <button type="button" title={t("Delete schedule")} aria-label={t("Delete {name}", { name: titleOf(s) })} disabled={busy === s.id} onClick={() => void remove(scope, s)}
                           className="p-1.5 rounded border border-danger/20 bg-danger/10 text-danger hover:bg-danger/20 transition-all disabled:opacity-50"><Trash2 className="w-3.5 h-3.5" /></button>
                     </div>
                  </li>
               ))}
            </ul>
         )}
      </section>
   );

   return (
      <div className="flex flex-col h-full p-10 phone:p-4 overflow-auto animate-in fade-in slide-in-from-bottom-4 duration-300">
         <div className="max-w-2xl mx-auto w-full space-y-8">
            <div className="flex items-start justify-between gap-4 phone:flex-col">
               <div>
                  <div className="flex items-center gap-3 mb-2">
                     <CalendarClock className="w-8 h-8 text-accent-text" />
                     <h3 className="text-2xl font-bold text-strong">{t("Schedules")}</h3>
                  </div>
                  <p className="text-faint text-sm">{t("Restart, stop or start the server, or run a console command, at set times. This only works while Isopod is running.")}</p>
               </div>
               {lists && !form && (
                  <button type="button" onClick={() => setForm({ scope: "server" })} className="shrink-0 flex items-center gap-2 px-4 py-2 rounded bg-accent hover:bg-accent-hover text-on-solid text-sm font-bold">
                     <Plus className="w-4 h-4" /> {t("New Schedule")}
                  </button>
               )}
            </div>

            {loadError && (
               <div role="alert" className="bg-danger/5 border border-danger/30 rounded-lg p-4 flex items-center justify-between gap-4">
                  <div className="min-w-0 text-sm text-danger [overflow-wrap:anywhere]"><span className="font-bold">{t("Couldn't load the schedules.")}</span> {loadError}</div>
                  <button type="button" onClick={() => void load()} className="shrink-0 flex items-center gap-1.5 px-3 py-1.5 rounded border border-line text-soft hover:text-strong hover:bg-hover text-xs font-bold"><RefreshCw className="w-3.5 h-3.5" /> {t("Retry")}</button>
               </div>
            )}

            {!lists ? !loadError && <div className="p-8 text-center text-faint italic text-sm">{t("Loading schedules...")}</div> : (<>
               {form && !form.schedule && renderForm()}
               {renderList("server", t("This server"), t("No schedules yet."))}
               {renderList("all", t("All servers"), t("None. Choose “All servers” in a new schedule to run it on every server."))}
            </>)}
         </div>
      </div>
   );
}
