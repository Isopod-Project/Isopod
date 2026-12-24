import { useCallback, useEffect, useRef, useState, type DragEvent, type FormEvent, type ReactNode } from "react";
import { AlertTriangle, ArrowLeft, Check, ChevronDown, ChevronRight, Copy, Download, ExternalLink, FolderOpen, Globe, Package, Plus, RefreshCw, RotateCcw, Search, Trash2, Upload as UploadIcon } from "lucide-react";
import { HelpButton } from "./HelpButton";
import { Switch } from "./Switch";
import type { ShowAlert, ShowConfirm, ShowPrompt, ShowToast } from "../lib/dialogs";
import { droppedUploads, folderUpload, type Upload } from "../lib/droppedFiles";
import { request, RequestError } from "../lib/request";
import { formatBytes } from "../lib/utils";

// The worlds in a server's folder and their datapacks (#51). Mount it with a key per server.

type Dimension = "nether" | "end";
type World = {
   name: string; in_use: boolean; exists: boolean; level_name: string | null; version: string | null;
   modified: number | null; size: number; dimensions: Partial<Record<Dimension, { size: number }>>;
};
type Worlds = { worlds: World[]; bedrock: boolean; snapshots: boolean };
type Pack = {
   filename: string; enabled: boolean; description: string; broken: boolean;
   project: string | null; name: string | null; icon_url: string | null; url: string | null;
};
type Packs = { packs: Pack[]; state: "stopped" | "ready" | "busy" };
type Hit = { id: string; name: string; summary: string; icon_url: string | null; author: string; downloads: number; url: string };

const DIMENSIONS: Record<Dimension, string> = { nether: "The Nether", end: "The End" };
const sizeOf = (bytes: number) => bytes < 1024 ** 2 ? "Under 1 MB" : formatBytes(bytes);
const errorText = (e: unknown) => e instanceof Error ? e.message : "Something went wrong. Try again.";
const button = "flex items-center gap-1.5 px-3 py-1.5 rounded border border-line bg-raised hover:bg-hover text-body text-xs font-medium transition-colors disabled:opacity-50 disabled:pointer-events-none";
const spinning = (busy: boolean, icon: ReactNode) => busy ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : icon;
const packName = (pack: Pack) => pack.name || pack.filename.replace(/\.zip(\.disabled)?$/i, "");

interface Dialogs { showAlert: ShowAlert; showConfirm: ShowConfirm; showPrompt: ShowPrompt; showToast: ShowToast }

interface WorldsPanelProps extends Dialogs {
   instanceId: string;
   /** The server's type and version, for what Modrinth has for it */
   type: string;
   version: string;
   isRunning: boolean;
   /** The world's name as it's saved in the settings */
   level: string;
   canExport: boolean;
   /** A snapshot may have been taken */
   onChanged: () => void;
}

export function WorldsPanel({ instanceId, type, version, isRunning, level, canExport, onChanged, ...dialogs }: WorldsPanelProps) {
   const { showAlert, showConfirm, showPrompt, showToast } = dialogs;
   const [found, setFound] = useState<Worlds | null>(null);
   const [error, setError] = useState("");
   // What's being done to which world, such as "export world"
   const [busy, setBusy] = useState("");
   // Which worlds show their datapacks. At first the one in use does.
   const [open, setOpen] = useState<Record<string, boolean>>({});
   const url = `/api/instances/${instanceId}/worlds`;

   const loads = useRef(0);
   const load = useCallback(() => {
      const mine = ++loads.current;
      return request(url).then(
         (answer: Worlds) => { if (mine === loads.current) { setFound(answer); setError(""); } },
         e => { if (mine === loads.current) setError(errorText(e)); });
   }, [url]);
   // The server makes its world while it starts
   useEffect(() => { void load(); }, [load, isRunning, level]);

   const act = async (what: string, title: string, work: () => Promise<void>) => {
      setBusy(what);
      try {
         await work();
      } catch (e) {
         await showAlert(errorText(e), title);
      } finally {
         await load();
         setBusy("");
      }
   };

   const exportWorld = (world: World) => act(`export ${world.name}`, "Export Failed", async () => {
      const { download } = await request(`${url}/export`, "POST", { world: world.name });
      const link = document.createElement("a");
      link.href = download;
      link.download = "";
      document.body.appendChild(link);
      link.click();
      link.remove();
   });

   const duplicate = async (world: World) => {
      const name = await showPrompt("Name of the copy. It's the name of its folder too.", `${world.name}-copy`, "Duplicate World", { confirmLabel: "Duplicate" });
      if (!name?.trim()) return;
      await act(`duplicate ${world.name}`, "World Not Duplicated", async () => {
         const copy = await request(`${url}/duplicate`, "POST", { world: world.name, name });
         showToast(`Copied to ${copy.name}. To play in it, enter that name under World Settings.`);
      });
   };

   const reset = async (world: World, dimension: Dimension) => {
      const label = DIMENSIONS[dimension];
      const undo = found?.snapshots ? "A snapshot is taken first, so you can roll back." : "Snapshots are off for this server, so this can't be undone.";
      const dragon = dimension === "end" ? " The dragon comes back too." : "";
      if (!await showConfirm(
         `Everything built or stored in ${label} of ${world.name} is deleted, and the server makes it anew with the same seed.${dragon} The Overworld and what players carry stay. ` +
         `Players who logged out in ${label} should leave it first: they come back at the same spot, which can be inside a wall. ${undo}`,
         `Reset ${label}?`, { confirmLabel: `Reset ${label}`, destructive: true })) return;
      await act(`${dimension} ${world.name}`, `${label} Not Reset`, async () => {
         await request(`${url}/reset`, "POST", { world: world.name, dimension, snapshot: !!found?.snapshots });
         showToast(`${label} is reset. The server makes it anew when it starts.`);
         onChanged();
      });
   };

   const worlds = found?.worlds ?? [];
   return (
      <section aria-label="Worlds">
         <div className="flex items-center gap-3 mb-2">
            <Globe className="w-8 h-8 text-accent-text" />
            <h3 className="text-2xl font-bold text-strong">Worlds</h3>
            <HelpButton topic="worlds" iconClassName="w-5 h-5" />
            {!!busy && <span role="status" className="flex items-center gap-2 text-xs text-muted"><RefreshCw className="w-3.5 h-3.5 animate-spin" /> Working. A large world takes a while.</span>}
         </div>
         <p className="text-faint text-sm mb-4">{found?.bedrock ? "The worlds in this server's folder." : "The worlds in this server's folder and their datapacks."} Changes here apply right away; no need to save.</p>

         {error && (
            <div role="alert" className="flex items-center justify-between gap-3 text-sm text-danger mb-4">
               {error}
               <button type="button" onClick={() => void load()} className={button}><RefreshCw className="w-3.5 h-3.5" /> Retry</button>
            </div>
         )}
         {!found && !error && <p className="text-sm text-faint">Looking for worlds...</p>}
         {found && !worlds.length && <p className="text-sm text-faint">There's no world yet. The server makes one when it starts.</p>}

         <ul className="space-y-4">
            {worlds.map(world => {
               const shown = !found?.bedrock && (open[world.name] ?? world.in_use);
               const dimensions = (Object.keys(DIMENSIONS) as Dimension[]).filter(d => world.dimensions[d]);
               return (
                  <li key={world.name} aria-label={world.name} className="bg-surface border border-line rounded-xl">
                     <div className="p-4 flex flex-wrap items-start gap-3">
                        <div className="flex-1 basis-56 min-w-0">
                           <h4 className="font-bold text-strong break-words">
                              {world.name}
                              {world.in_use && <span className="ml-2 align-middle text-[11px] font-bold text-ok bg-ok/10 border border-ok/20 rounded px-1.5 py-0.5">In use</span>}
                           </h4>
                           {world.level_name && world.level_name !== world.name && <p className="text-xs text-muted break-words">Named {world.level_name}</p>}
                           <p className="text-xs text-faint">
                              {world.exists
                                 ? [sizeOf(world.size), world.version && `Minecraft ${world.version}`, world.modified && `Saved ${new Date(world.modified * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}`].filter(Boolean).join(" · ")
                                 : isRunning ? "The server hasn't saved this world yet." : "The server makes this world when it starts. Add datapacks that change how it's generated before that."}
                           </p>
                        </div>
                        {world.exists && (
                           <div className="flex flex-wrap gap-2">
                              <button type="button" disabled={!!busy} onClick={() => void duplicate(world)} aria-label={`Duplicate ${world.name}`} className={button}>
                                 {spinning(busy === `duplicate ${world.name}`, <Copy className="w-3.5 h-3.5" />)} Duplicate
                              </button>
                              {canExport && <button type="button" disabled={!!busy} onClick={() => void exportWorld(world)} aria-label={`Export ${world.name}`} className={button}>
                                 {spinning(busy === `export ${world.name}`, <Download className="w-3.5 h-3.5" />)} Export
                              </button>}
                           </div>
                        )}
                     </div>
                     {dimensions.length > 0 && (
                        <div className="px-4 py-3 border-t border-line-soft space-y-2">
                           {dimensions.map(dimension => (
                              <div key={dimension} className="flex items-center gap-3 text-sm">
                                 <span className="flex-1 text-body">{DIMENSIONS[dimension]} <span className="ml-1 text-xs text-faint">{sizeOf(world.dimensions[dimension]!.size)}</span></span>
                                 <button type="button" disabled={!!busy || isRunning} onClick={() => void reset(world, dimension)} aria-label={`Reset ${DIMENSIONS[dimension]} of ${world.name}`}
                                    className="flex items-center gap-1.5 px-3 py-1.5 rounded border border-danger/20 bg-danger/10 hover:bg-danger/20 text-danger text-xs font-medium transition-colors disabled:opacity-50 disabled:pointer-events-none">
                                    {spinning(busy === `${dimension} ${world.name}`, <RotateCcw className="w-3.5 h-3.5" />)} Reset
                                 </button>
                              </div>
                           ))}
                           {isRunning && <p className="text-xs text-faint">Stop the server to reset a dimension.</p>}
                        </div>
                     )}
                     {!found?.bedrock && (
                        <div className="border-t border-line-soft">
                           <button type="button" aria-expanded={shown} onClick={() => setOpen(o => ({ ...o, [world.name]: !shown }))}
                              className="w-full px-4 py-3 flex items-center gap-2 text-sm font-bold text-soft hover:text-strong text-left">
                              {shown ? <ChevronDown className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />} Datapacks
                              <span className="sr-only"> of {world.name}</span>
                           </button>
                           {shown && <Datapacks instanceId={instanceId} world={world.name} type={type} version={version} isRunning={world.in_use && isRunning} {...dialogs} />}
                        </div>
                     )}
                  </li>
               );
            })}
         </ul>
      </section>
   );
}

interface DatapacksProps extends Dialogs {
   instanceId: string;
   world: string;
   type: string;
   version: string;
   /** The server runs with this world */
   isRunning: boolean;
}

function Datapacks({ instanceId, world, type, version, isRunning, showAlert, showConfirm, showToast }: DatapacksProps) {
   const [found, setFound] = useState<Packs | null>(null);
   const [error, setError] = useState("");
   // A file name, a project's ID, or "upload"
   const [busy, setBusy] = useState("");
   const [searching, setSearching] = useState(false);
   const [isOver, setIsOver] = useState(false);
   const fileInput = useRef<HTMLInputElement>(null);
   const folderInput = useRef<HTMLInputElement>(null);
   const url = `/api/instances/${instanceId}/datapacks`;

   const loads = useRef(0);
   const load = useCallback(() => {
      const mine = ++loads.current;
      return request(`${url}?${new URLSearchParams({ world })}`).then(
         (answer: Packs) => { if (mine === loads.current) { setFound(answer); setError(""); } },
         e => { if (mine === loads.current) setError(errorText(e)); });
   }, [url, world]);
   useEffect(() => { void load(); }, [load, isRunning]);
   // Until the server is online it can't say which are on
   const waiting = isRunning && found?.state === "busy";
   useEffect(() => {
      if (!waiting) return;
      let timer: ReturnType<typeof setTimeout>;
      // Only after the last answer, or a slow server's would always be out of date
      const again = () => { timer = setTimeout(() => void load().then(() => { if (!gone) again(); }), 5000); };
      let gone = false;
      again();
      return () => { gone = true; clearTimeout(timer); };
   }, [waiting, load]);

   const change = async (what: string, title: string, work: () => Promise<void>) => {
      setBusy(what);
      try {
         await work();
      } catch (e) {
         await showAlert(errorText(e), title);
      } finally {
         await load();
         setBusy("");
      }
   };

   const added = async (name: string, answer: { active: boolean; problem: string | null }) => {
      if (answer.problem) await showAlert(`${name} was added, but it isn't on. ${answer.problem}`, "Datapack Not On", "warning");
      else showToast(answer.active ? `${name} is on. If it changes how land is made, restart the server.` : `${name} was added. It loads when the server starts.`);
   };

   const upload = async (uploads: Upload[]) => {
      for (const { name, files } of uploads) {
         await change("upload", `${name} Not Added`, async () => {
            if (!files.length) throw new Error("The folder is empty.");
            const form = new FormData();
            form.append("world", world);
            for (const { path, file } of files) form.append("files", file, path);
            const res = await fetch(`${url}/upload`, { method: "POST", body: form }).catch(() => { throw new RequestError("Can't reach Isopod."); });
            const answer = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(typeof answer.detail === "string" ? answer.detail : "The upload failed.");
            await added(name, answer);
         });
      }
   };

   const install = (hit: Hit) => change(hit.id, "Datapack Not Installed", async () =>
      added(hit.name, await request(`${url}/install`, "POST", { world, project_id: hit.id })));

   const toggle = (pack: Pack, enabled: boolean) => change(pack.filename, "Couldn't Change Datapack", async () => {
      await request(`${url}/toggle`, "POST", { world, filename: pack.filename, enabled });
   });

   const remove = async (pack: Pack) => {
      if (!await showConfirm(`Delete ${packName(pack)} from ${world}? Blocks and items it added can disappear from the world.`, "Delete Datapack", { confirmLabel: "Delete", destructive: true })) return;
      await change(pack.filename, "Datapack Not Deleted", async () => { await request(`${url}/delete`, "POST", { world, filename: pack.filename }); });
   };

   const drop = (e: DragEvent) => {
      e.preventDefault();
      setIsOver(false);
      if (busy) return;
      const uploads = droppedUploads(e.dataTransfer);
      void uploads.then(upload, () => showAlert("The dropped files couldn't be read.", "Datapack Not Added"));
   };
   const isFiles = (e: DragEvent) => e.dataTransfer.types.includes("Files");

   if (searching) {
      return <DatapackSearch type={type} version={version} busy={busy} installed={new Set(found?.packs.flatMap(p => p.url?.split("/").pop() ?? []))} onInstall={hit => void install(hit)} onBack={() => setSearching(false)} />;
   }
   const canToggle = !busy && found?.state !== "busy";
   return (
      <div
         data-testid="datapacks"
         onDragOver={e => { if (isFiles(e)) { e.preventDefault(); setIsOver(true); } }}
         onDragLeave={e => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setIsOver(false); }}
         onDrop={drop}
         className={`mx-4 mb-4 rounded-lg border ${isOver ? "border-accent-line bg-accent-line/10" : "border-line bg-inset"}`}
      >
         <div className="p-3 flex flex-wrap gap-2 border-b border-line-soft">
            <input ref={fileInput} type="file" accept=".zip" multiple className="hidden" data-testid="datapack-file"
               onChange={e => { void upload([...(e.target.files ?? [])].map(file => ({ name: file.name, files: [{ path: file.name, file }] }))); e.target.value = ""; }} />
            <input ref={folderInput} type="file" className="hidden" data-testid="datapack-folder" {...{ webkitdirectory: "" }}
               onChange={e => { const files = [...(e.target.files ?? [])]; if (files.length) void upload([folderUpload(files)]); e.target.value = ""; }} />
            <button type="button" disabled={!!busy || !!error} onClick={() => setSearching(true)} className="flex items-center gap-1.5 px-3 py-1.5 rounded bg-accent hover:bg-accent-hover text-on-solid text-xs font-bold transition-colors disabled:opacity-50">
               <Plus className="w-3.5 h-3.5" /> Browse Modrinth
            </button>
            <button type="button" disabled={!!busy || !!error} onClick={() => fileInput.current?.click()} className={button}>{spinning(busy === "upload", <UploadIcon className="w-3.5 h-3.5" />)} Add File</button>
            <button type="button" disabled={!!busy || !!error} onClick={() => folderInput.current?.click()} className={button}><FolderOpen className="w-3.5 h-3.5" /> Add Folder</button>
         </div>
         {waiting && <p role="status" className="px-3 pt-3 text-xs text-warn">The server isn't online yet, or it's asleep. You can turn datapacks on and off when it's online or stopped.</p>}
         {error ? (
            <div role="alert" className="p-3 flex items-center justify-between gap-3 text-xs text-danger">
               {error}
               <button type="button" onClick={() => void load()} className={button}><RefreshCw className="w-3.5 h-3.5" /> Retry</button>
            </div>
         ) : !found ? (
            <p className="p-3 text-xs text-faint">Loading...</p>
         ) : !found.packs.length ? (
            <p className="p-6 text-center text-xs text-faint">No datapacks. Drop a .zip file or a folder here, or browse Modrinth.</p>
         ) : (
            <ul aria-label={`Datapacks of ${world}`} className="divide-y divide-line-soft">
               {found.packs.map(pack => (
                  <li key={pack.filename} className="px-3 py-2.5 flex items-center gap-3">
                     <Switch small label={`Enable ${packName(pack)}`} checked={pack.enabled} disabled={!canToggle} onChange={enabled => void toggle(pack, enabled)} />
                     <PackIcon url={pack.icon_url} />
                     <div className="flex-1 min-w-0">
                        <p className={`text-sm font-semibold truncate ${pack.enabled ? "text-body" : "text-faint"}`} title={pack.filename}>{packName(pack)}</p>
                        {pack.broken
                           ? <p className="flex items-center gap-1 text-[11px] text-warn"><AlertTriangle className="w-3 h-3 shrink-0" /> It has no readable pack.mcmeta, so the server can't load it.</p>
                           : pack.description && <p className="text-[11px] text-faint truncate" title={pack.description}>{pack.description}</p>}
                     </div>
                     {busy === pack.filename && <RefreshCw className="w-3.5 h-3.5 animate-spin text-accent-text" />}
                     {pack.url && <PageLink name={packName(pack)} url={pack.url} />}
                     <button type="button" onClick={() => void remove(pack)} disabled={!!busy} aria-label={`Delete ${packName(pack)}`} title={`Delete ${packName(pack)}`}
                        className="p-1.5 rounded border border-danger/20 bg-danger/10 text-danger hover:bg-danger/20 transition-colors disabled:opacity-50">
                        <Trash2 className="w-3.5 h-3.5" />
                     </button>
                  </li>
               ))}
            </ul>
         )}
      </div>
   );
}

function PackIcon({ url }: { url: string | null }) {
   return (
      <div className="w-8 h-8 rounded bg-raised border border-line overflow-hidden flex items-center justify-center shrink-0 phone:hidden">
         {url ? <img src={url} alt="" className="w-full h-full object-cover" /> : <Package className="w-4 h-4 text-faint" />}
      </div>
   );
}

function PageLink({ name, url }: { name: string; url: string }) {
   return (
      <a href={url} target="_blank" rel="noopener noreferrer" aria-label={`${name}'s page`} title={`${name}'s page`} className="p-1.5 text-faint hover:text-strong">
         <ExternalLink className="w-3.5 h-3.5" />
      </a>
   );
}

interface DatapackSearchProps {
   type: string;
   version: string;
   busy: string;
   /** Modrinth's names in URLs */
   installed: Set<string>;
   onInstall: (hit: Hit) => void;
   onBack: () => void;
}

function DatapackSearch({ type, version, busy, installed, onInstall, onBack }: DatapackSearchProps) {
   const [query, setQuery] = useState("");
   // Nothing at first, which gives the most popular ones. A new object searches again.
   const [asked, setAsked] = useState({ text: "" });
   const [answer, setAnswer] = useState<{ to: object; hits: Hit[]; error: string } | null>(null);
   const isSearching = answer?.to !== asked;
   const box = useRef<HTMLInputElement>(null);
   useEffect(() => { box.current?.focus(); }, []);

   useEffect(() => {
      let gone = false;
      const params = new URLSearchParams({ q: asked.text, class_type: "datapack", loader: type, mc_version: version || "latest" });
      request(`/api/mods/search/modrinth?${params}`).then(
         hits => { if (!gone) setAnswer({ to: asked, hits: Array.isArray(hits) ? hits : [], error: "" }); },
         e => { if (!gone) setAnswer({ to: asked, hits: [], error: errorText(e) }); });
      return () => { gone = true; };
   }, [asked, type, version]);

   const submit = (e: FormEvent) => {
      e.preventDefault();
      setAsked({ text: query });
   };

   return (
      <div data-testid="datapack-search" className="mx-4 mb-4 rounded-lg border border-line bg-inset">
         <form onSubmit={submit} className="p-3 border-b border-line-soft flex flex-wrap items-center gap-2">
            <button type="button" onClick={onBack} className={button}><ArrowLeft className="w-3.5 h-3.5" /> Back</button>
            <input ref={box} type="search" aria-label="Search datapacks" placeholder="Search Modrinth for datapacks..." value={query} onChange={e => setQuery(e.target.value)}
               className="flex-1 min-w-40 bg-sunken border border-line px-3 py-1.5 rounded focus:outline-none focus:border-accent-line text-sm" />
            <button type="submit" className="flex items-center gap-1.5 px-4 py-1.5 bg-accent hover:bg-accent-hover text-on-solid rounded font-bold text-xs transition-colors"><Search className="w-3.5 h-3.5" /> Search</button>
         </form>
         <div className="max-h-[28rem] overflow-auto scrollbar-custom">
            {isSearching ? (
               <div className="py-10 flex justify-center"><RefreshCw className="w-5 h-5 text-accent-text animate-spin" /></div>
            ) : answer.error ? (
               <p role="alert" className="py-10 px-3 text-center text-sm text-danger">{answer.error}</p>
            ) : !answer.hits.length ? (
               <p className="py-10 px-3 text-center text-sm text-faint">No datapacks found for this server's Minecraft version.</p>
            ) : (
               <ul aria-label="Found datapacks" className="divide-y divide-line-soft">
                  {answer.hits.map(hit => (
                     <li key={hit.id} className="flex items-center gap-3 p-3">
                        <PackIcon url={hit.icon_url} />
                        <div className="flex-1 min-w-0">
                           <p className="font-bold text-sm truncate">{hit.name}</p>
                           <p className="text-[11px] text-muted line-clamp-2">{hit.summary}</p>
                           <p className="text-[11px] text-faint">By {hit.author} · {hit.downloads.toLocaleString()} downloads</p>
                        </div>
                        <PageLink name={hit.name} url={hit.url} />
                        {installed.has(hit.id) ? (
                           <span className="flex items-center gap-1 text-ok text-[11px] font-bold bg-ok/10 px-2 py-0.5 rounded border border-ok/20"><Check className="w-3 h-3" /> Installed</span>
                        ) : (
                           <button type="button" disabled={!!busy} onClick={() => onInstall(hit)} aria-label={`Install ${hit.name}`} title="Also installs the datapacks it requires" className={button}>
                              {spinning(busy === hit.id, <Plus className="w-3.5 h-3.5" />)} Install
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
