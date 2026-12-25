import { Switch } from "./Switch";
import { useCallback, useEffect, useRef, useState, type ChangeEvent } from "react";
import { AlertCircle, Box, FlaskConical, Image as ImageIcon, Plus, RefreshCw, Trash2 } from "lucide-react";
import { BEDROCK_ADDON_EXTENSIONS, BEDROCK_ADDONS_NOTE, BEDROCK_RESOURCE_PACK_EXTENSIONS, BEDROCK_RESOURCE_PACKS_NOTE } from "../lib/bedrock";
import type { ShowAlert, ShowConfirm } from "../lib/dialogs";
import { msg, t, tn } from "../lib/i18n";

// Matches bedrock_addons.list_addons in backend/bedrock_addons.py
interface Addon {
   uuid: string | null;
   name: string;
   description: string;
   version: string;
   type: "behavior" | "resource";
   folder: string;
   enabled: boolean;
   beta_apis: string[];
   missing_dependencies: string[];
   error: string | null;
}

type PackKind = Addon["type"];

interface BedrockAddonsPanelProps {
   instanceId: string;
   // Which packs the tab lists: behavior packs in Add-ons, resource packs in Resource Packs
   kind: PackKind;
   isRunning: boolean;
   showAlert: ShowAlert;
   showConfirm: ShowConfirm;
   // Resource Packs only: whether players must accept the packs (texturepack-required), kept in the Edit window's config
   packRequired?: boolean;
   onPackRequiredChange?: (required: boolean) => void;
}

const errorDetail = async (res: Response, fallback: string) => {
   try {
      const data = await res.json();
      return data.detail || fallback;
   } catch {
      return fallback;
   }
};

const TYPE_LABELS = { behavior: msg("Behavior pack"), resource: msg("Resource pack") };

const TAB_TEXT = {
   behavior: {
      title: msg("Add-ons"),
      installed: msg("Add-ons ({n} installed)"),
      error: msg("Add-on Error"),
      notChanged: msg("Couldn't change the add-on"),
      notRemoved: msg("Couldn't remove the add-on"),
      restart: msg("Restart the server to apply your add-on changes."),
      testId: "bedrock-addons",
      extensions: BEDROCK_ADDON_EXTENSIONS,
      note: BEDROCK_ADDONS_NOTE,
      empty: msg("No add-ons installed. Click \"Add File\" to install a .mcpack or .mcaddon."),
   },
   resource: {
      title: msg("Resource Packs"),
      installed: msg("Resource Packs ({n} installed)"),
      error: msg("Resource Pack Error"),
      notChanged: msg("Couldn't change the resource pack"),
      notRemoved: msg("Couldn't remove the resource pack"),
      restart: msg("Restart the server to apply your resource pack changes."),
      testId: "bedrock-resource-packs",
      extensions: BEDROCK_RESOURCE_PACK_EXTENSIONS,
      note: BEDROCK_RESOURCE_PACKS_NOTE,
      empty: msg("No resource packs installed. Click \"Add File\" to install a .mcpack."),
   },
};

/**
 * The Add-ons and Resource Packs tabs of a Bedrock server: install .mcpack/.mcaddon files
 * and turn packs on or off for the world. Each tab lists one kind of pack.
 */
export function BedrockAddonsPanel({ instanceId, kind, isRunning, showAlert, showConfirm, packRequired, onPackRequiredChange }: BedrockAddonsPanelProps) {
   const text = TAB_TEXT[kind];
   const [allAddons, setAllAddons] = useState<Addon[]>([]);
   const addons = allAddons.filter((a) => a.type === kind);
   const [world, setWorld] = useState("");
   const [isLoading, setIsLoading] = useState(true);
   const [loadError, setLoadError] = useState<string | null>(null);
   const [isUploading, setIsUploading] = useState(false);
   const [busyId, setBusyId] = useState<string | null>(null);
   // Something changed since the tab opened, so the server needs a restart to load it
   const [changed, setChanged] = useState(false);
   const fileInput = useRef<HTMLInputElement>(null);

   const fetchAddons = useCallback(async () => {
      try {
         const res = await fetch(`/api/instances/${instanceId}/addons`);
         if (!res.ok) throw new Error(await errorDetail(res, t("Failed to load add-ons")));
         const data = await res.json();
         setAllAddons(Array.isArray(data.addons) ? data.addons : []);
         setWorld(data.world || "");
         setLoadError(null);
      } catch (e) {
         setLoadError((e as Error).message);
      } finally {
         setIsLoading(false);
      }
   }, [instanceId]);

   useEffect(() => {
      setIsLoading(true);
      setChanged(false);
      fetchAddons();
   }, [fetchAddons]);

   const upload = async (e: ChangeEvent<HTMLInputElement>) => {
      const files = Array.from(e.target.files || []);
      e.target.value = "";
      if (files.length === 0) return;
      setIsUploading(true);
      try {
         for (const file of files) {
            const form = new FormData();
            form.append("file", file);
            if (kind === "resource") form.append("type", "resource");
            const res = await fetch(`/api/instances/${instanceId}/addons/upload`, { method: "POST", body: form });
            if (!res.ok) {
               await showAlert(await errorDetail(res, t("{name} wasn't installed.", { name: file.name })), kind === "resource" ? t("Resource Pack Not Installed") : t("Add-on Not Installed"));
               continue;
            }
            setChanged(true);
         }
      } finally {
         setIsUploading(false);
         await fetchAddons();
      }
   };

   const toggle = async (addon: Addon) => {
      if (!addon.uuid) return;
      setBusyId(addon.uuid);
      try {
         const res = await fetch(`/api/instances/${instanceId}/addons/toggle`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ uuid: addon.uuid, enabled: !addon.enabled }),
         });
         if (!res.ok) throw new Error(await errorDetail(res, t(text.notChanged)));
         setChanged(true);
         await fetchAddons();
      } catch (e) {
         await showAlert((e as Error).message, t(text.error));
      } finally {
         setBusyId(null);
      }
   };

   const remove = async (addon: Addon) => {
      if (!addon.uuid) return;
      const confirmed = await showConfirm(t("Remove {name}? Its files are deleted and the world stops using it.", { name: addon.name }), kind === "resource" ? t("Remove Resource Pack") : t("Remove Add-on"), { confirmLabel: t("Remove"), destructive: true });
      if (!confirmed) return;
      setBusyId(addon.uuid);
      try {
         const res = await fetch(`/api/instances/${instanceId}/addons/delete`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ uuid: addon.uuid }),
         });
         if (!res.ok) throw new Error(await errorDetail(res, t(text.notRemoved)));
         setChanged(true);
         await fetchAddons();
      } catch (e) {
         await showAlert((e as Error).message, t(text.error));
      } finally {
         setBusyId(null);
      }
   };

   return (
      <div className="flex flex-col h-full bg-inset text-body" data-testid={text.testId}>
         <input
            type="file"
            ref={fileInput}
            accept={text.extensions.join(",")}
            multiple
            onChange={upload}
            className="hidden"
            data-testid="addon-file-input"
         />

         <div className="px-5 py-3 border-b border-line-soft bg-surface flex items-center justify-between gap-4">
            <h3 className="text-base font-bold text-strong flex items-center gap-2">
               {t(text.installed, { n: addons.length })}
               {isLoading && <RefreshCw className="w-3.5 h-3.5 animate-spin text-accent-text" />}
               {world && <span className="text-[11px] font-normal text-faint">{t("World: {world}", { world })}</span>}
            </h3>
            <button
               type="button"
               onClick={() => fileInput.current?.click()}
               disabled={isUploading}
               className="flex items-center gap-2 px-3 py-1.5 rounded bg-accent hover:bg-accent-hover text-on-solid text-xs font-bold transition-all disabled:opacity-50"
            >
               {isUploading ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <Plus className="w-3.5 h-3.5" />}
               {isUploading ? t("Installing...") : t("Add File")}
            </button>
         </div>

         <div className="flex-1 overflow-auto scrollbar-custom p-4 space-y-3">
            <div role="note" className="bg-surface border border-line p-3 rounded flex items-start gap-2 text-[11px] text-muted">
               <AlertCircle className="w-3.5 h-3.5 mt-px flex-shrink-0 text-accent-text" />
               <span>{t(text.note)}</span>
            </div>

            {kind === "resource" && onPackRequiredChange && (
               <div className="bg-surface border border-line p-3 rounded flex items-center justify-between gap-4">
                  <div>
                     <div className="text-xs font-bold text-body">{t("Require pack")}</div>
                     <div className="text-[11px] text-faint">
                        {t("Players must accept the server's resource packs to join. When it's off they're asked and can decline. Saved with Save Changes.")}
                     </div>
                  </div>
                  <Switch small label={t("Require pack")} checked={!!packRequired} onChange={onPackRequiredChange} />
               </div>
            )}

            {loadError && (
               <div role="alert" className="bg-danger/10 border border-danger/30 p-3 rounded flex items-start gap-2 text-[11px] text-danger">
                  <AlertCircle className="w-3.5 h-3.5 mt-px flex-shrink-0" />
                  <span>{loadError}</span>
               </div>
            )}

            {changed && isRunning && (
               <div role="status" className="bg-warn/10 border border-warn/30 p-3 rounded flex items-start gap-2 text-[11px] text-warn">
                  <AlertCircle className="w-3.5 h-3.5 mt-px flex-shrink-0" />
                  <span>{t(text.restart)}</span>
               </div>
            )}

            {!isLoading && !loadError && addons.length === 0 ? (
               <div className="py-16 text-center text-faint italic text-xs">
                  {t(text.empty)}
               </div>
            ) : (
               <div className="bg-panel border border-line-soft rounded divide-y divide-line-soft">
                  {addons.map((addon) => (
                     <div key={`${addon.type}/${addon.folder}`} className="px-4 py-3 flex items-center gap-4" data-testid="addon-row">
                        <Switch small label={t("Enable {name}", { name: addon.name })} checked={addon.enabled} onChange={() => toggle(addon)} disabled={!addon.uuid || busyId === addon.uuid} />
                        {addon.type === "behavior"
                           ? <Box className="w-4 h-4 text-faint flex-shrink-0" />
                           : <ImageIcon className="w-4 h-4 text-faint flex-shrink-0" />}
                        <div className="flex-1 min-w-0">
                           <div className="flex items-baseline gap-2">
                              <span className="text-sm font-semibold text-body truncate">{addon.name}</span>
                              {addon.version && <span className="text-[11px] font-mono text-faint">{addon.version}</span>}
                           </div>
                           <div className="text-[11px] text-faint truncate">
                              {t(TYPE_LABELS[addon.type])}{addon.description ? ` · ${addon.description}` : ""}
                           </div>
                           {addon.error && <div className="text-[11px] text-danger">{addon.error}</div>}
                           {addon.beta_apis.length > 0 && (
                              <div className="mt-1 flex items-start gap-1.5 text-[11px] text-warn">
                                 <FlaskConical className="w-3.5 h-3.5 mt-px flex-shrink-0" />
                                 <span>
                                    {t("Uses experimental Beta APIs. It only works if the world has the Beta APIs experiment on, which is set when the world is created in the game.")}
                                 </span>
                              </div>
                           )}
                           {addon.missing_dependencies.length > 0 && (
                              <div className="mt-1 flex items-start gap-1.5 text-[11px] text-warn">
                                 <AlertCircle className="w-3.5 h-3.5 mt-px flex-shrink-0" />
                                 <span>
                                    {tn(addon.missing_dependencies.length, "Needs a pack that isn't installed.", "Needs {n} packs that aren't installed.")} {t("Upload the add-on's other .mcpack, or the whole .mcaddon.")}
                                 </span>
                              </div>
                           )}
                        </div>
                        <button
                           type="button"
                           onClick={() => remove(addon)}
                           disabled={!addon.uuid || busyId === addon.uuid}
                           className="p-1.5 rounded border border-danger/20 bg-danger/10 text-danger hover:bg-danger/20 transition-all disabled:opacity-50"
                           title={t("Remove {name}", { name: addon.name })}
                           aria-label={t("Remove {name}", { name: addon.name })}
                        >
                           <Trash2 className="w-3.5 h-3.5" />
                        </button>
                     </div>
                  ))}
               </div>
            )}
         </div>
      </div>
   );
}
