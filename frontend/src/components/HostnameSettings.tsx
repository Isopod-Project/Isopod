import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { AlertTriangle, CheckCircle2, Globe, RefreshCw } from "lucide-react";
import { request } from "../lib/request";
import { HelpButton } from "./HelpButton";
import { Switch } from "./Switch";
import { rich, t } from "../lib/i18n";

// Players reach a server by its hostname, all on one port (#61)

type Status = "off" | "starting" | "running" | "problem";

interface ProxySettings {
   enabled: boolean;
   port: number;
   min: number;
   max: number;
   status: Status;
   problem: string | null;
   default_server: string | null;
   servers: { id: string; name: string; port: number | null; hostname: string; on: boolean; conflict: boolean }[];
}

interface ServerHostname {
   on: boolean;
   hostname: string;
   status: Status;
   port: number;
}

const inputClass = "w-full bg-inset border border-line rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-accent-line disabled:opacity-50";
const labelClass = "block font-bold text-sm mb-1.5";
const button = "flex items-center gap-2 px-4 py-1.5 rounded-lg font-bold text-sm disabled:opacity-50";
const errorText = (e: unknown) => e instanceof Error ? e.message : t("Something went wrong. Try again.");
const STANDARD_PORT = 25565;

function LoadError({ text, retry }: { text: string; retry: () => void }) {
   return (
      <div role="alert" className="flex items-center gap-4 text-sm text-danger">{text}
         <button type="button" onClick={retry} className={`${button} border border-line text-soft hover:bg-hover`}><RefreshCw className="w-4 h-4" /> {t("Retry")}</button>
      </div>
   );
}

/** Keeps what's saved up to date: Docker downloads the proxy the first time, and it can stop later. What's typed stays. */
function useStatus<T extends { status: Status }>(url: string, saved: T | null, update: (data: T) => void, paused: boolean) {
   const every = !saved || paused ? 0 : saved.status === "starting" || saved.status === "problem" ? 2000 : 15000;
   useEffect(() => {
      if (!every) return;
      let current = true;
      const timer = setInterval(() => { request(url).then((data: T) => { if (current) update(data); }, () => {}); }, every);
      return () => { current = false; clearInterval(timer); };
   }, [url, every, update]);
}

/** The settings for all servers. */
export function HostnameSettings() {
   const [saved, setSaved] = useState<ProxySettings | null>(null);
   const [draft, setDraft] = useState({ enabled: false, port: "", default_server: "" });
   const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
   const [busy, setBusy] = useState(false);

   const show = useCallback((data: ProxySettings) => {
      setSaved(data);
      setDraft({ enabled: data.enabled, port: String(data.port), default_server: data.default_server ?? "" });
   }, []);
   const load = useCallback(() => request("/api/settings/hostnames").then(
      (data: ProxySettings) => { show(data); setMessage(null); }, (e) => setMessage({ ok: false, text: errorText(e) })), [show]);
   useEffect(() => { void load(); }, [load]);

   useStatus("/api/settings/hostnames", saved, setSaved, busy);

   if (!saved) return message ? <LoadError text={message.text} retry={() => void load()} /> : <div className="text-sm text-faint italic">{t("Loading...")}</div>;

   const save = async () => {
      setBusy(true);
      setMessage(null);
      try {
         show(await request("/api/settings/hostnames", "PUT", { enabled: draft.enabled, port: Number(draft.port), default_server: draft.default_server || null }));
         setMessage({ ok: true, text: t("Saved.") });
      } catch (e) {
         setMessage({ ok: false, text: errorText(e) });
      } finally {
         setBusy(false);
      }
   };
   const set = (change: Partial<typeof draft>) => { setDraft(d => ({ ...d, ...change })); setMessage(null); };
   const withHostname = saved.servers.filter(s => s.hostname);

   return (
      <form onSubmit={(e: FormEvent) => { e.preventDefault(); void save(); }} className="space-y-6">
         <div>
            <h3 className="text-lg font-bold mb-1 flex items-center gap-2"><Globe className="w-5 h-5 text-accent-text" /> {t("Hostnames")}</h3>
            <p className="text-sm text-faint">
               {rich("Let Java players join each server by a hostname of its own, like <0>smp.example.com</0>, without a port. All of them use one port, so that's the only one to forward on your router.", [<span className="font-mono" />])}
            </p>
         </div>

         <fieldset disabled={busy} className="space-y-5 p-4 bg-surface rounded-lg border border-line">
            <div className="flex items-center justify-between gap-4">
               <div>
                  <span className="font-bold text-sm">{t("Use hostnames")}</span>
                  <p className="text-xs text-faint">{t("Each server keeps its own port, which works as before.")}</p>
               </div>
               <Switch label={t("Use hostnames")} checked={draft.enabled} onChange={enabled => set({ enabled })} />
            </div>
            <div>
               <label htmlFor="hostname-port" className={labelClass}>{t("Port")}</label>
               <input id="hostname-port" type="number" required min={saved.min} max={saved.max} className={inputClass} value={draft.port} onChange={e => set({ port: e.target.value })} />
               <p className="text-xs text-faint mt-1.5">
                  {draft.port === String(STANDARD_PORT) ? t("Minecraft uses this one when players enter no port.") : t("Players have to add :{port} to the hostname. Only with {standard} they don't.", { port: draft.port || "port", standard: STANDARD_PORT })}
               </p>
            </div>
            <div>
               <label htmlFor="hostname-default" className={labelClass}>{t("Server for any other address")}</label>
               <select id="hostname-default" className={inputClass} value={draft.default_server} onChange={e => set({ default_server: e.target.value })}>
                  <option value="">{t("None, turn them away")}</option>
                  {saved.servers.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
               </select>
               <p className="text-xs text-faint mt-1.5">{t("Where players go who enter your IP address or a hostname that no server has.")}</p>
            </div>
         </fieldset>

         {saved.status !== "off" && (
            <p role="status" className={`flex items-center gap-2 text-sm ${saved.status === "problem" ? "text-danger" : saved.status === "running" ? "text-ok" : "text-soft"}`}>
               {saved.status === "problem" ? <AlertTriangle className="w-4 h-4 shrink-0" /> : saved.status === "running" ? <CheckCircle2 className="w-4 h-4 shrink-0" /> : <RefreshCw className="w-4 h-4 shrink-0 animate-spin" />}
               {saved.status === "problem" ? t("{problem} Isopod tries to start hostnames again every few seconds.", { problem: saved.problem }) : saved.status === "running" ? t("Hostnames work.") : t("Starting. The first time, Docker downloads about 10 MB.")}
            </p>
         )}

         {message && <p role={message.ok ? "status" : "alert"} className={`text-sm ${message.ok ? "text-ok" : "text-danger"}`}>{message.text}</p>}
         <button type="submit" disabled={busy} className={`${button} bg-accent hover:bg-accent-hover text-on-solid`}>{busy && <RefreshCw className="w-4 h-4 animate-spin" />} {t("Save Hostname Settings")}</button>

         <div>
            <h4 className="font-bold text-sm mb-2">{t("Servers")}</h4>
            {!saved.enabled && withHostname.length > 0 && <p className="text-xs text-faint mb-2">{t("These work once hostnames are turned on.")}</p>}
            {withHostname.length ? (
               <ul className="border border-line rounded-lg divide-y divide-line">
                  {withHostname.map(s => (
                     <li key={s.id} className="flex phone:flex-col items-center phone:items-start justify-between gap-x-4 gap-y-1 px-4 py-2.5 text-sm">
                        <span className="min-w-0 break-words">{s.name}</span>
                        <span className={`font-mono text-xs break-all ${s.on && !s.conflict ? "text-soft" : "text-faint"}`}>{s.hostname}{s.conflict ? ` (${t("another server has it")})` : s.on ? "" : ` (${t("off")})`}</span>
                     </li>
                  ))}
               </ul>
            ) : <p className="text-sm text-faint">{t("No server has a hostname yet. Enter it in the server's Edit window, under Configuration.")}</p>}
         </div>
      </form>
   );
}

/** A server's own hostname, in its Configuration tab. */
export function ServerHostnameField({ instanceId, covered, onOpenSettings }: { instanceId: string; /** Whether the Settings window is open on top */ covered: boolean; onOpenSettings?: () => void }) {
   const url = `/api/instances/${instanceId}/hostname`;
   const [saved, setSaved] = useState<ServerHostname | null>(null);
   const [draft, setDraft] = useState({ on: false, hostname: "" });
   const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
   const [busy, setBusy] = useState(false);

   const show = (data: ServerHostname) => { setSaved(data); setDraft({ on: data.on, hostname: data.hostname }); };
   const [attempt, setAttempt] = useState(0);
   const loaded = useRef(false);
   // Again when the settings for all servers close, which may have turned it on. What was typed here stays.
   useEffect(() => {
      let current = true;
      request(url).then((data: ServerHostname) => {
         if (!current) return;
         setSaved(data);
         if (!loaded.current) { setDraft({ on: data.on, hostname: data.hostname }); setMessage(null); }
         loaded.current = true;
      }, (e) => { if (current && !loaded.current) setMessage({ ok: false, text: errorText(e) }); });
      return () => { current = false; };
   }, [covered, url, attempt]);
   useStatus(url, saved, setSaved, busy || covered);

   if (!saved) return message ? <LoadError text={message.text} retry={() => setAttempt(n => n + 1)} /> : null;

   const save = async () => {
      setBusy(true);
      setMessage(null);
      try {
         show(await request(url, "PUT", draft));
         setMessage({ ok: true, text: t("Saved.") });
      } catch (e) {
         setMessage({ ok: false, text: errorText(e) });
      } finally {
         setBusy(false);
      }
   };
   const set = (change: Partial<typeof draft>) => { setDraft(d => ({ ...d, ...change })); setMessage(null); };
   const changed = draft.on !== saved.on || draft.hostname.trim() !== saved.hostname;

   return (
      <form onSubmit={(e: FormEvent) => { e.preventDefault(); void save(); }} aria-label={t("Hostname")} className="bg-surface border border-line rounded-lg p-4 space-y-3">
         <div className="flex items-center justify-between gap-4">
            <div>
               <div className="flex items-center gap-1 text-sm font-bold text-strong">{t("Hostname")} <HelpButton topic="hostnames" className="text-faint" iconClassName="w-3.5 h-3.5" /></div>
               <p className="text-xs text-faint">{t("Players join with this name instead of an address with a port. It works right away, without a restart. At your domain's DNS provider, it needs an A record with your public IP address.")}</p>
            </div>
            <Switch label={t("Use a hostname")} checked={draft.on} disabled={busy} onChange={on => set({ on })} />
         </div>
         <div className="flex phone:flex-col gap-3">
            <input aria-label={t("Hostname")} className={`${inputClass} font-mono`} placeholder={t("smp.example.com")} autoComplete="off" spellCheck={false} disabled={busy} value={draft.hostname} onChange={e => set({ hostname: e.target.value })} />
            <button type="submit" disabled={busy || !changed} className={`${button} shrink-0 border border-line hover:bg-hover`}>{t("Save Hostname")}</button>
         </div>
         {message && <p role={message.ok ? "status" : "alert"} className={`text-sm ${message.ok ? "text-ok" : "text-danger"}`}>{message.text}</p>}
         {saved.on && saved.status === "running" && saved.port !== STANDARD_PORT && <p className="text-xs text-faint">{rich("Players enter <0>{hostname}:{port}</0>.", [<span className="font-mono text-soft" />], { hostname: saved.hostname, port: saved.port })}</p>}
         {draft.on && saved.status !== "running" && (
            <p className="text-xs text-warn">
               {saved.status === "off" ? t("Hostnames are turned off for all servers.") : saved.status === "starting" ? t("Hostnames are starting.") : t("Hostnames don't work right now.")}{" "}
               {onOpenSettings ? <button type="button" onClick={onOpenSettings} className="text-accent-text hover:underline">{t("Open the hostname settings")}</button> : saved.status === "off" && t("An admin can turn them on.")}
            </p>
         )}
      </form>
   );
}
