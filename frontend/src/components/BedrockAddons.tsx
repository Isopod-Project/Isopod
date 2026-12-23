import { useCallback, useEffect, useRef, useState, type ChangeEvent } from "react";
import { AlertCircle, Box, FlaskConical, Image as ImageIcon, Plus, RefreshCw, Trash2 } from "lucide-react";
import { BEDROCK_ADDON_EXTENSIONS, BEDROCK_ADDONS_NOTE, BEDROCK_RESOURCE_PACK_EXTENSIONS, BEDROCK_RESOURCE_PACKS_NOTE } from "../lib/bedrock";
import type { ShowAlert, ShowConfirm } from "../lib/dialogs";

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

const TYPE_LABELS = { behavior: "Behavior pack", resource: "Resource pack" };

const TAB_TEXT = {
   behavior: {
      title: "Add-ons",
      testId: "bedrock-addons",
      extensions: BEDROCK_ADDON_EXTENSIONS,
      note: BEDROCK_ADDONS_NOTE,
      empty: 'No add-ons installed. Click "Add File" to install a .mcpack or .mcaddon.',
      thing: "add-on",
   },
   resource: {
      title: "Resource Packs",
      testId: "bedrock-resource-packs",
      extensions: BEDROCK_RESOURCE_PACK_EXTENSIONS,
      note: BEDROCK_RESOURCE_PACKS_NOTE,
      empty: 'No resource packs installed. Click "Add File" to install a .mcpack.',
      thing: "resource pack",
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
         if (!res.ok) throw new Error(await errorDetail(res, "Failed to load add-ons"));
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
               await showAlert(await errorDetail(res, `${file.name} wasn't installed.`), kind === "resource" ? "Resource Pack Not Installed" : "Add-on Not Installed");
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
         if (!res.ok) throw new Error(await errorDetail(res, `Couldn't change the ${text.thing}`));
         setChanged(true);
         await fetchAddons();
      } catch (e) {
         await showAlert((e as Error).message, `${text.title} Error`);
      } finally {
         setBusyId(null);
      }
   };

   const remove = async (addon: Addon) => {
      if (!addon.uuid) return;
      const confirmed = await showConfirm(`Remove ${addon.name}? Its files are deleted and the world stops using it.`, kind === "resource" ? "Remove Resource Pack" : "Remove Add-on", { confirmLabel: "Remove", destructive: true });
      if (!confirmed) return;
      setBusyId(addon.uuid);
      try {
         const res = await fetch(`/api/instances/${instanceId}/addons/delete`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ uuid: addon.uuid }),
         });
         if (!res.ok) throw new Error(await errorDetail(res, `Couldn't remove the ${text.thing}`));
         setChanged(true);
         await fetchAddons();
      } catch (e) {
         await showAlert((e as Error).message, `${text.title} Error`);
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
               {text.title} ({addons.length} installed)
               {isLoading && <RefreshCw className="w-3.5 h-3.5 animate-spin text-accent-text" />}
               {world && <span className="text-[11px] font-normal text-faint">World: {world}</span>}
            </h3>
            <button
               type="button"
               onClick={() => fileInput.current?.click()}
               disabled={isUploading}
               className="flex items-center gap-2 px-3 py-1.5 rounded bg-accent hover:bg-accent-hover text-on-solid text-xs font-bold transition-all disabled:opacity-50"
            >
               {isUploading ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <Plus className="w-3.5 h-3.5" />}
               {isUploading ? "Installing..." : "Add File"}
            </button>
         </div>

         <div className="flex-1 overflow-auto scrollbar-custom p-4 space-y-3">
            <div role="note" className="bg-surface border border-line p-3 rounded flex items-start gap-2 text-[11px] text-muted">
               <AlertCircle className="w-3.5 h-3.5 mt-px flex-shrink-0 text-accent-text" />
               <span>{text.note}</span>
            </div>

            {kind === "resource" && onPackRequiredChange && (
               <div className="bg-surface border border-line p-3 rounded flex items-center justify-between gap-4">
                  <div>
                     <div className="text-xs font-bold text-body">Require pack</div>
                     <div className="text-[11px] text-faint">
                        Players must accept the server's resource packs to join. When it's off they're asked and can decline. Saved with Save Changes.
                     </div>
                  </div>
                  <button
                     type="button"
                     role="switch"
                     aria-checked={!!packRequired}
                     aria-label="Require pack"
                     onClick={() => onPackRequiredChange(!packRequired)}
                     className={`w-10 h-5 rounded-full transition-all relative flex-shrink-0 ${packRequired ? "bg-accent" : "bg-switch-off"}`}
                  >
                     <div className={`absolute top-0.5 w-4 h-4 bg-white rounded-full transition-all ${packRequired ? "left-5" : "left-0.5"}`} />
                  </button>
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
                  <span>Restart the server to apply your {text.thing} changes.</span>
               </div>
            )}

            {!isLoading && !loadError && addons.length === 0 ? (
               <div className="py-16 text-center text-faint italic text-xs">
                  {text.empty}
               </div>
            ) : (
               <div className="bg-panel border border-line-soft rounded divide-y divide-line-soft">
                  {addons.map((addon) => (
                     <div key={`${addon.type}/${addon.folder}`} className="px-4 py-3 flex items-center gap-4" data-testid="addon-row">
                        <button
                           type="button"
                           role="switch"
                           aria-checked={addon.enabled}
                           aria-label={`Enable ${addon.name}`}
                           disabled={!addon.uuid || busyId === addon.uuid}
                           onClick={() => toggle(addon)}
                           className={`w-10 h-5 rounded-full transition-all relative flex-shrink-0 disabled:opacity-40 ${addon.enabled ? "bg-accent" : "bg-switch-off"}`}
                        >
                           <div className={`absolute top-0.5 w-4 h-4 bg-white rounded-full transition-all ${addon.enabled ? "left-5" : "left-0.5"}`} />
                        </button>
                        {addon.type === "behavior"
                           ? <Box className="w-4 h-4 text-faint flex-shrink-0" />
                           : <ImageIcon className="w-4 h-4 text-faint flex-shrink-0" />}
                        <div className="flex-1 min-w-0">
                           <div className="flex items-baseline gap-2">
                              <span className="text-sm font-semibold text-body truncate">{addon.name}</span>
                              {addon.version && <span className="text-[11px] font-mono text-faint">{addon.version}</span>}
                           </div>
                           <div className="text-[11px] text-faint truncate">
                              {TYPE_LABELS[addon.type]}{addon.description ? ` · ${addon.description}` : ""}
                           </div>
                           {addon.error && <div className="text-[11px] text-danger">{addon.error}</div>}
                           {addon.beta_apis.length > 0 && (
                              <div className="mt-1 flex items-start gap-1.5 text-[11px] text-warn">
                                 <FlaskConical className="w-3.5 h-3.5 mt-px flex-shrink-0" />
                                 <span>
                                    Uses experimental Beta APIs. It only works if the world has the Beta APIs experiment on, which is set when the world is created in the game.
                                 </span>
                              </div>
                           )}
                           {addon.missing_dependencies.length > 0 && (
                              <div className="mt-1 flex items-start gap-1.5 text-[11px] text-warn">
                                 <AlertCircle className="w-3.5 h-3.5 mt-px flex-shrink-0" />
                                 <span>
                                    Needs {addon.missing_dependencies.length === 1 ? "a pack that isn't" : `${addon.missing_dependencies.length} packs that aren't`} installed. Upload the add-on's other .mcpack, or the whole .mcaddon.
                                 </span>
                              </div>
                           )}
                        </div>
                        <button
                           type="button"
                           onClick={() => remove(addon)}
                           disabled={!addon.uuid || busyId === addon.uuid}
                           className="p-1.5 rounded border border-danger/20 bg-danger/10 text-danger hover:bg-danger/20 transition-all disabled:opacity-50"
                           title={`Remove ${addon.name}`}
                           aria-label={`Remove ${addon.name}`}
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
