import { useCallback, useEffect, useState, type FormEvent } from "react";
import { AlertTriangle, BellRing, RefreshCw, Send, Trash2 } from "lucide-react";
import type { ShowConfirm } from "../lib/dialogs";
import { request } from "../lib/request";
import { locale, msg, rich, t, type Msg } from "../lib/i18n";

// Discord messages about servers (#55). The webhook's URL is like a password: the backend never sends it back,
// so an empty box here means the saved one stays.

type Mode = "inherit" | "own" | "off";
type EventName = "starting" | "online" | "offline" | "crashed";

interface Settings {
   mode: Mode;
   name: string;
   avatar_url: string;
   events: EventName[];
   show_address: boolean;
   show_log: boolean;
   /** The number of the saved webhook */
   webhook: string | null;
   last: { time: number; error: string | null } | null;
   /** On a server: whether there's a webhook for all servers */
   shared?: boolean;
}

const EVENTS: { id: EventName; label: Msg; hint: Msg }[] = [
   { id: "starting", label: msg("Starting"), hint: msg("The server was started.") },
   { id: "online", label: msg("Online"), hint: msg("Players can join.") },
   { id: "offline", label: msg("Offline"), hint: msg("It was stopped or is being restarted.") },
   { id: "crashed", label: msg("Crashed"), hint: msg("It stopped by itself.") },
];
const MODES: { id: Mode; label: Msg }[] = [
   { id: "inherit", label: msg("Use the settings for all servers") },
   { id: "own", label: msg("Use another webhook for this server") },
   { id: "off", label: msg("Send nothing about this server") },
];
const inputClass = "w-full bg-inset border border-line rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-accent-line";
const labelClass = "block font-bold text-sm mb-1.5";
const button = "flex items-center gap-2 px-4 py-1.5 rounded-lg font-bold text-sm disabled:opacity-50";
const errorText = (e: unknown) => e instanceof Error ? e.message : t("Something went wrong. Try again.");

/** With an instanceId, the settings of that server. Without, those for all servers. */
export function DiscordSettings({ instanceId, confirm, onOpenShared, covered }: { instanceId?: string; confirm: ShowConfirm; onOpenShared?: () => void; /** Whether the Settings window is open on top */ covered?: boolean }) {
   const url = instanceId ? `/api/instances/${instanceId}/discord` : "/api/settings/discord";
   const [settings, setSettings] = useState<Settings | null>(null);
   const [webhook, setWebhook] = useState("");
   const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
   const [busy, setBusy] = useState<"save" | "test" | "remove" | null>(null);

   const load = useCallback(() => request(url).then(
      (data: Settings) => { setSettings(data); setMessage(null); },
      (e) => setMessage({ ok: false, text: errorText(e) })), [url]);
   useEffect(() => { void load(); }, [load]);
   // The settings for all servers may have just been changed on top of this. What was typed here stays.
   useEffect(() => {
      if (!instanceId || covered) return;
      request(url).then((data: Settings) => setSettings(s => s && { ...s, shared: data.shared }), () => {});
   }, [instanceId, covered, url]);

   const set = (change: Partial<Settings>) => { setSettings(s => s && { ...s, ...change }); setMessage(null); };

   const run = async (what: "save" | "test" | "remove") => {
      if (!settings) return;
      setBusy(what);
      setMessage(null);
      const { mode, name, avatar_url, events, show_address, show_log } = settings;
      const body = { mode: instanceId ? mode : "own", url: webhook, name, avatar_url, events, show_address, show_log };
      try {
         if (what === "test") {
            await request(`${url}/test`, "POST", body);
            setMessage({ ok: true, text: t("Sent. Look in the Discord channel.") });
         } else {
            setSettings(await request(url, what === "save" ? "PUT" : "DELETE", what === "save" ? body : undefined));
            setWebhook("");
            setMessage({ ok: true, text: what === "save" ? t("Saved.") : t("Webhook removed.") });
         }
      } catch (e) {
         setMessage({ ok: false, text: errorText(e) });
      } finally {
         setBusy(null);
      }
   };

   if (!settings) return message
      ? <div role="alert" className="flex items-center gap-4 text-sm text-danger">{message.text}
         <button type="button" onClick={() => void load()} className={`${button} border border-line text-soft hover:bg-hover`}><RefreshCw className="w-4 h-4" /> {t("Retry")}</button></div>
      : <div className="text-sm text-faint italic">{t("Loading...")}</div>;

   const remove = async () => {
      if (await confirm(t("Remove this webhook? Isopod can't show its URL again, so to use it later you'd have to copy it from Discord."), t("Remove Webhook"), { confirmLabel: t("Remove"), destructive: true })) await run("remove");
   };

   const hasForm = !instanceId || settings.mode === "own";
   const spin = <RefreshCw className="w-4 h-4 animate-spin" />;

   return (
      <form onSubmit={(e: FormEvent) => { e.preventDefault(); void run("save"); }} className="space-y-6">
         <div>
            <h3 className="text-lg font-bold mb-1 flex items-center gap-2"><BellRing className="w-5 h-5 text-accent-text" /> {t("Discord Notifications")}</h3>
            <p className="text-sm text-faint">
               {instanceId ? t("Post in a Discord channel when this server starts, comes online, stops or crashes.") : t("Post in a Discord channel when a server starts, comes online, stops or crashes. A server can have settings of its own in its Edit window.")} {t("This only works while Isopod is running.")}
            </p>
         </div>

         {instanceId && (
            <fieldset disabled={busy !== null} className="space-y-2 p-4 bg-surface rounded-lg border border-line">
               <legend className="sr-only">{t("Which settings")}</legend>
               {MODES.map(({ id, label }) => (
                  <label key={id} className="flex items-center gap-3 text-sm cursor-pointer">
                     <input type="radio" name="discord-mode" className="accent-accent-line" checked={settings.mode === id} onChange={() => set({ mode: id })} />
                     {t(label)}
                  </label>
               ))}
               {settings.mode === "inherit" && (
                  <p className="text-xs text-faint pt-1">
                     {settings.shared ? t("There is a webhook for all servers.") : t("There is no webhook for all servers yet, so nothing is sent.")}{" "}
                     {onOpenShared && <button type="button" onClick={onOpenShared} className="text-accent-text hover:underline">{t("Open the settings for all servers")}</button>}
                  </p>
               )}
            </fieldset>
         )}

         {hasForm && (
            <fieldset disabled={busy !== null} className="space-y-5 p-4 bg-surface rounded-lg border border-line">
               <div>
                  <label htmlFor="discord-url" className={labelClass}>{settings.webhook ? t("Replace the webhook URL") : t("Webhook URL")}</label>
                  <input id="discord-url" type="password" className={`${inputClass} font-mono`} autoComplete="off" spellCheck={false} placeholder={t("https://discord.com/api/webhooks/…")}
                     value={webhook} onChange={e => { setWebhook(e.target.value); setMessage(null); }} />
                  <p className="text-xs text-faint mt-1.5">
                     {settings.webhook && <>{t("Webhook {webhook} is in use.", { webhook: settings.webhook })} </>}
                     {rich("In Discord: <0>Edit Channel → Integrations → Webhooks</0>. Anyone with this URL can post in the channel, so Isopod never shows it again.", [<strong />])}
                  </p>
               </div>

               <div role="group" aria-label={t("Events")} className="grid grid-cols-2 phone:grid-cols-1 gap-3">
                  {EVENTS.map(({ id, label, hint }) => (
                     <label key={id} className="flex items-start gap-3 cursor-pointer">
                        <input type="checkbox" className="w-4 h-4 mt-0.5 accent-accent-line" checked={settings.events.includes(id)}
                           onChange={e => set({ events: e.target.checked ? [...settings.events, id] : settings.events.filter(x => x !== id) })} />
                        <span><span className="block text-sm font-bold">{t(label)}</span><span className="block text-xs text-faint">{t(hint)}</span></span>
                     </label>
                  ))}
               </div>

               <div className="space-y-3 pt-4 border-t border-line">
                  <label className="flex items-start gap-3 cursor-pointer">
                     <input type="checkbox" className="w-4 h-4 mt-0.5 accent-accent-line" checked={settings.show_address} onChange={e => set({ show_address: e.target.checked })} />
                     <span><span className="block text-sm font-bold">{t("Show the server's address")}</span><span className="block text-xs text-faint">{t("Everyone in the channel sees your public IP address and the port.")}</span></span>
                  </label>
                  <label className="flex items-start gap-3 cursor-pointer">
                     <input type="checkbox" className="w-4 h-4 mt-0.5 accent-accent-line" checked={settings.show_log} onChange={e => set({ show_log: e.target.checked })} />
                     <span><span className="block text-sm font-bold">{t("Show the last log lines after a crash")}</span><span className="block text-xs text-faint">{t("Without passwords and public IP addresses. Player names and chat can be in them.")}</span></span>
                  </label>
               </div>

               <div className="grid grid-cols-2 phone:grid-cols-1 gap-4 pt-4 border-t border-line">
                  <div>
                     <label htmlFor="discord-name" className={labelClass}>{t("Bot name (optional)")}</label>
                     <input id="discord-name" className={inputClass} maxLength={80} placeholder={t("Isopod")} value={settings.name} onChange={e => set({ name: e.target.value })} />
                  </div>
                  <div>
                     <label htmlFor="discord-avatar" className={labelClass}>{t("Avatar URL (optional)")}</label>
                     <input id="discord-avatar" className={inputClass} placeholder={t("https://…")} value={settings.avatar_url} onChange={e => set({ avatar_url: e.target.value })} />
                  </div>
               </div>
            </fieldset>
         )}

         {settings.last?.error && !message && (
            <p role="status" className="flex items-start gap-2 text-sm text-warn"><AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
               {t("The last message, on {time}, wasn't delivered: {error}", { time: new Date(settings.last.time * 1000).toLocaleString(locale()), error: settings.last.error })}</p>
         )}
         {message && <p role="alert" className={`text-sm ${message.ok ? "text-ok" : "text-danger"}`}>{message.text}</p>}
         <div className="flex flex-wrap gap-2">
            <button type="submit" disabled={busy !== null} className={`${button} bg-accent hover:bg-accent-hover text-on-solid`}>{rich("<0/> Save Notifications", [busy === "save" && spin])}</button>
            {hasForm && <button type="button" disabled={busy !== null || !(webhook.trim() || settings.webhook)} onClick={() => void run("test")} className={`${button} border border-line hover:bg-hover`}>{busy === "test" ? spin : <Send className="w-4 h-4" />} {t("Send Test Notification")}</button>}
            {!instanceId && settings.webhook && <button type="button" disabled={busy !== null} onClick={() => void remove()} className={`${button} border border-line hover:bg-hover`}>{busy === "remove" ? spin : <Trash2 className="w-4 h-4" />} {t("Remove Webhook")}</button>}
         </div>
      </form>
   );
}
