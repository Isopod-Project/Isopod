import { useCallback, useEffect, useRef, useState, type ChangeEvent, type FormEvent, type ReactNode } from "react";
import { AlertCircle, ArrowLeft, Box, Check, ExternalLink, Plus, RefreshCw, Search, Trash2, Upload } from "lucide-react";
import { Switch } from "./Switch";
import { hybridOf } from "../lib/hybrids";
import type { ShowAlert, ShowConfirm } from "../lib/dialogs";
import { locale, rich, t } from "../lib/i18n";

/** The warning for a server type that runs mods and plugins. missing: it has no builds for this Minecraft version. */
export function HybridNote({ type, version, missing, onVersion }: { type: string; version: string; missing: boolean; onVersion: (version: string) => void }) {
   const hybrid = hybridOf(type);
   if (!hybrid) return null;
   // "latest" is the best version, not Minecraft's newest
   const latest = !version || version.toLowerCase() === "latest";
   return (
      <>
         <p>
            {t("{name} runs {loader} mods and {plugins} plugins on one server. It's best-effort: some mods and plugins don't work, or break each other, and their authors usually don't help with problems on it. Make backups, and use a mod loader or Paper if you only need one kind.", { name: hybrid.name, loader: hybrid.loader, plugins: t(hybrid.plugins) })}
         </p>
         {latest ? <p>{t("It'll use Minecraft {bestVersion}, its best supported version.", { bestVersion: hybrid.bestVersion })}</p> : missing && (
            <p className="font-medium">
               {rich("{name} has no builds for Minecraft {version}. <0>Use {bestVersion}</0>", [<button type="button" onClick={() => onVersion(hybrid.bestVersion)} className="underline font-bold hover:text-strong" />], { name: hybrid.name, version, bestVersion: hybrid.bestVersion })}
            </p>
         )}
      </>
   );
}

/** Which of a hybrid server's two lists the Mods tab shows */
export type HybridList = "mods" | "plugins";

export function HybridListSwitch({ shown, onShow }: { shown: HybridList; onShow: (list: HybridList) => void }) {
   return (
      <div className="px-5 py-2 border-b border-line-soft bg-surface flex items-center gap-3 flex-shrink-0">
         <div className="flex rounded border border-line overflow-hidden" role="group" aria-label={t("Mods or plugins")}>
            {(["mods", "plugins"] as const).map((list) => (
               <button
                  key={list}
                  type="button"
                  onClick={() => onShow(list)}
                  aria-pressed={shown === list}
                  className={`px-3 py-1 text-xs font-semibold capitalize transition-colors ${shown === list ? "bg-accent text-on-solid" : "bg-inset text-muted hover:text-strong"}`}
               >
                  {list}
               </button>
            ))}
         </div>
         <span className="text-[11px] text-faint">{t("This server runs both.")}</span>
      </div>
   );
}

// Matches list_hybrid_plugins in backend/main.py
interface Plugin {
   filename: string;
   id: string;
   name: string;
   version: string;
   enabled: boolean;
   icon_url: string | null;
   summary: string | null;
   url: string | null;
}

interface PluginHit {
   id: string;
   name: string;
   summary: string;
   icon_url: string | null;
   author: string;
   downloads: number;
   url: string;
}

const failure = async (res: Response, fallback: string) => {
   const data = await res.json().catch(() => null);
   return new Error(typeof data?.detail === "string" ? data.detail : fallback);
};

const messageOf = (e: unknown) => (e instanceof Error ? e.message : String(e));

interface HybridPluginsProps {
   instanceId: string;
   type: string;
   // The server's own, "latest" included
   version: string;
   // Says that the server needs a restart, if it does
   restartNotice: ReactNode;
   onChanged: () => void;
   onOpenFolder: () => void;
   showAlert: ShowAlert;
   showConfirm: ShowConfirm;
}

/** The plugins of a server that also runs mods. Its mods are in the normal list. Mount it with a key per server. */
export function HybridPlugins({ instanceId, type, version, restartNotice, onChanged, onOpenFolder, showAlert, showConfirm }: HybridPluginsProps) {
   const [plugins, setPlugins] = useState<Plugin[]>([]);
   const [isLoading, setIsLoading] = useState(true);
   const [loadError, setLoadError] = useState("");
   // What's being changed: a file name, a project's ID, or "upload"
   const [busy, setBusy] = useState("");
   const [searching, setSearching] = useState(false);
   const fileInput = useRef<HTMLInputElement>(null);
   const url = `/api/instances/${instanceId}/plugins`;

   // Counts the requests, so a slow answer from before a change isn't shown after it
   const request = useRef(0);
   const load = useCallback((isGone: () => boolean = () => false) => {
      const mine = ++request.current;
      const isOld = () => isGone() || mine !== request.current;
      return fetch(url).then(async (res) => {
         if (!res.ok) throw await failure(res, t("Failed to load the plugins"));
         const data = await res.json();
         if (isOld()) return;
         setPlugins(Array.isArray(data) ? data : []);
         setLoadError("");
      })
         .catch((e) => { if (!isOld()) setLoadError(messageOf(e)); })
         .finally(() => { if (!isOld()) setIsLoading(false); });
   }, [url]);

   useEffect(() => {
      let gone = false;
      void load(() => gone);
      return () => { gone = true; };
   }, [load]);

   const change = async (what: string, title: string, request: () => Promise<Response>) => {
      setBusy(what);
      try {
         const res = await request();
         if (!res.ok) throw await failure(res, t("The server didn't say why."));
      } catch (e) {
         await showAlert(messageOf(e), title);
      } finally {
         await load();
         setBusy("");
         onChanged();
      }
   };

   const post = (action: string, body: object) => fetch(`${url}/${action}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
   });

   const upload = async (e: ChangeEvent<HTMLInputElement>) => {
      const files = Array.from(e.target.files || []);
      e.target.value = "";
      for (const file of files) {
         const form = new FormData();
         form.append("file", file);
         await change("upload", t("{name} Not Added", { name: file.name }), () => fetch(`${url}/upload`, { method: "POST", body: form }));
      }
   };

   const remove = async (plugin: Plugin) => {
      const confirmed = await showConfirm(t("Remove {name}? The folder with its settings and data stays.", { name: plugin.name }), t("Remove Plugin"), { confirmLabel: t("Remove"), destructive: true });
      if (confirmed) await change(plugin.filename, t("Couldn't Remove Plugin"), () => post("delete", { filename: plugin.filename }));
   };

   const install = (hit: PluginHit) => change(hit.id, t("Plugin Not Installed"), () => post("install", { project_id: hit.id }));

   if (searching) {
      return (
         <PluginSearch
            type={type}
            version={version}
            busy={busy}
            installed={new Set(plugins.map((p) => p.id.toLowerCase()))}
            onInstall={install}
            onBack={() => setSearching(false)}
         />
      );
   }
   return (
      <div className="flex flex-col h-full bg-inset text-body" data-testid="hybrid-plugins">
         <input type="file" ref={fileInput} accept=".jar" multiple onChange={upload} className="hidden" data-testid="plugin-file-input" />
         <div className="px-5 py-3 border-b border-line-soft bg-surface flex flex-wrap items-center gap-2">
            <h3 className="text-base font-bold text-strong flex items-center gap-2 mr-auto">
               {t("Plugins ({n} installed)", { n: plugins.length })}
               {isLoading && <RefreshCw className="w-3.5 h-3.5 animate-spin text-accent-text" />}
            </h3>
            <button type="button" onClick={onOpenFolder} className="px-3 py-1.5 rounded text-xs font-medium bg-raised hover:bg-hover text-body border border-line transition-colors">
               {t("View Folder")}
            </button>
            <button
               type="button"
               onClick={() => fileInput.current?.click()}
               disabled={!!busy}
               className="flex items-center gap-2 px-3 py-1.5 rounded text-xs font-medium bg-raised hover:bg-hover text-body border border-line transition-colors disabled:opacity-50"
            >
               {busy === "upload" ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <Upload className="w-3.5 h-3.5" />}
               {t("Add File")}
            </button>
            <button
               type="button"
               onClick={() => setSearching(true)}
               className="flex items-center gap-2 px-3 py-1.5 rounded bg-accent hover:bg-accent-hover text-on-solid text-xs font-bold transition-colors"
            >
               <Plus className="w-3.5 h-3.5" /> {t("Download Plugins")}
            </button>
         </div>
         {restartNotice}
         <div className="flex-1 overflow-auto scrollbar-custom p-3">
            {loadError ? (
               <div role="alert" className="bg-danger/10 border border-danger/30 p-3 rounded flex items-start gap-2 text-xs text-danger">
                  <AlertCircle className="w-4 h-4 flex-shrink-0" /> {loadError}
               </div>
            ) : !isLoading && plugins.length === 0 ? (
               <p className="py-16 text-center text-faint italic text-xs">{t("No plugins installed. Click \"Download Plugins\" or \"Add File\" to install some.")}</p>
            ) : plugins.length > 0 && (
               <ul className="bg-panel border border-line-soft rounded divide-y divide-line-soft">
                  {plugins.map((plugin) => (
                     <li key={plugin.filename} className="px-4 py-2.5 flex items-center gap-4">
                        <Switch
                           small
                           label={t("Enable {name}", { name: plugin.name })}
                           checked={plugin.enabled}
                           disabled={!!busy}
                           onChange={(enabled) => change(plugin.filename, t("Couldn't Change Plugin"), () => post("toggle", { filename: plugin.filename, enabled }))}
                        />
                        <PluginIcon url={plugin.icon_url} />
                        <div className="flex-1 min-w-0">
                           <div className="flex items-baseline gap-2">
                              <span className={`text-sm font-semibold truncate ${plugin.enabled ? "text-body" : "text-faint"}`}>{plugin.name}</span>
                              {plugin.version && plugin.version !== "-" && <span className="text-[11px] font-mono text-faint truncate">{plugin.version}</span>}
                           </div>
                           <div className="text-[11px] text-faint truncate" title={plugin.filename}>{plugin.summary || plugin.filename}</div>
                        </div>
                        {plugin.url && <PageLink name={plugin.name} url={plugin.url} />}
                        <button
                           type="button"
                           onClick={() => remove(plugin)}
                           disabled={!!busy}
                           aria-label={t("Remove {name}", { name: plugin.name })}
                           title={t("Remove {name}", { name: plugin.name })}
                           className="p-1.5 rounded border border-danger/20 bg-danger/10 text-danger hover:bg-danger/20 transition-colors disabled:opacity-50"
                        >
                           <Trash2 className="w-3.5 h-3.5" />
                        </button>
                     </li>
                  ))}
               </ul>
            )}
         </div>
      </div>
   );
}

function PluginIcon({ url }: { url: string | null }) {
   return (
      <div className="w-8 h-8 rounded bg-raised border border-line overflow-hidden flex items-center justify-center flex-shrink-0 phone:hidden">
         {url ? <img src={url} alt="" className="w-full h-full object-cover" /> : <Box className="w-4 h-4 text-faint" />}
      </div>
   );
}

function PageLink({ name, url }: { name: string; url: string }) {
   return (
      <a href={url} target="_blank" rel="noopener noreferrer" aria-label={t("{name}'s page", { name })} title={t("{name}'s page", { name })} className="p-1.5 text-faint hover:text-strong">
         <ExternalLink className="w-3.5 h-3.5" />
      </a>
   );
}

interface PluginSearchProps {
   type: string;
   version: string;
   busy: string;
   installed: Set<string>;
   onInstall: (hit: PluginHit) => void;
   onBack: () => void;
}

function PluginSearch({ type, version, busy, installed, onInstall, onBack }: PluginSearchProps) {
   const [query, setQuery] = useState("");
   // What was searched for last. Nothing at first, which gives the most popular ones.
   const [asked, setAsked] = useState({ text: "" });
   const [answer, setAnswer] = useState<{ to: object; hits: PluginHit[]; error: string } | null>(null);
   const isSearching = answer?.to !== asked;
   const { hits, error } = answer ?? { hits: [], error: "" };

   useEffect(() => {
      let gone = false;
      const show = (found: PluginHit[], problem = "") => { if (!gone) setAnswer({ to: asked, hits: found, error: problem }); };
      const params = new URLSearchParams({ q: asked.text, class_type: "plugin", loader: type, mc_version: version || "latest" });
      fetch(`/api/mods/search/modrinth?${params}`)
         .then(async (res) => {
            if (!res.ok) throw await failure(res, t("The search failed."));
            const data = await res.json();
            show(Array.isArray(data) ? data : []);
         })
         .catch((e) => show([], messageOf(e)));
      return () => { gone = true; };
   }, [asked, type, version]);

   const submit = (e: FormEvent) => {
      e.preventDefault();
      setAsked({ text: query });
   };

   return (
      <div className="flex flex-col h-full bg-panel text-body" data-testid="plugin-search">
         <form onSubmit={submit} className="p-4 border-b border-line bg-surface flex flex-wrap items-center gap-3">
            <button
               type="button"
               onClick={onBack}
               className="flex items-center gap-1.5 px-3 py-1.5 hover:bg-hover text-soft hover:text-strong rounded border border-line transition-colors text-xs font-bold"
            >
               <ArrowLeft className="w-4 h-4" /> {t("Back to Plugins")}
            </button>
            <div className="flex-1 min-w-48 relative">
               <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-faint" />
               <input
                  type="text"
                  aria-label={t("Search plugins")}
                  placeholder={t("Search Modrinth for plugins...")}
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  className="w-full bg-inset border border-line pl-10 pr-4 py-1.5 rounded focus:outline-none focus:border-accent-line text-sm"
               />
            </div>
            <button type="submit" className="px-5 py-1.5 bg-accent hover:bg-accent-hover text-on-solid rounded font-bold text-sm transition-colors">{t("Search")}</button>
         </form>
         <div className="flex-1 overflow-auto scrollbar-custom p-4">
            {isSearching ? (
               <div className="py-12 flex justify-center"><RefreshCw className="w-6 h-6 text-accent-text animate-spin" /></div>
            ) : error ? (
               <p role="alert" className="py-12 text-center text-sm text-danger">{error}</p>
            ) : hits.length === 0 ? (
               <p className="py-12 text-center text-sm text-faint">{t("No plugins found for this server's Minecraft version.")}</p>
            ) : (
               <ul className="grid grid-cols-1 gap-2">
                  {hits.map((hit) => (
                     <li key={hit.id} className="flex items-center gap-4 p-3 rounded-lg border border-line bg-surface">
                        <PluginIcon url={hit.icon_url} />
                        <div className="flex-1 min-w-0">
                           <h5 className="font-bold text-sm truncate">{hit.name}</h5>
                           <p className="text-[11px] text-muted line-clamp-2">{hit.summary}</p>
                           <p className="text-[11px] text-faint font-mono">{t("By {author} • {downloads} downloads", { author: hit.author, downloads: hit.downloads.toLocaleString(locale()) })}</p>
                        </div>
                        <PageLink name={hit.name} url={hit.url} />
                        {installed.has(hit.id.toLowerCase()) ? (
                           <span className="flex items-center gap-1 text-ok text-[11px] font-bold bg-ok/10 px-2 py-0.5 rounded border border-ok/20"><Check className="w-3 h-3" /> {t("Installed")}</span>
                        ) : (
                           <button
                              type="button"
                              onClick={() => onInstall(hit)}
                              disabled={!!busy}
                              aria-label={t("Install {name}", { name: hit.name })}
                              title={t("Also installs the plugins it requires")}
                              className="flex items-center gap-1.5 px-3 py-1 bg-accent-line/10 hover:bg-accent text-accent-text hover:text-on-solid rounded border border-accent-line/30 text-xs font-bold transition-colors disabled:opacity-50"
                           >
                              {busy === hit.id ? <RefreshCw className="w-3 h-3 animate-spin" /> : <Plus className="w-3 h-3" />} {t("Install")}
                           </button>
                        )}
                     </li>
                  ))}
               </ul>
            )}
         </div>
      </div>
   );
}
