import React, { useEffect, useLayoutEffect, useState, useRef, useMemo } from "react";
import { createPortal } from "react-dom";
import { AlertTriangle, Folder, Play, Square, Settings, Plus, RefreshCw, Layers, Gamepad2, AlertCircle, Edit, Trash2, Database, Cpu, Box, Terminal, X, Search, Check, ExternalLink, Save, ChevronRight, FileText, ArrowLeft, Monitor, Shield, Sun, Moon, Languages, Users, Pencil, Tag, Copy, List, Share, HelpCircle, Globe, Image, ArrowDown, RotateCcw, Skull, Download, Upload, FolderPlus, FilePlus, Scissors, Clipboard, Archive, Cat, History, Flame, Loader, Package } from "lucide-react";
import { FileEditor } from "./components/FileEditor";
import { ServerPropertiesForm, ServerPropertyErrorSummary } from "./components/ServerPropertiesForm";
import { serverPropertyErrors, useServerPropertyFields, type ServerPropertyField } from "./lib/serverProperties";
import { HelpButton } from "./components/HelpButton";
import { SpotlightTour, TourOfferCard } from "./components/SpotlightTour";
import { useTours } from "./components/useTours";
import { WELCOME_TOUR, type TourActions } from "./lib/tours";
import { AccountSettings } from "./components/AuthGate";
import { CurseForgeSettings } from "./components/CurseForgeSettings";
import { DeleteServerDialog } from "./components/DeleteServerDialog";
import { DeletedServers } from "./components/DeletedServers";
import { isCurseForgeKeyError } from "./lib/curseforge";
import { BackupFailedBadge, BackupsPanel, type BackupFailure } from "./components/BackupsPanel";
import { ConsoleLogo, IsopodLogo } from "./components/IsopodLogo";
import { BedrockAddonsPanel } from "./components/BedrockAddons";
import { CrashBadge, CrashReportPanel } from "./components/CrashReport";
import { ModpackPanel, ModpackUpdateBadge, type ModpackUpdate, type ModpackUpdateResult } from "./components/ModpackPanel";
import { ServerProgressBar } from "./components/ServerProgressBar";
import MemoryPicker, { asAdvice, isValidMemory, type MemoryAdvice } from "./components/MemoryPicker";
import { crashLabel, crashSummary, type CrashInfo } from "./lib/crash";
import { ResourceTotals, InstanceDisk, InstanceResources, type DiskSpace, type ResourceUsage } from "./components/ResourceUsage";
import { BannedBadge, BannedPlayers, OnlineBadge, OnlinePlayers, PlayerCount, PlayerRowActions, type PlayerList } from "./components/OnlinePlayers";
import { useBans } from "./components/usePlayerActions";
import { BedrockVersionOptions, CrossplayCard } from "./components/Bedrock";
import { BEDROCK_GAMEMODES, BEDROCK_LEVEL_TYPES, BEDROCK_NO_BAN_NOTE, BEDROCK_OPS_NOTE, BEDROCK_SERVER_NOTE, BEDROCK_TEXTUREPACK_REQUIRED_ENV, CROSSPLAY_ENV, isBedrockType, supportsCrossplay } from "./lib/bedrock";
import { lookupMessage, lookupPlayer, type LookupProblem, type Player } from "./lib/playerLookup";
import { formatBytes, playerAvatarUrl, showFallbackAvatar } from "./lib/utils";
import { openModHomepage, resolveModHomepageUrl } from "./lib/modHomepage";
import { appendConsole, commandsReadyIn, isScrolledToBottom } from "./lib/console";

// Console view shows these editor tabs on the main page; the rest stay in the Edit window (#210)
function VersionsError({ message, retry }: { message: string; retry: () => void }) {
   return (
      <div className="h-full flex flex-col items-center justify-center gap-3 p-6 text-center text-sm text-neutral-400" role="alert">
         <p>{message}</p>
         <button type="button" onClick={retry} className="px-3 py-1.5 rounded bg-[#323232] hover:bg-[#3A3A3A] text-neutral-200 text-xs font-bold">Try again</button>
      </div>
   );
}

// A list of Modrinth projects with the IDs from an answer of /api/mods/metadata, which can be shorter names, once each
const withKnownIds = (env: Record<string, string>, key: string, found: any[]) => {
   const listed = (env[key] || "").split(",").map(s => s.trim()).filter(Boolean);
   const known = listed.map(id => {
      const match = found.find(m => m.provider === "modrinth" && (m.id === id || m.requested_id === id));
      return match && !match.unknown ? match.id : id;
   });
   const next = [...new Set(known)].join(",");
   return next === listed.join(",") ? env : { ...env, [key]: next };
};

const EMBEDDED_TABS = ["logs", "mods", "files", "properties", "backups"];

interface Instance {
   id: string;
   name: string;
   path: string;
   has_compose: boolean;
   status: string; // "Valid"
   group: string;
   icon_url?: string;
}

interface InstanceStatus {
   instance_id: string;
   is_running: boolean;
   is_ready: boolean;
   // Paused by auto-pause after sitting empty; the first player to connect wakes it
   is_paused?: boolean;
   version?: string;
   type?: string;
   port?: number;
   // Port (TCP and UDP) Bedrock players join on; set for Bedrock servers and Java servers with cross-play
   bedrock_port?: number | null;
   bedrock_address?: string | null;
   public_ip?: string;
   last_online?: number;
   containers: unknown[];
   startup_status?: string;
   startup_percent?: number;
   // Snapshot taken before the last update, offered for rollback until the server starts fine
   pending_snapshot?: PendingSnapshot | null;
   crash?: CrashInfo | null;
   // Set while the last scheduled backup failed and none has worked since
   backup_failure?: BackupFailure | null;
   // A newer version of the Modrinth modpack this server runs
   modpack_update?: ModpackUpdate | null;
}

// Server TYPE -> the variable that pins its loader version or build (matches LOADER_VERSION_ENV in the backend)
const LOADER_VERSION_ENV: Record<string, string> = {
   FABRIC: "FABRIC_LOADER_VERSION",
   FORGE: "FORGE_VERSION",
   NEOFORGE: "NEOFORGE_VERSION",
   QUILT: "QUILT_LOADER_VERSION",
   PAPER: "PAPER_BUILD",
   PURPUR: "PURPUR_BUILD",
   FOLIA: "FOLIABUILD",
};

// Server types that run plugins (in plugins/) instead of mods
const PLUGIN_SERVER_TYPES = ["PAPER", "PURPUR", "FOLIA"];

// Edit window tabs that only apply to Java servers. Bedrock servers show the "mods" tab as Add-ons,
// and their "resource-pack" tab installs .mcpack files instead of bundling Modrinth packs.
const BEDROCK_HIDDEN_TABS = ["loader"];
// Matches DEFAULT_TIMEOUT_SECONDS in backend/autopause.py
const AUTO_PAUSE_DEFAULT_MINUTES = 10;

const FOLIA_WARNING = "Folia runs each region of the world on its own thread and is meant for large servers on machines with many CPU cores. Most Paper plugins don't work on it: only install plugins marked as Folia-compatible. All Folia builds are experimental.";

// The fields of a mod search result that adding a mod uses
interface ModSearchHit {
   id: string;
   name?: string;
   icon_url?: string | null;
   latest_version?: string;
   summary?: string | null;
   url?: string | null;
   // False for CurseForge mods whose author only allows downloads through the CurseForge app
   downloadable?: boolean;
}

type ModProvider = "modrinth" | "curseforge";

// The compose variables that list each provider's enabled mods and the ones Isopod keeps disabled
const MOD_ENV_KEYS: Record<ModProvider, { enabled: string; disabled: string }> = {
   modrinth: { enabled: "MODRINTH_PROJECTS", disabled: "MODRINTH_DISABLED" },
   curseforge: { enabled: "CURSEFORGE_FILES", disabled: "CURSEFORGE_DISABLED" },
};
// A crash rollback pins a Modrinth mod as "slug:versionId"; the mod still goes by its slug.
const envModId = (entry: string) => entry.match(/^([^:/\s]+):[A-Za-z0-9]{8}$/)?.[1] ?? entry;
const MOD_LOADER_FILTERS = ["VANILLA", "FABRIC", "FORGE", "QUILT", "NEOFORGE"];
const MOD_PROVIDERS: { id: ModProvider; name: string }[] = [
   { id: "modrinth", name: "Modrinth" },
   { id: "curseforge", name: "CurseForge" },
];

interface PendingSnapshot {
   name: string;
   reason: string;
}


const MEOW_BACKGROUND = `url("data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' width='260' height='130'><text x='10' y='90' font-family='sans-serif' font-size='44' font-weight='bold' fill='rgba(255,255,255,0.06)' transform='rotate(-20 130 65)'>MEOW</text></svg>")`;

const isNamed = (player: Player | null, name: string) => player?.name.toLowerCase() === name.trim().toLowerCase();
/** The mods a sync couldn't download and why, one per line. Empty if there were none. */
const failedDownloads = (sync: { failed?: string[]; reasons?: Record<string, string> }) => sync.failed?.length
   ? ["Couldn't download:", ...sync.failed.map(name => `${name}: ${sync.reasons?.[name] || "no reason given"}`),
      "The server tries to download missing mods that are enabled itself when it starts."].join("\n")
   : "";
const NOTHING_CHECKED = { compatible: [], incompatible: [], unchecked: [] };
const NEW_GROUP_OPTION = "+ New Group...";

function PortRangeWarning({ port, bedrock }: { port: number, bedrock: boolean }) {
   const first = bedrock ? 19132 : 25565;
   const last = first + 20;
   if (!port || (port >= first && port <= last)) return null;
   return <p role="status" className="text-xs text-amber-400 mt-1">
      Port {port} is outside {first}–{last}, the {bedrock ? "Bedrock" : "TCP"} range published by the standard Docker-in-Docker install.
      Host Docker can publish this port directly.
   </p>;
}

export default function App() {
   const [instances, setInstances] = useState<Instance[]>([]);
   const [statuses, setStatuses] = useState<Record<string, InstanceStatus>>({});
   const [resourceUsage, setResourceUsage] = useState<ResourceUsage | null>(null);
   const [diskSpace, setDiskSpace] = useState<DiskSpace | null>(null);
   // Online players per instance, only kept while that server is Online
   const [playerLists, setPlayerLists] = useState<Record<string, PlayerList>>({});
   const [loading, setLoading] = useState(true);
   // States from branch 3
   const [savedGroups, setGroups] = useState<string[]>(["No group"]);
   // A server can be in a group that wasn't there when the groups were loaded (#344)
   const groups = useMemo(() => {
      const names = new Set([...savedGroups, ...instances.map(i => i.group || "No group")]);
      names.delete("No group");
      return ["No group", ...[...names].sort()];
   }, [savedGroups, instances]);
   const [simplifiedConsole, setSimplifiedConsole] = useState(true);
   const [catMode, setCatMode] = useState(false);
   const [pendingIconId, setPendingIconId] = useState<string | null>(null);
   const iconInputRef = useRef<HTMLInputElement>(null);
   const [iconCacheBuster, setIconCacheBuster] = useState(Date.now());
   // Icon chosen in the New Instance modal; uploaded once the instance exists
   const [newIconFile, setNewIconFile] = useState<File | null>(null);
   const [newIconPreview, setNewIconPreview] = useState<string | null>(null);
   const newIconInputRef = useRef<HTMLInputElement>(null);
   useEffect(() => {
      if (!newIconFile) {
         setNewIconPreview(null);
         return;
      }
      const url = URL.createObjectURL(newIconFile);
      setNewIconPreview(url);
      return () => URL.revokeObjectURL(url);
   }, [newIconFile]);


   // Selected Instance for the right sidebar
   const [selectedId, setSelectedId] = useState<string | null>(null);

   // Context Menu state
   const [contextMenu, setContextMenu] = useState<{ x: number; y: number; instanceId: string } | null>(null);

   // Dialog state
   const [dialog, setDialog] = useState<{
      title: string;
      message: string;
      type: "alert" | "confirm" | "prompt" | "select";
      options?: string[];
      defaultValue?: string;
      confirmLabel?: string;
      cancelLabel?: string;
      onResult: (result: any) => void;
   } | null>(null);

   const showAlert = (message: string, title = "Alert") => {
      return new Promise<void>((resolve) => {
         setDialog({ title, message, type: "alert", onResult: () => { setDialog(null); setTimeout(resolve, 50); } });
      });
   };

   // Error for a failed response, carrying the backend's `detail` when it sent one
   // A newer request called this one off, like Stop during a long start. The newer one reports what happened.
   const wasInterrupted = (res: Response) => res.headers.has("X-Isopod-Interrupted");

   const responseError = async (res: Response, fallback: string) => {
      const data = await res.json().catch(() => null);
      return new Error(typeof data?.detail === "string" && data.detail ? data.detail : fallback);
   };

   const errorMessage = (e: unknown) => e instanceof Error ? e.message : String(e);

   const [deleteTarget, setDeleteTarget] = useState<string | null>(null);
   const deletingServer = useRef(false);

   const showConfirm = (message: string, title = "Confirm", labels: { confirmLabel?: string; cancelLabel?: string } = {}) => {
      return new Promise<boolean>((resolve) => {
         setDialog({ title, message, type: "confirm", ...labels, onResult: (res) => { setDialog(null); setTimeout(() => resolve(!!res), 50); } });
      });
   };

   const showPrompt = (message: string, defaultValue = "", title = "Prompt") => {
      return new Promise<string | null>((resolve) => {
         setDialog({ title, message, type: "prompt", defaultValue, onResult: (res) => { setDialog(null); setTimeout(() => resolve(res), 50); } });
      });
   };

   const showSelect = (message: string, options: string[], title = "Select Option", defaultValue = "") => {
      return new Promise<string | null>((resolve) => {
         setDialog({ title, message, type: "select", options, defaultValue, onResult: (res) => { setDialog(null); setTimeout(() => resolve(res), 50); } });
      });
   };

   // System Update States
   const [updateInfo, setUpdateInfo] = useState<any>(null);
   const [isCheckingUpdates, setIsCheckingUpdates] = useState(false);
   const [isUpdatingSystem, setIsUpdatingSystem] = useState(false);
   const [updateProgressState, setUpdateProgressState] = useState<{
      stage: "initiating" | "rebuilding" | "waiting_reconnect" | "success" | "error";
      progress: number;
      message: string;
      errorDetails?: string;
   } | null>(null);
   const [updateSuccessToast, setUpdateSuccessToast] = useState<string | null>(null);
   const [isVerbose, setIsVerbose] = useState(false);

   // Modal states
   const [isAddModalOpen, setIsAddModalOpen] = useState(false);
   const [newName, setNewName] = useState("");
   const [newGroup, setNewGroup] = useState("No group");
   const [connectionLost, setConnectionLost] = useState(false);
   const [newPort, setNewPort] = useState("25565");
   const [isCreating, setIsCreating] = useState(false);
   // "I accept the Minecraft EULA" in the add-instance modal; creating is blocked until it's ticked
   const [eulaAccepted, setEulaAccepted] = useState(false);
   const [importProgress, setImportProgress] = useState<number | null>(null);
   const [importStatus, setImportStatus] = useState<string>("");

   // Prism-like Add Modal States
   const [addStep, setAddStep] = useState<number>(1);
   const [addTab, setAddTab] = useState<"custom" | "import" | "modrinth" | "curseforge" | "world">("custom");
   const [selectedAddVersion, setSelectedAddVersion] = useState("latest");
   const [selectedAddLoader, setSelectedAddLoader] = useState("VANILLA");
   const [searchModpacks, setSearchModpacks] = useState("");
   const [onlyServerSideModpacks, setOnlyServerSideModpacks] = useState(true);
   const [modpackResults, setModpackResults] = useState<any[]>([]);
   const [isModpackLoading, setIsModpackLoading] = useState(false);
   const [modpackSearchError, setModpackSearchError] = useState("");
   const [selectedModpack, setSelectedModpack] = useState<any>(null);
   const [modpackVersions, setModpackVersions] = useState<any[]>([]);
   const [selectedModpackVersion, setSelectedModpackVersion] = useState<string>("");
   const [isModpackVersionsLoading, setIsModpackVersionsLoading] = useState(false);
   const [importFile, setImportFile] = useState<File | null>(null);
   const [versionSearch, setVersionSearch] = useState("");
   const [versionFilters, setVersionFilters] = useState({
      Releases: true,
      Snapshots: false,
      Betas: false,
      Alphas: false
   });
   const [loaderVersions, setLoaderVersions] = useState<any[]>([]);
   const [isLoaderLoading, setIsLoaderLoading] = useState(false);
   const [selectedAddLoaderVersion, setSelectedAddLoaderVersion] = useState("latest");
   // World Settings
   const [newSeed, setNewSeed] = useState("");
   const [newLevelType, setNewLevelType] = useState("DEFAULT");
   const [newDifficulty, setNewDifficulty] = useState("easy");
   const [newGamemode, setNewGamemode] = useState("survival");
   const [newGenerateStructures, setNewGenerateStructures] = useState(true);
   const [newMemory, setNewMemory] = useState("1G");
   // RAM suggested for the selected modpack; it fills newMemory until the user picks their own (#284)
   const [memoryAdvice, setMemoryAdvice] = useState<MemoryAdvice | null>(null);
   const [memoryAdviceLoading, setMemoryAdviceLoading] = useState(false);
   const memoryTouched = useRef(false);
   // RAM suggested from the installed mods, for the Configuration tab
   const [instanceMemoryAdvice, setInstanceMemoryAdvice] = useState<MemoryAdvice | null>(null);
   // server.properties settings from the Advanced section, as itzg env vars (#89)
   const [newProperties, setNewProperties] = useState<Record<string, string>>({});
   const [showNewProperties, setShowNewProperties] = useState(false);
   // The Server Settings tab's fields and the values server.properties has now
   const [instanceProperties, setInstanceProperties] = useState<{ id: string, fields: ServerPropertyField[], current: Record<string, string> } | null>(null);
   // Whitelist states for Add Modal
   const [modalWhitelistEnabled, setModalWhitelistEnabled] = useState(false);
   const [modalWhitelistUsers, setModalWhitelistUsers] = useState<string[]>([]);
   const [modalWhitelistUserDraft, setModalWhitelistUserDraft] = useState("");

   // Edit Modal states
   const [isEditModalOpen, setIsEditModalOpen] = useState(false);
   const [editTab, setEditTab] = useState("logs");
   const [serverLogs, setServerLogs] = useState<Record<string, string>>({});
   const [manualLogs, setManualLogs] = useState<Record<string, { anchor: string, content: string }[]>>({});
   const [isLogsLoading, setIsLogsLoading] = useState(false);
   // Instance Config States
   const [config, setConfig] = useState<{ image: string, environment: Record<string, string>, port?: number, restart_policy?: string }>({ image: "", environment: {} });
   const [originalConfig, setOriginalConfig] = useState<any>(null);
   // The server that config and originalConfig belong to (#361). Nothing may show or save them for another one.
   const [configFor, setConfigFor] = useState<string | null>(null);
   const configForRef = useRef<string | null>(null);
   const [configError, setConfigError] = useState("");
   const latestConfigRequest = useRef(0);
   // For answers that arrive after another server was selected
   const selectedIdRef = useRef(selectedId);
   selectedIdRef.current = selectedId;
   const originalConfigRef = useRef<any>(null);
   originalConfigRef.current = originalConfig;
   const changesAfterRename = useRef<{ id: string; apply: (loaded: any) => any } | null>(null);
   // Goes up when a server is deleted. A new one can get the same id, and must not get what was meant for the old one.
   const deletions = useRef<Record<string, number>>({});
   const deletionsOf = (id: string | null) => deletions.current[id || ""] || 0;
   const configRef = useRef(config);
   configRef.current = config;
   // selectServer as it is now, for what took a while, such as an import
   const selectServerRef = useRef<(id: string | null) => Promise<boolean>>(async () => false);
   // The server whose Update button opened Edit
   const versionUpdateFor = useRef<string | null>(null);
   const configLoaded = !!selectedId && configFor === selectedId;
   const configChanged = configLoaded && JSON.stringify(config) !== originalConfig;
   // Applies an environment change the backend already saved for this server, to both the live and the saved
   // config, so it doesn't show up as an unsaved change
   const applySavedEnv = (id: string, transform: (env: Record<string, string>) => Record<string, string>, image?: string) => {
      if (configForRef.current !== id) return;
      const withImage = image ? { image } : {};
      setConfig(prev => prev.environment ? { ...prev, ...withImage, environment: transform(prev.environment) } : prev);
      setOriginalConfig((prev: string | null) => {
         if (!prev) return prev;
         const saved = JSON.parse(prev);
         return saved.environment ? JSON.stringify({ ...saved, ...withImage, environment: transform(saved.environment) }) : prev;
      });
   };
   const [isSaving, setIsSaving] = useState(false);

   // Export Modal states
   const [isExportModalOpen, setIsExportModalOpen] = useState(false);
   // Set while the server prepares the export
   const exportRequest = useRef<AbortController | null>(null);
   const [isExporting, setIsExporting] = useState(false);
   const [exportInstanceId, setExportInstanceId] = useState<string | null>(null);
   const [exportWorld, setExportWorld] = useState(true);
   const [exportConfigs, setExportConfigs] = useState(true);
   const [exportMods, setExportMods] = useState(true);
   const [exportPlugins, setExportPlugins] = useState(true);
   const [exportLogs, setExportLogs] = useState(false);

   // Versions
   const [mcVersions, setMcVersions] = useState<any[]>([]);
   const [isVersionsLoading, setIsVersionsLoading] = useState(false);
   const [versionsError, setVersionsError] = useState("");

   // Mod Search States
   const [modSearchQuery, setModSearchQuery] = useState("");
   const [modSearchProvider, setModSearchProvider] = useState<ModProvider>("modrinth");
   const [modSearchResults, setModSearchResults] = useState<any[]>([]);
   const [isModSearching, setIsModSearching] = useState(false);
   const [modSearchVersion, setModSearchVersion] = useState("");
   const [modSearchLoader, setModSearchLoader] = useState("");
   interface InstanceModItem {
      filename: string;
      id: string;
      name: string;
      version: string;
      enabled: boolean;
      size: number;
      modified: number;
      modified_str: string;
      icon_url?: string | null;
      summary?: string | null;
      url?: string | null;
      provider?: string;
      source?: string;
   }
   const [modListView, setModListView] = useState<"list" | "search">("list");
   const [installedModsMeta, setInstalledModsMeta] = useState<any[]>([]);
   const latestModsMetaRef = useRef(0);
   const [modMetaCache, setModMetaCache] = useState<Record<string, { name?: string; icon_url?: string; latest_version?: string }>>({});
   const [isMetaLoading, setIsMetaLoading] = useState(false);
   const [instanceMods, setInstanceMods] = useState<InstanceModItem[]>([]);
   const [isInstanceModsLoading, setIsInstanceModsLoading] = useState(false);
   // Selection is keyed by filename without ".disabled" so it survives enabling/disabling a mod
   const modKey = (m: InstanceModItem) => (m.filename || m.id).replace(/\.disabled$/, '');
   const [selectedModKeys, setSelectedModKeys] = useState<string[]>([]);
   const [modSelectionAnchor, setModSelectionAnchor] = useState<string | null>(null);
   const [modFilterQuery, setModFilterQuery] = useState("");
   const modFileInputRef = useRef<HTMLInputElement>(null);
   // The newest mod search, so a slower older one can't replace its results
   const latestModSearchRef = useRef(0);
   const modSearchTimerRef = useRef(0);
   // What the mod results on screen are for, so opening the search again doesn't repeat it
   const modResultsForRef = useRef("");
   const [modSearchFailed, setModSearchFailed] = useState(false);
   const [consoleCommand, setConsoleCommand] = useState("");
   const [commandHistory, setCommandHistory] = useState<string[]>([]);
   const [historyIndex, setHistoryIndex] = useState<number>(-1);
   const [commandDraft, setCommandDraft] = useState("");
   const [isExecuting, setIsExecuting] = useState(false);
   // The console follows new output until the user scrolls up to read (#210)
   const [followLatest, setFollowLatest] = useState(true);
   const scrollRef = useRef<HTMLPreElement>(null);
   // Per server: whether it takes commands yet (RCON up), from the live console
   const [commandsReady, setCommandsReady] = useState<Record<string, boolean>>({});
   // Per server: the run the console last showed, so a reconnect to the same run keeps command output
   const consoleRunRef = useRef<Record<string, string>>({});
   // Per server: the console text as the stream last left it, so appends don't wait on a render
   const consoleTextRef = useRef<Record<string, string>>({});
   // Bumping it reconnects the console stream (the Refresh button)
   const [consoleStreamKey, setConsoleStreamKey] = useState(0);

   // Prism Launcher Console Controls
   const [logWrapLines, setLogWrapLines] = useState(true);
   const [logColorLines, setLogColorLines] = useState(true);
   const [logSearchQuery, setLogSearchQuery] = useState("");
   const [currentMatchIndex, setCurrentMatchIndex] = useState(0);
   const [logCopied, setLogCopied] = useState(false);
   const [clearedLogsOffset, setClearedLogsOffset] = useState<Record<string, number>>({});
   const lastSearchedQueryRef = useRef("");

   // Version Change Handling
   const [isVersionModalOpen, setIsVersionModalOpen] = useState(false);
   const [pendingVersion, setPendingVersion] = useState("");
   const [updateLoader, setUpdateLoader] = useState(true);
   const [updateMods, setUpdateMods] = useState(true);
   const [isCheckingCompatibility, setIsCheckingCompatibility] = useState(false);
   const [compatibility, setCompatibility] = useState<{ compatible: any[], incompatible: any[], unchecked: any[] }>(NOTHING_CHECKED);
   const [compatibilityError, setCompatibilityError] = useState("");
   const latestCompatibilityRef = useRef(0);

   // File Browser States
   const [fileList, setFileList] = useState<any[]>([]);
   const [filesError, setFilesError] = useState("");
   const latestFileListRef = useRef(0);
   const openFolderRef = useRef<{ id: string | null; path: string } | null>(null);
   const [currentFilePath, setCurrentFilePath] = useState(".");
   const [isFilesLoading, setIsFilesLoading] = useState(false);
   const [viewingFile, setViewingFile] = useState<{ name: string, instanceId: string | null, path: string, content: string, original: string, saving: boolean, notice: string } | null>(null);
   const [isGlobalBrowser, setIsGlobalBrowser] = useState(false);

   // Enhanced File Explorer State (#59)
   const [selectedFileNames, setSelectedFileNames] = useState<string[]>([]);
   const [fileClipboard, setFileClipboard] = useState<{ action: "cut" | "copy", files: string[], sourceDir: string, instanceId: string | null } | null>(null);
   const [fileContextMenu, setFileContextMenu] = useState<{ x: number, y: number, target: any | null } | null>(null);
   const [modContextMenu, setModContextMenu] = useState<{ x: number, y: number } | null>(null);
   const [inlineEditing, setInlineEditing] = useState<{ type: "rename" | "new_file" | "new_folder", targetName?: string, value: string } | null>(null);
   const [draggedFileNames, setDraggedFileNames] = useState<string[] | null>(null);
   const [dragTargetFolder, setDragTargetFolder] = useState<string | null>(null);
   const [isExternalDragOver, setIsExternalDragOver] = useState(false);
   const [fileConflictModal, setFileConflictModal] = useState<{
      title: string;
      message: string;
      conflicts: string[];
      onResolve: (strategy: "overwrite" | "rename_new" | "cancel") => void;
   } | null>(null);
   const fileUploadInputRef = useRef<HTMLInputElement>(null);

   // Global App Settings
   const [isSettingsModalOpen, setIsSettingsModalOpen] = useState(false);
   // First-time walkthrough and "What's New" tours (#302), offered once instances have loaded
   const tours = useTours(!loading);
   const [settingsTab, setSettingsTab] = useState("general");
   const [globalSettings, setGlobalSettings] = useState({
      language: 'English',
      theme: 'Dark',
      defaultPort: '25565',
      defaultLoader: 'VANILLA',
      defaultMemory: '1G',
      autoRefresh: true,
      showSnapshots: false,
      autoCheckUpdates: true,
      defaultWhitelistEnabled: false,
      defaultWhitelistUsers: [] as string[],
      dockerSocket: '/var/run/docker.sock',
      backupsPath: '',
      bedrockAddress: '',
      layout: 'instance' as 'instance' | 'console'
   });
   const [originalGlobalSettings, setOriginalGlobalSettings] = useState("");
   const closedWhileSaving = useRef(false);
   const [isSavingGlobal, setIsSavingGlobal] = useState(false);
   const [seenPlayers, setSeenPlayers] = useState<{ name: string, uuid: string }[]>([]);
   const [newWhitelistUser, setNewWhitelistUser] = useState("");
   const [whitelistProblem, setWhitelistProblem] = useState<LookupProblem>("");
   const hasPendingWhitelistUser = Boolean(newWhitelistUser.trim() && !globalSettings.defaultWhitelistUsers.includes(newWhitelistUser.trim()));
   const globalSettingsDirty = JSON.stringify(globalSettings) !== originalGlobalSettings || hasPendingWhitelistUser;
   const [whitelistPreview, setWhitelistPreview] = useState<{ name: string, uuid: string } | null>(null);
   const [isVerifyingUser, setIsVerifyingUser] = useState(false);

   const [copiedId, setCopiedId] = useState<string | null>(null);

   // User Management Tab States
   interface InstanceUser {
      name: string;
      uuid?: string;
      level: number;
      is_op: boolean;
      whitelisted: boolean;
      active?: boolean;
      // Bedrock only: the Xbox user ID operators are stored by
      xuid?: string | null;
   }
   interface UserSyncFailure {
      command: string;
      error: string;
   }
   interface UserPermissionSync {
      status: "applied" | "saved_stopped" | "restart_required" | "pending_retry";
      saved: boolean;
      applied_live: boolean;
      retry_recommended: boolean;
      restart_required: boolean;
      summary: string;
      failed_commands?: UserSyncFailure[];
      pending_commands?: string[];
   }
   const [instanceUsers, setInstanceUsers] = useState<InstanceUser[]>([]);
   const [isUsersLoading, setIsUsersLoading] = useState(false);
   const [isUsersSaving, setIsUsersSaving] = useState(false);
   const [isUsersSyncRetrying, setIsUsersSyncRetrying] = useState(false);
   const [userPermissionSync, setUserPermissionSync] = useState<UserPermissionSync | null>(null);
   const [userSearchText, setUserSearchText] = useState("");
   const [userSearchProblem, setUserSearchProblem] = useState<LookupProblem>("");
   const [userSearchPreview, setUserSearchPreview] = useState<{ name: string, uuid: string } | null>(null);
   const [isUserSearchVerifying, setIsUserSearchVerifying] = useState(false);
   const [isUserSearchFocused, setIsUserSearchFocused] = useState(false);


   // Autocomplete suggestions for User Management (2-3 gamertags)
   const userSearchSuggestions = useMemo<{ name: string; uuid?: string }[]>(() => {
      const q = userSearchText.trim().toLowerCase();
      if (!q) return [];
      const map = new Map<string, { name: string; uuid?: string }>();
      if (userSearchPreview && userSearchPreview.name.toLowerCase().includes(q)) {
         map.set(userSearchPreview.name.toLowerCase(), userSearchPreview);
      }
      for (const p of seenPlayers) {
         if (p.name.toLowerCase().includes(q) && !map.has(p.name.toLowerCase())) {
            map.set(p.name.toLowerCase(), p);
         }
         if (map.size >= 3) break;
      }
      if (map.size < 3) {
         for (const u of instanceUsers) {
            if (u.name.toLowerCase().includes(q) && !map.has(u.name.toLowerCase())) {
               map.set(u.name.toLowerCase(), { name: u.name, uuid: u.uuid });
            }
            if (map.size >= 3) break;
         }
      }
      return Array.from(map.values()).slice(0, 3);
   }, [userSearchText, userSearchPreview, seenPlayers, instanceUsers]);

   // Resource Pack States
   const [resourcePackQuery, setResourcePackQuery] = useState("");
   const [resourcePackProvider, setResourcePackProvider] = useState<"modrinth">("modrinth");
   const [resourcePackResults, setResourcePackResults] = useState<any[]>([]);
   const [isResourcePackSearching, setIsResourcePackSearching] = useState(false);
   const [resourcePackSearchError, setResourcePackSearchError] = useState("");
   const latestResourcePackSearchRef = useRef(0);
   const [resourcePackListView, setResourcePackListView] = useState<"list" | "search">("list");
   const [installedResourcePacksMeta, setInstalledResourcePacksMeta] = useState<any[]>([]);
   const latestResourcePacksMetaRef = useRef(0);
   const [isResourcePackMetaLoading, setIsResourcePackMetaLoading] = useState(false);

   // Bootstrap seenPlayers with the default whitelist
   useEffect(() => {
      const defaults = globalSettings.defaultWhitelistUsers.map(u => ({ name: u, uuid: u }));
      setSeenPlayers(prev => {
         const existing = new Set(prev.map(p => p.name.toLowerCase()));
         const toAdd = defaults.filter(p => !existing.has(p.name.toLowerCase()));
         return [...prev, ...toAdd];
      });
   }, [globalSettings.defaultWhitelistUsers]);

   useEffect(() => {
      const handleClick = () => setContextMenu(null);
      window.addEventListener('click', handleClick);
      return () => window.removeEventListener('click', handleClick);
   }, []);

   const handleContextMenu = async (e: React.MouseEvent, id: string) => {
      e.preventDefault();
      const { clientX: x, clientY: y } = e;
      if (await selectServerRef.current(id)) setContextMenu({ x, y, instanceId: id });
   };

   const handleRename = async (id: string) => {
      const inst = instances.find(i => i.id === id);
      if (statuses[id]?.is_running) {
         await showAlert("Stop the server before renaming it.", "Rename Instance");
         return;
      }
      const newName = await showPrompt("Enter new name for instance:", inst?.name, "Rename Instance");
      if (newName && newName !== inst?.name) {
         try {
            const res = await fetch(`/api/instances/${id}/rename`, {
               method: "POST",
               headers: { "Content-Type": "application/json" },
               body: JSON.stringify({ name: newName })
            });
            if (res.ok) {
               await fetchInstances();
               fetchGroups();
               const data = await res.json();
               // Not if another server was selected in the meantime
               if (selectedIdRef.current === id) {
                  reloadAfterRename(id, data.id);
                  setSelectedId(data.id);
               }
            } else {
               throw await responseError(res, "Failed to rename instance");
            }
         } catch (e) {
            await showAlert(errorMessage(e), "Rename Failed");
         }
      }
   };

   const fetchInstances = async () => {
      try {
         const res = await fetch("/api/instances");
         if (!res.ok) throw new Error("Backend error");
         const data = await res.json();
         setInstances(data as Instance[]);

         // Auto select the first instance if none is selected
         if (data.length > 0 && !selectedId) setSelectedId(prev => prev ?? data[0].id);

         for (const inst of data) {
            if (inst.has_compose) {
               fetchStatus(inst.id);
            }
         }
         fetchResourceUsage();
         void fetchDiskSpace();
         setConnectionLost(false);
      } catch (e) {
         console.error(e);
         markConnectionLost();
      } finally {
         setLoading(false);
      }
   };

   // Last known statuses can't be trusted while the backend is unreachable
   const markConnectionLost = () => {
      setConnectionLost(true);
      setStatuses(prev => Object.fromEntries(Object.entries(prev).map(([id, s]) => (
         [id, { ...s, is_running: false, is_ready: false, startup_status: "Unknown", startup_percent: 0 }]
      ))));
   };

   const fetchStatus = async (id: string) => {
      try {
         const res = await fetch(`/api/instances/${id}/status`);
         // Keep the last known status when Docker is too busy to answer
         if (!res.ok) return;
         const data = await res.json();
         setStatuses((prev: Record<string, InstanceStatus>) => ({ ...prev, [id]: data }));
         // Piggyback on status polling so players are only asked for while the server is Online.
         // Not while it sleeps: the RCON query would wake it.
         if (data.is_ready && !data.is_paused) {
            fetchPlayers(id);
         } else {
            setPlayerLists((prev) => {
               if (!(id in prev)) return prev;
               const { [id]: _, ...rest } = prev;
               return rest;
            });
         }
      } catch (e) {
         console.error(e);
      }
   };

   const fetchPlayers = async (id: string) => {
      try {
         const res = await fetch(`/api/instances/${id}/players`);
         if (!res.ok) return;
         const data = await res.json();
         if (!Array.isArray(data?.players)) return;
         setPlayerLists((prev) => ({ ...prev, [id]: data }));
      } catch (e) {
         console.error(e);
      }
   };

   const fetchResourceUsage = async () => {
      try {
         const res = await fetch("/api/resources");
         if (!res.ok) return;
         setResourceUsage(await res.json());
      } catch (e) {
         console.error(e);
      }
   };

   const fetchDiskSpace = async (): Promise<DiskSpace | null> => {
      try {
         const res = await fetch("/api/system/disk");
         const data = res.ok ? await res.json() : null;
         // Old numbers would be misleading, so they go when new ones can't be read
         const space = Array.isArray(data?.disks) ? data as DiskSpace : null;
         setDiskSpace(space);
         return space;
      } catch (e) {
         console.error(e);
         setDiskSpace(null);
         return null;
      }
   };

   const handleImport = (e: React.ChangeEvent<HTMLInputElement>) => {
      const file = e.target.files?.[0];
      if (!file) return;
      setImportFile(file);
      const baseName = file.name.replace(/\.[^/.]+$/, "").replace(/[_-]/g, " ");
      setNewName(baseName);
      e.target.value = '';
   };

   const handleStart = async (id: string, e: React.MouseEvent) => {
      e.stopPropagation();
      try {
         setStatuses((prev: Record<string, InstanceStatus>) => ({
            ...prev,
            [id]: { ...prev[id], is_running: true, is_ready: false, startup_status: "Starting...", startup_percent: 0 } // Optimistic update
         }));
         const res = await fetch(`/api/instances/${id}/start`, { method: "POST" });
         if (wasInterrupted(res)) return;
         if (!res.ok) {
            const data = await res.json();
            throw new Error(data.detail || "Failed to start container");
         }
         setTimeout(() => fetchStatus(id), 2000);
         const { warning } = await res.json().catch(() => ({}));
         if (warning) await showAlert(warning, "Resource Packs Not Updated");
      } catch (e) {
         console.error(e);
         await showAlert(`Start Error: ${e instanceof Error ? e.message : String(e)}`, "Start Failed");
         fetchStatus(id);
      }
   };

   const handleStop = async (id: string, e: React.MouseEvent) => {
      e.stopPropagation();
      try {
         setStatuses((prev: Record<string, InstanceStatus>) => ({
            ...prev,
            [id]: { ...prev[id], is_running: false, is_ready: false, startup_status: "Stopping...", startup_percent: 0 } // Optimistic update
         }));
         const res = await fetch(`/api/instances/${id}/stop`, { method: "POST" });
         if (wasInterrupted(res)) return;
         if (!res.ok) {
            const data = await res.json();
            throw new Error(data.detail || "Failed to stop container");
         }
         setTimeout(() => fetchStatus(id), 2000);
      } catch (e) {
         console.error(e);
         await showAlert(`Stop Error: ${e instanceof Error ? e.message : String(e)}`, "Stop Failed");
         fetchStatus(id);
      }
   };

   const handleKill = async (id: string, e: React.MouseEvent) => {
      e.stopPropagation();
      const confirmed = await showConfirm("Stopping the server is better, only use if it's hung. Are you sure you want to forcefully kill this server?", "Force Kill Server");
      if (!confirmed) return;
      try {
         setStatuses((prev: Record<string, InstanceStatus>) => ({
            ...prev,
            [id]: { ...prev[id], is_running: false, is_ready: false, startup_status: "Stopping...", startup_percent: 0 } // Optimistic update
         }));
         const res = await fetch(`/api/instances/${id}/kill`, { method: "POST" });
         if (wasInterrupted(res)) return;
         if (!res.ok) {
            const data = await res.json();
            throw new Error(data.detail || "Failed to kill container");
         }
         setTimeout(() => fetchStatus(id), 1000);
      } catch (e) {
         console.error(e);
         await showAlert(`Force Kill Error: ${e instanceof Error ? e.message : String(e)}`, "Force Kill Failed");
         fetchStatus(id);
      }
   };

   const fetchLoaderVersions = async (loader: string, mcVersion: string) => {
      if (!loader || loader === "VANILLA" || isBedrockType(loader)) {
         setLoaderVersions([]);
         return;
      }
      setIsLoaderLoading(true);
      console.log(`DEBUG: Fetching loader versions for ${loader} ${mcVersion}`);
      try {
         // Use a stable latest version if mcVersion is still "latest"
         const finalMcVersion = mcVersion === "latest" ? "" : mcVersion;
         const res = await fetch(`/api/meta/loaders/${loader}?mc_version=${finalMcVersion}`);
         if (!res.ok) throw new Error("Loader fetch failed");
         const data = await res.json();
         console.log(`DEBUG: Loader versions data:`, data);
         setLoaderVersions(Array.isArray(data) ? data : []);
         setSelectedAddLoaderVersion("latest");
      } catch (e) {
         console.error("Failed to fetch loader versions", e);
         setLoaderVersions([]);
      } finally {
         setIsLoaderLoading(false);
      }
   };

   // Console view (#210): the selected server's console and tabs sit on the main page. The
   // Edit window still opens over it with every tab; while it's open, it owns the editor.
   const consoleLayout = globalSettings.layout === "console";
   const embeddedEditor = consoleLayout && !isEditModalOpen && !!selectedId && instances.some(i => i.id === selectedId);
   // The editor's tabs are on screen, in the Edit window or on the main page
   const editorOpen = isEditModalOpen || embeddedEditor;
   const [editorSlot, setEditorSlot] = useState<HTMLDivElement | null>(null);

   // Suggest RAM from the installed mods when the Configuration tab opens (#284)
   useEffect(() => {
      if (!editorOpen || editTab !== "config" || !selectedId) return;
      let cancelled = false;
      fetch(`/api/instances/${selectedId}/memory`)
         .then(res => res.ok ? res.json() : null)
         .then(data => { if (!cancelled) setInstanceMemoryAdvice(asAdvice(data)); })
         .catch(() => { if (!cancelled) setInstanceMemoryAdvice(null); });
      return () => { cancelled = true; };
   }, [editorOpen, editTab, selectedId]);

   // Suggest RAM from the selected modpack version's mods (#284)
   useEffect(() => {
      const source = addTab === "modrinth" || addTab === "curseforge" ? addTab : null;
      if (!source || !selectedModpack || !selectedModpackVersion) {
         setMemoryAdvice(null);
         setMemoryAdviceLoading(false);
         return;
      }
      let cancelled = false;
      setMemoryAdviceLoading(true);
      const params = new URLSearchParams({ source, project: String(selectedModpack.id), version: String(selectedModpackVersion) });
      fetch(`/api/modpacks/memory?${params}`)
         .then(res => res.ok ? res.json() : null)
         .then(data => {
            if (cancelled) return;
            const advice = asAdvice(data);
            setMemoryAdvice(advice);
            if (advice && !memoryTouched.current) setNewMemory(advice.memory);
         })
         .catch(() => { if (!cancelled) setMemoryAdvice(null); })
         .finally(() => { if (!cancelled) setMemoryAdviceLoading(false); });
      return () => { cancelled = true; };
   }, [addTab, selectedModpack?.id, selectedModpackVersion]);

   const fetchModpackVersions = async (packId: string, provider: string) => {
      setIsModpackVersionsLoading(true);
      try {
         const res = await fetch(`/api/mods/${provider}/${packId}/versions`);
         if (!res.ok) throw new Error("Failed to fetch modpack versions");
         const data = await res.json();
         setModpackVersions(data);
         if (data && data.length > 0) {
            const latestRelease = data.find((v: any) => v.version_type === "release") || data[0];
            setSelectedModpackVersion(latestRelease.id);
         } else {
            setSelectedModpackVersion("");
         }
      } catch (e) {
         console.error("Failed to fetch modpack versions", e);
         setModpackVersions([]);
         setSelectedModpackVersion("");
      } finally {
         setIsModpackVersionsLoading(false);
      }
   };

   const addingBedrock = addTab === "custom" && isBedrockType(selectedAddLoader);
   const newPropertyFields = useServerPropertyFields(addingBedrock);
   // Only the settings this edition has and the user filled in; the rest keep Minecraft's defaults
   const filledNewProperties = () => Object.fromEntries(
      Object.entries(newProperties).filter(([env, value]) => value.trim() && newPropertyFields.some(f => f.env === env)));
   const newPropertyErrors = serverPropertyErrors(newPropertyFields, newProperties);
   const newPropertiesInvalid = Object.keys(newPropertyErrors).length > 0;

   const [portBounds, setPortBounds] = useState({ min: 1, max: 65535 });
   const portValid = Number.isInteger(Number(newPort)) && Number(newPort) >= portBounds.min && Number(newPort) <= portBounds.max;
   const [portHint, setPortHint] = useState("");
   useEffect(() => {
      if (!isAddModalOpen) return;
      let active = true;
      setNewPort("");
      setPortBounds({ min: 1, max: 65535 });
      setPortHint("Checking available ports…");
      fetch(`/api/game-ports?bedrock_server=${addingBedrock}`)
         .then(async res => {
            if (!res.ok) throw await responseError(res, "Could not check available ports");
            const data = await res.json();
            if (!active) return;
            setPortBounds({ min: data.min, max: data.max });
            setNewPort(data.port?.toString() || "");
            setPortHint(data.port === null ? "No free ports remain." :
               data.max < 65535 ? `The dashboard publishes ports ${data.min}–${data.max}.` : "");
         })
         .catch(() => { if (active) setPortHint("Could not check available ports. Enter a port manually."); });
      return () => { active = false; };
   }, [isAddModalOpen, addingBedrock]);

   // Bedrock uses its own versions, port, and world options, so switching to or from it resets them
   const selectAddLoader = (loader: string) => {
      const toBedrock = isBedrockType(loader);
      if (toBedrock !== isBedrockType(selectedAddLoader)) {
         setSelectedAddVersion("latest");
         if (toBedrock && !BEDROCK_LEVEL_TYPES.some(t => t.id === newLevelType)) setNewLevelType("DEFAULT");
         if (!toBedrock && newLevelType === "LEGACY") setNewLevelType("DEFAULT");
         if (toBedrock && !BEDROCK_GAMEMODES.includes(newGamemode)) setNewGamemode("survival");
      }
      setSelectedAddLoader(loader);
   };

   const handleAddInstance = async (e: React.FormEvent) => {
      e.preventDefault();
      if (!eulaAccepted || newPropertiesInvalid) return;
      setIsCreating(true);
      try {
         if (addTab === 'import') {
            if (!importFile) {
               await showAlert("Please select a ZIP file first.", "Error");
               setIsCreating(false);
               return;
            }
            // Checked before the upload, which can take long. The unpacked size is checked after it.
            const space = await fetchDiskSpace();
            if (space && importFile.size > space.max_upload) {
               await showAlert(`This file is ${formatBytes(importFile.size)}, and Isopod has room to import up to ${formatBytes(space.max_upload)}. Free up some disk space and try again.`, "Not Enough Disk Space");
               setIsCreating(false);
               return;
            }
            const formData = new FormData();
            formData.append("file", importFile);
            if (newName) formData.append("name", newName);
            if (newPort) formData.append("port", newPort);
            if (newDifficulty) formData.append("difficulty", newDifficulty);
            if (newGamemode) formData.append("gamemode", newGamemode);
            if (newSeed) formData.append("seed", newSeed);
            if (newLevelType) formData.append("level_type", newLevelType);
            formData.append("generate_structures", String(newGenerateStructures));
            // The import form has no RAM field; an export keeps its own RAM (#284)
            formData.append("group", newGroup);
            formData.append("eula_accepted", "true");
            formData.append("properties", JSON.stringify(filledNewProperties()));

            setImportProgress(0);
            setImportStatus("Uploading ZIP file...");

            const xhr = new XMLHttpRequest();

            const promise = new Promise<any>((resolve, reject) => {
               xhr.upload.addEventListener("progress", (event) => {
                  if (event.lengthComputable) {
                     const percentage = Math.round((event.loaded / event.total) * 100);
                     setImportProgress(percentage);
                     if (percentage === 100) {
                        setImportStatus("Extracting ZIP on server...");
                     }
                  }
               });

               xhr.addEventListener("load", () => {
                  if (xhr.status >= 200 && xhr.status < 300) {
                     try {
                        resolve(JSON.parse(xhr.responseText));
                     } catch (e) {
                        resolve({ message: "Import completed" });
                     }
                  } else {
                     try {
                        const err = JSON.parse(xhr.responseText);
                        reject(new Error(err.detail || "Failed to import instance"));
                     } catch (e) {
                        reject(new Error("Failed to import instance"));
                     }
                  }
               });

               xhr.addEventListener("error", () => {
                  reject(new Error("Network upload error"));
               });

               xhr.open("POST", "/api/instances/import");
               xhr.send(formData);
            });

            const data = await promise;
            const iconError = data?.id ? await uploadNewInstanceIcon(data.id) : null;
            await fetchInstances();
            if (data?.id) await selectServerRef.current(data.id);
            setIsAddModalOpen(false);
            setImportFile(null);
            setNewIconFile(null);
            setNewName("");
            setImportProgress(null);
            setImportStatus("");
            if (iconError) {
               const baseMsg = data?.warning ? `Instance imported. ${data.warning}` : "Instance imported.";
               await showAlert(`${baseMsg} However, the custom icon was rejected: ${iconError}`, "Icon Upload Failed");
            } else {
               await showAlert(
                  data?.warning ? `Instance imported. ${data.warning}` : "Instance imported successfully!",
                  data?.warning ? "Imported with changes" : "Success",
               );
            }
            setIsCreating(false);
            return;
         }

         const body: any = {
            name: newName,
            // Modpacks and imports are always Java servers
            template: (isBedrockType(selectedAddLoader) && !addingBedrock ? "VANILLA" : selectedAddLoader).toLowerCase(),
            port: Number(newPort),
            version: selectedAddVersion === 'latest' ? '' : selectedAddVersion,
            loader_version: selectedAddLoaderVersion,
            modrinth_id: addTab === 'modrinth' && selectedModpack ? selectedModpack.id : null,
            cf_id: addTab === 'curseforge' && selectedModpack ? selectedModpack.id : null,
            modpack_version: (addTab === 'modrinth' || addTab === 'curseforge') && selectedModpack ? selectedModpackVersion : null,
            icon_url: (addTab === 'modrinth' || addTab === 'curseforge') && selectedModpack ? selectedModpack.icon_url : null,
            seed: newSeed,
            level_type: newLevelType,
            difficulty: newDifficulty,
            gamemode: newGamemode,
            generate_structures: newGenerateStructures,
            memory: newMemory || globalSettings.defaultMemory || "1G",
            group: newGroup,
            whitelist_enabled: modalWhitelistEnabled,
            whitelist_users: (modalWhitelistUsers && modalWhitelistUsers.length > 0) ? modalWhitelistUsers : (globalSettings.defaultWhitelistUsers || []),
            eula_accepted: eulaAccepted,
            properties: filledNewProperties()
         };

         const res = await fetch("/api/instances", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body)
         });
         if (!res.ok) throw await responseError(res, "Failed to create instance");
         const data = await res.json();
         const iconError = await uploadNewInstanceIcon(data.id);

         // In one go: Edit must not open for the server that was selected before
         setInstances((prev: Instance[]) => [...prev, data]);
         await selectServerRef.current(data.id);
         setIsAddModalOpen(false);

         // Reset states
         setNewName("");
         setNewIconFile(null);
         setSelectedModpack(null);
         setModpackVersions([]);
         setSelectedModpackVersion("");
         setSelectedAddVersion("latest");
         setSelectedAddLoader((globalSettings.defaultLoader || "VANILLA").toUpperCase());
         setSelectedAddLoaderVersion("latest");
         setNewSeed("");
         setNewLevelType("DEFAULT");
         setNewDifficulty("easy");
         setNewGamemode("survival");
         setNewGenerateStructures(true);
         setNewMemory(globalSettings.defaultMemory || "1G");
         memoryTouched.current = false;
         setNewProperties({});
         setShowNewProperties(false);
         setModalWhitelistEnabled(globalSettings.defaultWhitelistEnabled ?? false);
         setModalWhitelistUsers([...(globalSettings.defaultWhitelistUsers || [])]);
         setModalWhitelistUserDraft("");

         await fetchInstances();
         if (iconError) {
            await showAlert(`Instance created, but its custom icon was rejected: ${iconError}`, "Icon Upload Failed");
         }
      } catch (e) {
         console.error(e);
         await showCurseForgeError(`Failed to create instance: ${errorMessage(e)}`, "Creation Failed");
      } finally {
         setIsCreating(false);
         setImportProgress(null);
         setImportStatus("");
      }
   };


   const fetchGroups = async () => {
      try {
         const res = await fetch("/api/groups");
         const data = await res.json();
         setGroups(["No group", ...data.filter((g: string) => g !== "No group")]);
      } catch (e) {
         console.error(e);
      }
   };

   const handleChangeGroup = async (id: string) => {
      const current = groups.filter(g => g !== "No group");
      const options = ["No group", ...current, NEW_GROUP_OPTION];
      const sel = await showSelect("Select a folder to move this server to:", options, "Move to Folder");
      if (sel) {
         let finalGroup = sel;
         if (sel === NEW_GROUP_OPTION) {
            finalGroup = await showPrompt("Enter a name for the new folder:", "", "Create New Folder") || "";
            if (!finalGroup) return;
         }
         try {
            const res = await fetch(`/api/instances/${id}/group`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ group: finalGroup }) });
            if (!res.ok) throw await responseError(res, "Failed to move server");
            fetchInstances(); fetchGroups();
         } catch (e) {
            await showAlert(`Could not move server to "${finalGroup}": ${errorMessage(e)}`, "Move Failed");
         }
      }
   };

   const handleDuplicate = async (id: string) => {
      const originalInstance = instances.find(i => i.id === id);
      const originalName = originalInstance ? originalInstance.name : id;
      const defaultName = `Copy of ${originalName}`;
      const name = await showPrompt("Name for duplicate:", defaultName, "Duplicate Server");
      if (name) {
         try {
            const res = await fetch(`/api/instances/${id}/duplicate`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) });
            if (!res.ok) throw await responseError(res, "Failed to duplicate server");
            fetchInstances();
         } catch (e) {
            await showAlert(`Could not duplicate "${originalName}": ${errorMessage(e)}`, "Duplicate Failed");
         }
      }
   };

   const handleIconUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
      if (!pendingIconId || !e.target.files?.[0]) return;
      const file = e.target.files[0];
      const formData = new FormData();
      formData.append("file", file);
      try {
         const res = await fetch(`/api/instances/${pendingIconId}/icon`, { method: "POST", body: formData });
         if (res.ok) {
            setIconCacheBuster(Date.now());
            await fetchInstances();
         } else {
            const data = await res.json().catch(() => null);
            await showAlert(data?.detail || "Failed to upload icon. Ensure it is a valid PNG, JPEG, WebP, GIF, BMP, or ICO image.", "Upload Error");
         }
      } catch (err) {
         console.error(err);
         await showAlert("Error uploading icon to server.", "Network Error");
      }
      setPendingIconId(null);
      e.target.value = "";
   };

   const uploadNewInstanceIcon = async (instanceId: string): Promise<string | null> => {
      if (!newIconFile) return null;
      const formData = new FormData();
      formData.append("file", newIconFile);
      try {
         const res = await fetch(`/api/instances/${instanceId}/icon`, { method: "POST", body: formData });
         if (res.ok) {
            setIconCacheBuster(Date.now());
            return null;
         }
         const data = await res.json().catch(() => null);
         return data?.detail || "Failed to upload icon. Ensure it is a valid PNG, JPEG, WebP, GIF, BMP, or ICO image.";
      } catch (err) {
         console.error("Failed to upload instance icon", err);
         return "Error uploading icon to server.";
      }
   };

   const handleExport = (id: string) => {
      setExportInstanceId(id);
      setExportWorld(true);
      setExportConfigs(true);
      setExportMods(true);
      setExportPlugins(true);
      setExportLogs(false);
      setIsExportModalOpen(true);
   };

   const closeExport = () => {
      exportRequest.current?.abort();
      setIsExportModalOpen(false);
   };

   const handleExportSubmit = async () => {
      if (!exportInstanceId) return;
      const request = new AbortController();
      exportRequest.current = request;
      setIsExporting(true);
      const params = new URLSearchParams({
         world: exportWorld.toString(),
         mods: exportMods.toString(),
         configs: exportConfigs.toString(),
         plugins: exportPlugins.toString(),
         logs: exportLogs.toString()
      });
      try {
         const res = await fetch(`/api/instances/${exportInstanceId}/export?${params.toString()}`, { method: "POST", signal: request.signal });
         const data = await res.json().catch(() => ({}));
         if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Couldn't export the server.");
         const link = document.createElement("a");
         link.href = data.download;
         link.download = `${exportInstanceId}.zip`;
         document.body.appendChild(link);
         link.click();
         link.remove();
         setIsExportModalOpen(false);
      } catch (e) {
         if (!request.signal.aborted) await showAlert(errorMessage(e), "Export Failed");
      } finally {
         if (exportRequest.current === request) {
            exportRequest.current = null;
            setIsExporting(false);
         }
      }
   };

   const handleRenameGroup = async (groupName: string) => {
      if (groupName === "No group") return;
      const newName = await showPrompt(`Enter new name for group "${groupName}":`, groupName, "Rename Group");
      if (newName && newName !== groupName) {
         try {
            const res = await fetch(`/api/groups/${encodeURIComponent(groupName)}/rename`, {
               method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ new_name: newName })
            });
            if (!res.ok) throw await responseError(res, "Failed to rename group");
            await fetchInstances(); await fetchGroups();
         } catch (e) {
            await showAlert(`Could not rename group "${groupName}": ${errorMessage(e)}`, "Rename Failed");
         }
      }
   };

   const handleDeleteGroup = async (groupName: string) => {
      if (groupName === "No group") return;
      const confirmed = await showConfirm(`Are you sure you want to remove the group "${groupName}"?`, "Remove Group");
      if (!confirmed) return;
      try {
         const res = await fetch(`/api/groups/${encodeURIComponent(groupName)}`, { method: "DELETE" });
         if (!res.ok) throw await responseError(res, "Failed to remove group");
         await fetchInstances(); await fetchGroups();
      } catch (e) {
         await showAlert(`Could not remove group "${groupName}": ${errorMessage(e)}`, "Remove Failed");
      }
   };

   const handleDelete = async (id: string, permanent: boolean) => {
      deletingServer.current = true;
      try {
         const res = await fetch(`/api/instances/${id}${permanent ? "?permanent=true" : ""}`, { method: "DELETE" });
         if (!res.ok) throw await responseError(res, "Failed to delete instance");
         forgetDeleted(id);
         setSelectedId(null);
      } catch (err) {
         console.error(err);
         const reason = errorMessage(err);
         const gone = reason.startsWith("The server is deleted");
         setDeleteTarget(null);
         if (gone) {
            // Not after the message is closed: it would still be there behind it
            forgetDeleted(id);
            setSelectedId(null);
            fetchInstances();
         }
         await showAlert(gone ? reason : `The instance was not deleted: ${reason}`, "Delete Error");
      } finally {
         deletingServer.current = false;
         setDeleteTarget(null);
         fetchInstances();
      }
   };

   // Forgets a server's loaded settings and any still on their way
   const forgetConfig = (id: string) => {
      if (configForRef.current === id) {
         configForRef.current = null;
         setConfigFor(null);
         setOriginalConfig(null);
      }
      latestConfigRequest.current++;
      changesAfterRename.current = null;
      setSavedUsers(null);
   };
   const forgetDeleted = (id: string) => {
      deletions.current[id] = deletionsOf(id) + 1;
      forgetConfig(id);
   };

   // A rename changes the server's saved settings, such as its MOTD, so they're loaded again. Unsaved changes
   // go on top of the new ones, whenever those have loaded.
   const reloadAfterRename = (id: string, newId: string) => {
      if (configForRef.current !== id) return;
      const { environment: was, ...restBefore } = JSON.parse(originalConfigRef.current);
      const { environment: mine, ...rest } = configRef.current as { environment: Record<string, string> } & Record<string, unknown>;
      const changed = (a: Record<string, unknown>, b: Record<string, unknown>) =>
         [...new Set([...Object.keys(a), ...Object.keys(b)])].filter(key => JSON.stringify(a[key]) !== JSON.stringify(b[key]));
      const settings = changed(restBefore, rest);
      const env = changed(was, mine);
      forgetConfig(id);
      if (settings.length || env.length) {
         changesAfterRename.current = {
            id: newId,
            apply: (loaded) => {
               const next = { ...loaded, environment: { ...loaded.environment } };
               for (const key of settings) next[key] = rest[key];
               for (const key of env) {
                  if (key in mine) next.environment[key] = mine[key];
                  else delete next.environment[key];
               }
               return next;
            },
         };
      }
      if (newId === id) fetchConfig(id);
   };

   const fetchConfig = async (id: string) => {
      const request = ++latestConfigRequest.current;
      if (configForRef.current !== id) {
         configForRef.current = null;
         setConfigFor(null);
         setConfig({ image: "", environment: {} });
         setOriginalConfig(null);
         setInstanceMods([]);
         latestModsMetaRef.current++;
         setInstalledModsMeta([]);
         setIsMetaLoading(false);
         latestResourcePacksMetaRef.current++;
         setInstalledResourcePacksMeta([]);
         setIsResourcePackMetaLoading(false);
         latestResourcePackSearchRef.current++;
         setResourcePackResults([]);
         setResourcePackSearchError("");
         setIsResourcePackSearching(false);
      }
      setConfigError("");
      try {
         const res = await fetch(`/api/instances/${id}/config`);
         if (!res.ok) throw await responseError(res, "Failed to load the server's settings");
         const answer = await res.json();
         const data = { ...answer, environment: answer.environment || {} };
         if (request !== latestConfigRequest.current) return selectedIdRef.current === id ? data : null;
         configForRef.current = id;
         setConfigFor(id);
         const renamed = changesAfterRename.current?.id === id ? changesAfterRename.current : null;
         changesAfterRename.current = null;
         setConfig(renamed ? renamed.apply(data) : data);
         setOriginalConfig(JSON.stringify(data));
         return data;
      } catch (e) {
         console.error("Failed to fetch config", e);
         if (request === latestConfigRequest.current) setConfigError(errorMessage(e));
         return null;
      }
   };

   // Whitelist on/off is saved with Save User Configuration, so it lives here rather than in config
   const [usersWhitelistOn, setUsersWhitelistOn] = useState(false);
   const [savedUsers, setSavedUsers] = useState<{ id: string; users: InstanceUser[]; whitelistOn: boolean } | null>(null);
   const latestUsersRequest = useRef(0);
   const usersLoaded = !!savedUsers && savedUsers.id === selectedId;

   const countUserChanges = () => {
      if (!savedUsers || !usersLoaded) return 0;
      const before = new Map(savedUsers.users.map(u => [u.name.toLowerCase(), JSON.stringify(u)]));
      const after = new Map(instanceUsers.map(u => [u.name.toLowerCase(), JSON.stringify(u)]));
      let count = savedUsers.whitelistOn !== usersWhitelistOn ? 1 : 0;
      for (const name of new Set([...before.keys(), ...after.keys()])) {
         if (before.get(name) !== after.get(name)) count++;
      }
      return count;
   };

   const fetchInstanceUsers = async (id: string) => {
      const request = ++latestUsersRequest.current;
      const current = () => request === latestUsersRequest.current && selectedIdRef.current === id;
      setIsUsersLoading(true);
      // Until they're here there's nothing to save, least of all another server's users
      setSavedUsers(null);
      setInstanceUsers([]);
      setUserPermissionSync(null);
      try {
         const [res, syncRes] = await Promise.all([
            fetch(`/api/instances/${id}/users`),
            fetch(`/api/instances/${id}/users/sync`).catch(() => null),
         ]);
         const data = res.ok ? await res.json() : null;
         const syncData = syncRes?.ok ? await syncRes.json().catch(() => null) : null;
         if (!current()) return;
         if (res.ok) {
            const usersList: InstanceUser[] = Array.isArray(data) ? data : (data.users || []);
            setInstanceUsers(usersList);
            setSeenPlayers(prev => {
               const existing = new Set(prev.map(p => p.name.toLowerCase()));
               const toAdd = usersList
                  .filter(u => u.name && !existing.has(u.name.toLowerCase()))
                  .map(u => ({ name: u.name, uuid: u.uuid || u.name }));
               return [...prev, ...toAdd];
            });
            const wlHeader = res.headers.get("X-Whitelist-Enabled");
            const whitelistOn = wlHeader !== null
               ? wlHeader === "true"
               : config.environment?.["ENABLE_WHITELIST"]?.toLowerCase() === "true";
            setUsersWhitelistOn(whitelistOn);
            setSavedUsers({ id, users: usersList, whitelistOn });
            if (wlHeader !== null) {
               // Bedrock's allowlist lives in ALLOW_LIST, which the save response carries
               applySavedEnv(id, env => isBedrockType(env.TYPE) ? env : { ...env, ENABLE_WHITELIST: whitelistOn ? "true" : "false" });
            }
         }
         setUserPermissionSync(syncData);
      } catch (e) {
         console.error("Failed to fetch instance users", e);
      } finally {
         if (request === latestUsersRequest.current) setIsUsersLoading(false);
      }
   };

   const permissionSyncAlertTitle = (sync: UserPermissionSync | null | undefined) => {
      if (!sync) return "Saved";
      if (sync.status === "pending_retry") return "Saved — Live Sync Failed";
      if (sync.status === "restart_required") return "Saved — Restart Required";
      if (sync.status === "applied") return "Saved and Applied Live";
      return "Saved";
   };

   const saveInstanceUsers = async (id: string) => {
      if (!usersLoaded || savedUsers?.id !== id) return;
      setIsUsersSaving(true);
      const isWlOn = usersWhitelistOn;
      try {
         const res = await fetch(`/api/instances/${id}/users`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
               users: instanceUsers,
               whitelist_enabled: isWlOn
            })
         });
         if (res.ok) {
            const data = await res.json().catch(() => ({}));
            // Not if another server's are open by now, or this one's are being loaded again
            setSavedUsers(prev => prev?.id === id ? { id, users: instanceUsers, whitelistOn: isWlOn } : prev);
            // Bedrock saves return the ALLOW_LIST, ALLOW_LIST_USERS and OPS they wrote
            applySavedEnv(id, env => data.environment ? { ...env, ...data.environment } : { ...env, ENABLE_WHITELIST: isWlOn ? "true" : "false" });
            const sync: UserPermissionSync | null = data.live_sync || null;
            if (selectedIdRef.current === id) setUserPermissionSync(sync);
            const message = sync?.summary || data.message || (isBedrockType(config.environment?.["TYPE"])
               ? (data.restart_required ? "Allowlist and operators saved. Restart the server to apply the allowlist on/off change." : "Allowlist and operators saved.")
               : "User management and whitelist saved successfully.");
            await showAlert(message, permissionSyncAlertTitle(sync));
         } else {
            const data = await res.json().catch(() => null);
            throw new Error(data?.detail || "Failed to save user configuration");
         }
      } catch (e: any) {
         await showAlert("Error saving users: " + e.message, "Save Failed");
      } finally {
         setIsUsersSaving(false);
      }
   };

   const retryInstanceUserSync = async (id: string) => {
      if (!id) return;
      setIsUsersSyncRetrying(true);
      try {
         const res = await fetch(`/api/instances/${id}/users/sync`, { method: "POST" });
         const data = await res.json().catch(() => ({}));
         if (!res.ok) {
            throw new Error(data?.detail || "Failed to retry live permission sync");
         }
         const sync: UserPermissionSync | null = data.live_sync || null;
         if (selectedIdRef.current === id) setUserPermissionSync(sync);
         await showAlert(sync?.summary || data.message || "Permission sync updated.", permissionSyncAlertTitle(sync));
      } catch (e: any) {
         await showAlert("Error retrying live permission sync: " + e.message, "Sync Retry Failed");
      } finally {
         setIsUsersSyncRetrying(false);
      }
   };

   // Verify Minecraft User for User Management Tab. playerdb's lookup is for Java accounts;
   // a Bedrock gamertag is used as typed.
   const lookupJavaUsers = !isBedrockType(config.environment?.["TYPE"]);
   useEffect(() => {
      let current = true;
      setUserSearchProblem("");
      // Add Player adds the player in the preview, so it mustn't outlive its name
      setUserSearchPreview(prev => isNamed(prev, userSearchText) ? prev : null);
      const timer = setTimeout(async () => {
         let found: Player | null = null;
         let problem: LookupProblem = "";
         if (userSearchText.trim().length >= 3 && lookupJavaUsers) {
            setIsUserSearchVerifying(true);
            try {
               found = await lookupPlayer(userSearchText.trim());
               if (!found) problem = "missing";
            } catch {
               problem = "unverified";
            }
            if (!current) return;
            setIsUserSearchVerifying(false);
         }
         setUserSearchPreview(found);
         setUserSearchProblem(problem);
         if (found) {
            const p = found;
            setSeenPlayers(prev => {
               if (prev.find(x => x.name.toLowerCase() === p.name.toLowerCase())) return prev;
               return [p, ...prev].slice(0, 50);
            });
         }
      }, 500);
      return () => {
         current = false;
         clearTimeout(timer);
         setIsUserSearchVerifying(false);
      };
   }, [userSearchText, lookupJavaUsers]);

   const fetchMcVersions = async () => {
      setIsVersionsLoading(true);
      setVersionsError("");
      try {
         const res = await fetch("/api/meta/versions");
         if (!res.ok) throw await responseError(res, "Couldn't load the list of Minecraft versions.");
         const data = await res.json();
         const versions = data.versions || [];
         setMcVersions(versions);

         // Auto-resolve 'latest' if it's still selected
         if (selectedAddVersion === "latest" && versions.length > 0) {
            const latestStable = versions.find((v: any) => v.type === 'release');
            if (latestStable) {
               setSelectedAddVersion(latestStable.id);
            }
         }
      } catch (e) {
         console.error("Failed to fetch MC versions", e);
         setVersionsError(errorMessage(e));
      } finally {
         setIsVersionsLoading(false);
      }
   };

   const handleModpackSearch = async (query: string, provider: string) => {
      setIsModpackLoading(true);
      setModpackSearchError("");
      try {
         const url = provider === "modrinth"
            ? `/api/mods/search/${provider}?q=${encodeURIComponent(query)}&class_type=modpack&only_server_side=${onlyServerSideModpacks}`
            : `/api/mods/search/${provider}?q=${encodeURIComponent(query)}&class_type=modpack`;
         const res = await fetch(url);
         if (!res.ok) {
            const body = await res.json().catch(() => null);
            throw new Error(typeof body?.detail === "string" ? body.detail : `${provider} search failed`);
         }
         const data = await res.json();
         setModpackResults(Array.isArray(data) ? data : []);
      } catch (e) {
         console.error("Search error:", e);
         setModpackSearchError(e instanceof Error ? e.message : `${provider} search failed`);
         setModpackResults([]);
      } finally {
         setIsModpackLoading(false);
      }
   };


   // Server Settings values the backend would reject. Like the backend, only changed values are checked:
   // unchanged ones may be other forms itzg accepts, like MODE=0
   const editPropertyErrors = (() => {
      if (!instanceProperties || instanceProperties.id !== selectedId) return {};
      const saved: Record<string, string> = originalConfig ? JSON.parse(originalConfig).environment || {} : {};
      const changed = Object.entries(config.environment || {}).filter(([env, value]) => value !== saved[env]);
      return serverPropertyErrors(instanceProperties.fields, Object.fromEntries(changed));
   })();
   const editPropertiesInvalid = Object.keys(editPropertyErrors).length > 0;

   const handleSaveConfig = async () => {
      if (!selectedId || !configLoaded || editPropertiesInvalid) return;

      // IMPORTANT: Do NOT delete RESOURCE_PACK_ID — set it to empty string instead.
      // The itzg image only overwrites server.properties values for env vars that are present.
      // If we delete the env var, the old stale value (e.g. "fresh-animations") persists in server.properties.
      // Create a copy of the environment for final processing
      const finalEnv: Record<string, string> = { ...config.environment };

      // Explicitly clear legacy problematic keys but KEEP internal tracking
      delete finalEnv["ISOPOD_PACK_ID"];

      // A Server Settings field left empty is left to server.properties (#89)
      for (const field of instanceProperties?.id === selectedId ? instanceProperties.fields : []) {
         if (finalEnv[field.env] !== undefined && !finalEnv[field.env].trim()) delete finalEnv[field.env];
      }

      // Force-reset RESOURCE_PACK_ID to empty so itzg clears it from server.properties
      finalEnv["RESOURCE_PACK_ID"] = "";

      // The itzg image does NOT have a built-in RESOURCE_PACK_ID env var.
      // Use CUSTOM_SERVER_PROPERTIES to explicitly clear the stale resource-pack-id 
      // that was previously written to server.properties.
      const customProps: string[] = [];
      customProps.push("resource-pack-id=");

      // Merge with any existing custom properties
      if (finalEnv["CUSTOM_SERVER_PROPERTIES"]) {
         const existing = finalEnv["CUSTOM_SERVER_PROPERTIES"].split("\n")
            .filter(l => !l.trim().startsWith("resource-pack-id"));
         customProps.push(...existing);
      }
      finalEnv["CUSTOM_SERVER_PROPERTIES"] = customProps.join("\n");

      // Safety check for uppercase policy — only RESOURCE_PACK_ENFORCE is recognized by itzg image
      if (finalEnv["RESOURCE_PACK_ENFORCE"] === "true") finalEnv["RESOURCE_PACK_ENFORCE"] = "TRUE";
      // Remove REQUIRE_RESOURCE_PACK — it's not a real itzg env var and may cause conflicts
      delete finalEnv["REQUIRE_RESOURCE_PACK"];

      // Final prompt safety
      if (finalEnv["RESOURCE_PACK_PROMPT"] && !finalEnv["RESOURCE_PACK_PROMPT"].trim().startsWith('{')) {
         finalEnv["RESOURCE_PACK_PROMPT"] = JSON.stringify({ text: finalEnv["RESOURCE_PACK_PROMPT"] });
      }

      const updatedConfig = { ...config, environment: finalEnv };

      if (JSON.stringify(updatedConfig) === originalConfig) {
         await showAlert("No changes to save.", "Settings");
         return;
      }

      const status = statuses[selectedId];
      const isRunning = status && status.is_running;

      let proceed = false;
      let shouldRestartAfter = false;

      if (isRunning) {
         const confirmed = await showConfirm("Apply changes and restart the server now?", "Apply Configuration");
         if (confirmed) {
            proceed = true;
            shouldRestartAfter = true;
         }
      } else {
         const confirmed = await showConfirm("Save changes to instance configuration?", "Save Configuration");
         if (confirmed) {
            proceed = true;
         }
      }

      if (!proceed) return;

      setIsSaving(true);
      try {
         const res = await fetch(`/api/instances/${selectedId}/config`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(updatedConfig)
         });
         setIsSaving(false);
         if (!res.ok) throw await responseError(res, "Failed to save config");
         const saved = await res.json().catch(() => ({}));
         if (configForRef.current === selectedId) {
            setOriginalConfig(JSON.stringify(updatedConfig));
            setConfig(updatedConfig); // Also update live state
         }
         await fetchInstanceMods(selectedId, true);
         void refreshFiles();

         const notDownloaded = failedDownloads(saved);
         if (shouldRestartAfter) {
            setIsEditModalOpen(false); // Exit to main screen
            // The restart can show a message too, and there's only room for one at a time
            await handleRestart(selectedId);
            if (notDownloaded) await showAlert(`Changes saved.\n${notDownloaded}`, "Some Mods Weren't Downloaded");
         } else if (notDownloaded) {
            await showAlert(`Changes saved.\n${notDownloaded}`, "Some Mods Weren't Downloaded");
            fetchStatus(selectedId);
         } else {
            await showAlert(
               saved.snapshot
                  ? "Changes saved. A snapshot was taken first, so you can roll back from the sidebar or the Backups tab."
                  : "Changes saved explicitly.",
               "Configuration",
            );
            fetchStatus(selectedId);
         }

      } catch (e: any) {
         await showAlert("Save Error: " + e.message, "Save Failed");
      } finally {
         setIsSaving(false);
      }
   };

   const handleRestoreSnapshot = async (id: string, snapshot: PendingSnapshot) => {
      const isRunning = statuses[id]?.is_running;
      const confirmed = await showConfirm(
         `Roll back to ${snapshot.reason.replace(/^Before/, "before")}? This puts the world, mods, config, and server settings back to how they were then. Everything since is lost.` +
            (isRunning ? " The server will be stopped first." : ""),
         "Restore Previous State",
      );
      if (!confirmed) return;
      try {
         if (isRunning) {
            const stopRes = await fetch(`/api/instances/${id}/stop`, { method: "POST" });
            if (!stopRes.ok) throw await responseError(stopRes, "Failed to stop the server");
         }
         const res = await fetch(`/api/instances/${id}/backups/${encodeURIComponent(snapshot.name)}/restore`, { method: "POST" });
         if (!res.ok) throw await responseError(res, "Restore failed");
         await showAlert("Restored the previous state. Start the server when you're ready.", "Restore Previous State");
      } catch (e) {
         console.error("Snapshot restore failed", e);
         await showAlert(errorMessage(e), "Restore Failed");
      } finally {
         fetchStatus(id);
      }
   };

   const handleDismissSnapshot = async (id: string) => {
      try {
         const res = await fetch(`/api/instances/${id}/snapshots/pending`, { method: "DELETE" });
         if (!res.ok) throw await responseError(res, "Failed to dismiss");
      } catch (e) {
         console.error("Dismiss snapshot failed", e);
         await showAlert(errorMessage(e), "Error");
      } finally {
         fetchStatus(id);
      }
   };

   const handleRestart = async (id: string) => {
      try {
         setStatuses((prev: Record<string, InstanceStatus>) => ({
            ...prev,
            [id]: { ...prev[id], is_running: true, is_ready: false, startup_status: "Restarting...", startup_percent: 0 }
         }));
         // We use stop then start for a clean reload of compose
         const stopRes = await fetch(`/api/instances/${id}/stop`, { method: "POST" });
         if (wasInterrupted(stopRes)) return;
         if (!stopRes.ok) throw await responseError(stopRes, "Failed to stop container");
         setStatuses((prev: Record<string, InstanceStatus>) => ({
            ...prev,
            [id]: { ...prev[id], is_running: true, is_ready: false, startup_status: "Starting...", startup_percent: 0 }
         }));
         const startRes = await fetch(`/api/instances/${id}/start`, { method: "POST" });
         if (wasInterrupted(startRes)) return;
         if (!startRes.ok) {
            const err = await responseError(startRes, "Failed to start container");
            throw new Error(`The server stopped but did not start again. ${err.message}`);
         }

         // Modal closure already handled by handleSaveConfig if coming from there

         setTimeout(() => {
            fetchStatus(id);
         }, 2000);
         const { warning } = await startRes.json().catch(() => ({}));
         if (warning) await showAlert(warning, "Resource Packs Not Updated");
      } catch (e) {
         console.error("Restart failed", e);
         fetchStatus(id);
         await showAlert(`Restart Error: ${errorMessage(e)}`, "Restart Failed");
      }
   };

   const fetchFileList = async (id: string | null, path: string = ".") => {
      const request = ++latestFileListRef.current;
      openFolderRef.current = { id, path };
      setIsFilesLoading(true);
      setFilesError("");
      try {
         const url = id
            ? `/api/instances/${id}/files?path=${encodeURIComponent(path)}`
            : `/api/files?path=${encodeURIComponent(path)}`;
         const res = await fetch(url);
         if (!res.ok) throw await responseError(res, "Failed to list files");
         const data = await res.json();
         if (request !== latestFileListRef.current) return;
         setFileList(data.items || []);
         // The breadcrumb splits this, so never store a missing path
         setCurrentFilePath(typeof data.path === "string" ? data.path : path);
      } catch (e) {
         console.error("Failed to fetch files", e);
         if (request !== latestFileListRef.current) return;
         // The old folder's files under the new folder's name would be worse than none
         setFileList([]);
         setSelectedFileNames([]);
         setCurrentFilePath(path);
         setFilesError(errorMessage(e));
      } finally {
         if (request === latestFileListRef.current) setIsFilesLoading(false);
      }
   };

   const handleVersionClick = async (vId: string, environment: Record<string, string> = config.environment) => {
      if (vId === environment["VERSION"]) return;

      setPendingVersion(vId);
      setIsVersionModalOpen(true);
      const request = ++latestCompatibilityRef.current;
      setIsCheckingCompatibility(true);
      setCompatibility(NOTHING_CHECKED);
      setCompatibilityError("");

      try {
         const loader = getInstanceModLoader(environment) || "VANILLA";
         const modrinthIds = (environment["MODRINTH_PROJECTS"] || "").split(',').filter(Boolean);
         const curseforgeIds = (environment["CURSEFORGE_FILES"] || "").split(',').filter(Boolean);

         const res = await fetch("/api/mods/check-compatibility", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
               mc_version: vId,
               loader: loader,
               modrinth_ids: modrinthIds,
               curseforge_ids: curseforgeIds
            })
         });
         if (!res.ok) throw await responseError(res, `The server answered ${res.status}`);
         const data = await res.json();
         if (!Array.isArray(data?.compatible) || !Array.isArray(data?.incompatible)) throw new Error("The answer couldn't be read");
         if (request === latestCompatibilityRef.current) setCompatibility({ ...NOTHING_CHECKED, ...data });
      } catch (e) {
         console.error("Compatibility check failed", e);
         if (request === latestCompatibilityRef.current) setCompatibilityError(errorMessage(e));
      } finally {
         if (request === latestCompatibilityRef.current) setIsCheckingCompatibility(false);
      }
   };

   // Newest stable release in the Mojang manifest (ordered newest first).
   const latestRelease: { id: string; type: string } | undefined = mcVersions.find((v: { type: string }) => v.type === 'release');

   // Compare by manifest position rather than parsing version strings, so year-based ids (e.g. 26.1) order correctly.
   const isOutdatedRelease = (version?: string) => {
      if (!version || !latestRelease) return false;
      const idx = mcVersions.findIndex((v: { id: string }) => v.id === version);
      const latestIdx = mcVersions.indexOf(latestRelease);
      return idx > latestIdx;
   };

   // The rest happens once Edit has the server's settings
   const openVersionUpdate = () => {
      if (!selectedId || !latestRelease) return;
      versionUpdateFor.current = selectedId;
      setIsGlobalBrowser(false);
      setIsEditModalOpen(true);
      setEditTab("version");
   };

   const compatibilityUnknown = Boolean(compatibilityError) || compatibility.unchecked.length > 0;

   const applyVersionChange = () => {
      const newEnv = { ...config.environment };
      newEnv["VERSION"] = pendingVersion;

      if (updateMods && !compatibilityError) {
         // Only mods known not to work are left out. A pin to a version for the old Minecraft goes if there's a new one.
         const listed = (mods: any[], provider: ModProvider, entry: string) =>
            mods.some(m => m.provider === provider && m.id === (provider === "modrinth" ? envModId(entry) : entry));
         const kept = (provider: ModProvider) => (newEnv[MOD_ENV_KEYS[provider].enabled] || "").split(",").map(e => e.trim())
            .filter(entry => entry && !listed(compatibility.incompatible, provider, entry))
            .map(entry => provider === "modrinth" && listed(compatibility.compatible, provider, entry) ? envModId(entry) : entry)
            .join(",");

         newEnv["MODRINTH_PROJECTS"] = kept("modrinth");
         if (newEnv["CURSEFORGE_FILES"]) newEnv["CURSEFORGE_FILES"] = kept("curseforge");
      }

      if (updateLoader) {
         // Clear loader version to pull latest for new MC version
         newEnv["LOADER_VERSION"] = "";
      }

      setConfig(prev => ({ ...prev, environment: newEnv }));
      setIsVersionModalOpen(false);
   };

   const handleOpenFile = async (id: string | null, path: string, name: string) => {
      try {
         const url = id
            ? `/api/instances/${id}/file/content?path=${encodeURIComponent(path)}`
            : `/api/file/content?path=${encodeURIComponent(path)}`;
         const res = await fetch(url);
         if (!res.ok) throw new Error("Could not read file");
         const data = await res.json();
         setViewingFile({ name, instanceId: id, path, content: data.content, original: data.content, saving: false, notice: "" });
      } catch (e: any) {
         await showAlert(e.message, "File Error");
      }
   };

   const saveViewingFile = async () => {
      const file = viewingFile;
      if (!file?.instanceId || isGlobalBrowser || file.instanceId !== selectedId || file.saving || file.content === file.original) return;
      setViewingFile({ ...file, saving: true });
      try {
         const res = await fetch(`/api/instances/${file.instanceId}/file/content`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ path: file.path, content: file.content }),
         });
         const data = await res.json();
         if (!res.ok) throw new Error(data.detail || "Could not save file");
         const notice = [
            data.restart_required ? "Saved. Restart the server to apply this change." : "Saved.",
            data.synced_env?.length > 0 && `Also updated in the server's settings: ${data.synced_env.join(", ")}`,
         ].filter(Boolean).join(" ");
         setViewingFile(current => current?.saving && current.path === file.path && current.instanceId === file.instanceId
            ? { ...current, original: file.content, saving: false, notice: current.content === file.content ? notice : "" }
            : current);
      } catch (error) {
         setViewingFile(current => current?.path === file.path && current.instanceId === file.instanceId ? { ...current, saving: false } : current);
         await showAlert(error instanceof Error ? error.message : "Could not save file", "File Error");
      }
   };

   const getFileApiBase = () => {
      const id = isGlobalBrowser ? null : selectedId;
      return id ? `/api/instances/${id}/files` : `/api/files`;
   };

   const refreshFiles = async () => {
      // This can run long after a slow upload started, when another folder or server is open
      const instanceId = isGlobalBrowser ? null : selectedId;
      const open = openFolderRef.current;
      if (open?.id === instanceId) await fetchFileList(open.id, open.path);
   };

   const handleCreateFileOrFolder = async (name: string, is_dir: boolean) => {
      if (!name || !name.trim()) {
         setInlineEditing(null);
         return;
      }
      const base = getFileApiBase();
      try {
         const res = await fetch(`${base}/create`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ path: currentFilePath, name: name.trim(), is_dir })
         });
         if (!res.ok) {
            const err = await res.json().catch(() => ({ detail: "Failed to create" }));
            throw new Error(err.detail || "Failed to create");
         }
         setInlineEditing(null);
         await refreshFiles();
      } catch (err: any) {
         await showAlert(err.message, "Create Error");
      }
   };

   const handleRenameFileOrFolder = async (oldName: string, newName: string) => {
      if (!newName || !newName.trim() || oldName === newName.trim()) {
         setInlineEditing(null);
         return;
      }
      const base = getFileApiBase();
      const oldPath = currentFilePath === "." ? oldName : `${currentFilePath}/${oldName}`;
      try {
         const res = await fetch(`${base}/rename`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ path: oldPath, new_name: newName.trim() })
         });
         if (!res.ok) {
            const err = await res.json().catch(() => ({ detail: "Failed to rename" }));
            throw new Error(err.detail || "Failed to rename");
         }
         setInlineEditing(null);
         await refreshFiles();
      } catch (err: any) {
         await showAlert(err.message, "Rename Error");
      }
   };

   const handleDeleteFilesOrFolders = async (names: string[]) => {
      if (!names || names.length === 0) return;
      const msg = names.length === 1 
         ? `Are you sure you want to delete "${names[0]}"?`
         : `Are you sure you want to delete ${names.length} items?`;
      const confirmed = await showConfirm(msg, "Delete");
      if (!confirmed) return;

      const base = getFileApiBase();
      const paths = names.map(n => currentFilePath === "." ? n : `${currentFilePath}/${n}`);
      try {
         const res = await fetch(`${base}/delete`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ paths })
         });
         if (!res.ok) {
            const err = await res.json().catch(() => ({ detail: "Failed to delete" }));
            throw new Error(err.detail || "Failed to delete");
         }
         setSelectedFileNames([]);
         await refreshFiles();
      } catch (err: any) {
         await showAlert(err.message, "Delete Error");
      }
   };

   const handleDownloadFilesOrFolders = (names: string[]) => {
      if (!names || names.length === 0) return;
      const base = getFileApiBase();
      if (names.length === 1) {
         const path = currentFilePath === "." ? names[0] : `${currentFilePath}/${names[0]}`;
         window.open(`${base}/download?path=${encodeURIComponent(path)}`, "_blank");
      } else {
         const paths = names.map(n => currentFilePath === "." ? n : `${currentFilePath}/${n}`);
         window.open(`${base}/download?paths=${encodeURIComponent(paths.join(","))}`, "_blank");
      }
   };

   const handleExecuteMoveOrCopy = async (
      action: "cut" | "copy",
      sourceRelPaths: string[],
      destDir: string,
      strategy: "fail" | "overwrite" | "rename_new" = "fail"
   ) => {
      const base = getFileApiBase();
      const endpoint = action === "cut" ? `${base}/move` : `${base}/copy`;
      try {
         const res = await fetch(endpoint, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
               source_paths: sourceRelPaths,
               destination_dir: destDir,
               collision_strategy: strategy
            })
         });

         if (res.status === 409) {
            const data = await res.json().catch(() => ({ detail: "Conflict detected" }));
            setFileConflictModal({
               title: "File Conflict",
               message: `One or more files already exist in destination:\n${data.detail}`,
               conflicts: sourceRelPaths,
               onResolve: async (resolvedStrategy) => {
                  setFileConflictModal(null);
                  if (resolvedStrategy === "cancel") return;
                  await handleExecuteMoveOrCopy(action, sourceRelPaths, destDir, resolvedStrategy);
               }
            });
            return;
         }

         if (!res.ok) {
            const err = await res.json().catch(() => ({ detail: "Operation failed" }));
            throw new Error(err.detail || "Operation failed");
         }

         if (action === "cut") {
            setFileClipboard(null);
         }
         setSelectedFileNames([]);
         await refreshFiles();
      } catch (err: any) {
         await showAlert(err.message, `${action === "cut" ? "Move" : "Copy"} Error`);
      }
   };

   const handlePasteClipboard = async () => {
      if (!fileClipboard || fileClipboard.files.length === 0) return;
      const sourcePaths = fileClipboard.files.map(f =>
         fileClipboard.sourceDir === "." ? f : `${fileClipboard.sourceDir}/${f}`
      );
      await handleExecuteMoveOrCopy(fileClipboard.action, sourcePaths, currentFilePath, "fail");
   };

   const handleUploadFileList = async (files: FileList | File[], targetFolder: string = currentFilePath) => {
      if (!files || files.length === 0) return;
      const base = getFileApiBase();
      const formData = new FormData();
      formData.append("path", targetFolder);
      formData.append("collision_strategy", "overwrite");
      for (let i = 0; i < files.length; i++) {
         formData.append("files", files[i]);
      }
      const listBefore = latestFileListRef.current;
      try {
         setIsFilesLoading(true);
         const res = await fetch(`${base}/upload`, {
            method: "POST",
            body: formData
         });
         if (!res.ok) {
            const err = await res.json().catch(() => ({ detail: "Upload failed" }));
            throw new Error(err.detail || "Upload failed");
         }
         await refreshFiles();
      } catch (err: any) {
         await showAlert(err.message, "Upload Error");
      } finally {
         // A list asked for since then is still loading, or has already said it's done
         if (latestFileListRef.current === listBefore) setIsFilesLoading(false);
      }
   };

   useEffect(() => {
      const handleGlobalClick = () => {
         setFileContextMenu(null);
         setModContextMenu(null);
      };
      window.addEventListener('click', handleGlobalClick);
      return () => window.removeEventListener('click', handleGlobalClick);
   }, []);

   useEffect(() => {
      const handleKeyDown = (e: KeyboardEvent) => {
         const tag = (e.target as HTMLElement)?.tagName?.toLowerCase();
         if (tag === 'input' || tag === 'textarea' || tag === 'select') {
            if (e.key === 'Escape') {
               setInlineEditing(null);
               setFileContextMenu(null);
            }
            return;
         }

         if (editTab !== "files") return;

         if (e.key === 'Escape') {
            setFileContextMenu(null);
            setInlineEditing(null);
         } else if (e.key === 'Delete') {
            if (selectedFileNames.length > 0) {
               e.preventDefault();
               handleDeleteFilesOrFolders(selectedFileNames);
            }
         } else if (e.key === 'F2') {
            if (selectedFileNames.length === 1) {
               e.preventDefault();
               setInlineEditing({ type: 'rename', targetName: selectedFileNames[0], value: selectedFileNames[0] });
            }
         } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'c') {
            if (selectedFileNames.length > 0) {
               e.preventDefault();
               setFileClipboard({ action: 'copy', files: [...selectedFileNames], sourceDir: currentFilePath, instanceId: isGlobalBrowser ? null : selectedId });
            }
         } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'x') {
            if (selectedFileNames.length > 0) {
               e.preventDefault();
               setFileClipboard({ action: 'cut', files: [...selectedFileNames], sourceDir: currentFilePath, instanceId: isGlobalBrowser ? null : selectedId });
            }
         } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'v') {
            if (fileClipboard && fileClipboard.files.length > 0) {
               e.preventDefault();
               handlePasteClipboard();
            }
         } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'a') {
            if (fileList.length > 0) {
               e.preventDefault();
               setSelectedFileNames(fileList.map(f => f.name));
            }
         }
      };

      window.addEventListener('keydown', handleKeyDown);
      return () => window.removeEventListener('keydown', handleKeyDown);
   }, [editTab, selectedFileNames, fileClipboard, fileList, currentFilePath, isGlobalBrowser, selectedId]);

   // Modpack instances run as TYPE=MODRINTH; mod searches need the pack's underlying loader instead
   const getInstanceModLoader = (env: Record<string, string>) =>
      env["TYPE"] === "MODRINTH" ? (env["ISOPOD_MODPACK_LOADER"] || "") : (env["TYPE"] || "");

   const modSearchKey = JSON.stringify([selectedId, modSearchQuery, modSearchProvider, modSearchVersion, modSearchLoader]);
   const handleModSearch = async () => {
      window.clearTimeout(modSearchTimerRef.current);
      const searchId = ++latestModSearchRef.current;
      setIsModSearching(true);
      setModSearchFailed(false);
      try {
         const res = await fetch(`/api/mods/search/${modSearchProvider}?q=${encodeURIComponent(modSearchQuery)}&mc_version=${encodeURIComponent(modSearchVersion)}&loader=${encodeURIComponent(modSearchLoader)}`);
         if (!res.ok) throw await responseError(res, `Server returned ${res.status}`);
         const data = await res.json();
         if (searchId !== latestModSearchRef.current) return;
         setModSearchResults(data);
         modResultsForRef.current = modSearchKey;
         if (Array.isArray(data)) {
            setModMetaCache(prev => {
               const updated = { ...prev };
               for (const item of data) {
                  if (item.id) {
                     updated[item.id.toLowerCase()] = {
                        name: item.name,
                        icon_url: item.icon_url,
                        latest_version: item.latest_version
                     };
                  }
               }
               return updated;
            });
         }
      } catch (e: any) {
         console.error("Mod search failed", e);
         if (searchId !== latestModSearchRef.current) return;
         // The mods on screen are for what was searched before, and may not fit the filters now
         setModSearchResults([]);
         modResultsForRef.current = "";
         setModSearchFailed(true);
         await showCurseForgeError("Search Error: " + e.message, "Search Failed");
      } finally {
         if (searchId === latestModSearchRef.current) setIsModSearching(false);
      }
   };

   const fetchInstalledModsMeta = async () => {
      if (!configFor) return;
      const mIdsEnv = config.environment["MODRINTH_PROJECTS"] || "";
      const modrinthModpack = config.environment["MODRINTH_MODPACK"] || "";
      const request = ++latestModsMetaRef.current;

      if (!mIdsEnv && !modrinthModpack) {
         setIsMetaLoading(false);
         setInstalledModsMeta([]);
         return;
      }

      setIsMetaLoading(true);
      try {
         const res = await fetch(`/api/mods/metadata?modrinth_ids=${mIdsEnv}&modrinth_modpack=${modrinthModpack}`);
         const data = await res.json();
         // Auto-normalize Modrinth IDs (resolve UUIDs to slugs)
         if (Array.isArray(data)) applySavedEnv(configFor, env => withKnownIds(env, "MODRINTH_PROJECTS", data));
         if (request !== latestModsMetaRef.current) return;
         setInstalledModsMeta(data);
         if (Array.isArray(data)) {
            setModMetaCache(prev => {
               const updated = { ...prev };
               for (const item of data) {
                  if (item.id) {
                     updated[item.id.toLowerCase()] = {
                        name: item.name,
                        icon_url: item.icon_url,
                        latest_version: item.latest_version
                     };
                  }
               }
               return updated;
            });
         }
      } catch (e) {
         console.error("Failed to fetch mod metadata", e);
      } finally {
         if (request === latestModsMetaRef.current) setIsMetaLoading(false);
      }
   };

   const fetchInstanceMods = async (instId?: string, forceReset = false) => {
      const id = instId || selectedId;
      if (!id || selectedIdRef.current !== id) return;
      const deleted = deletionsOf(id);
      setIsInstanceModsLoading(true);
      try {
         const res = await fetch(`/api/instances/${id}/mods`);
         if (res.ok) {
            const data: InstanceModItem[] = await res.json();
            if (selectedIdRef.current !== id || deletionsOf(id) !== deleted) return;
            setInstanceMods(prev => {
               if (forceReset) return data;
               const pending = prev.filter(m => m.source === "pending");
               if (pending.length === 0) return data;
               const dataIds = new Set(data.map(m => m.id.toLowerCase()));
               const remainingPending = pending.filter(p => !dataIds.has(p.id.toLowerCase()));
               return [...remainingPending, ...data];
            });
         }
      } catch (e) {
         console.error("Failed to fetch instance mods", e);
      } finally {
         if (selectedIdRef.current === id) setIsInstanceModsLoading(false);
      }
   };

   const handleCheckUpdatesAndSyncMods = async () => {
      if (!selectedId) return;
      setIsInstanceModsLoading(true);
      try {
         const res = await fetch(`/api/instances/${selectedId}/mods/sync`, { method: "POST" });
         if (!res.ok) throw await responseError(res, "Failed to sync mods");
         const data = await res.json();
         await fetchInstanceMods(selectedId);
         const downloaded: string[] = data.downloaded || [];
         const failed = failedDownloads(data);
         const lines = [];
         if (downloaded.length) lines.push(`Downloaded ${downloaded.length} missing mod${downloaded.length === 1 ? "" : "s"}: ${downloaded.join(", ")}.`);
         if (failed) lines.push(failed);
         await showAlert(lines.length ? lines.join("\n") : "All configured mods are already installed.", failed ? "Mod Sync Incomplete" : "Mod Sync");
      } catch (e) {
         console.error("Error syncing mods", e);
         await showAlert(`Could not check mods: ${errorMessage(e)}`, "Mod Sync Failed");
      } finally {
         if (selectedIdRef.current === selectedId) setIsInstanceModsLoading(false);
      }
   };

   const loaderVersionKey = (type?: string) => LOADER_VERSION_ENV[(type || "").toUpperCase()] || "LOADER_VERSION";
   const isPluginServer = PLUGIN_SERVER_TYPES.includes((config.environment?.["TYPE"] || "").toUpperCase());
   // Only jars on disk are installed; configured, modpack and in-flight mods download on start
   const installedModCount = instanceMods.filter(m => m.source === "file").length;
   const pendingModCount = instanceMods.length - installedModCount;
   // Bedrock servers have no mods, resource pack bundling, or Java player management, and name some world settings differently
   const editingBedrock = isBedrockType(config.environment?.["TYPE"]);
   const autoPauseOn = (config.environment?.["ENABLE_AUTOPAUSE"] || "").toLowerCase() === "true";
   const autoPauseMinutes = Math.max(1, Math.round(Number(config.environment?.["AUTOPAUSE_TIMEOUT_EST"] || AUTO_PAUSE_DEFAULT_MINUTES * 60) / 60));
   const worldEnv = editingBedrock ? { seed: "LEVEL_SEED" } : { seed: "SEED" };

   const splitEnvList = (value?: string) => (value || "").split(',').map(s => s.trim()).filter(Boolean);

   // Moves each mod's id between its provider's enabled and disabled lists (e.g. MODRINTH_PROJECTS and MODRINTH_DISABLED).
   // A mod not already listed is added only when it came from that provider.
   const moveModsInEnv = (env: Record<string, string>, mods: InstanceModItem[], targetEnabled: boolean) => {
      let next = env;
      for (const [provider, keys] of Object.entries(MOD_ENV_KEYS)) {
         let enList = splitEnvList(next[keys.enabled]);
         let disList = splitEnvList(next[keys.disabled]);
         let changed = false;
         for (const mod of mods) {
            const targetId = mod.id.toLowerCase();
            const matched = enList.find(x => envModId(x).toLowerCase() === targetId)
               || disList.find(x => envModId(x).toLowerCase() === targetId)
               || (mod.provider === provider ? mod.id : null);
            if (!matched) continue;
            enList = enList.filter(x => envModId(x).toLowerCase() !== targetId);
            disList = disList.filter(x => envModId(x).toLowerCase() !== targetId);
            (targetEnabled ? enList : disList).push(matched);
            changed = true;
         }
         if (changed) next = { ...next, [keys.enabled]: enList.join(','), [keys.disabled]: disList.join(',') };
      }
      return next;
   };

   const removeModsFromEnv = (env: Record<string, string>, mods: InstanceModItem[]) => {
      const targets = new Set(mods.flatMap(m => [m.id.toLowerCase(), m.filename.toLowerCase()]));
      const next = { ...env };
      for (const keys of Object.values(MOD_ENV_KEYS)) {
         for (const key of [keys.enabled, keys.disabled]) {
            if (next[key]) {
               next[key] = splitEnvList(next[key]).filter(x => !targets.has(envModId(x).toLowerCase())).join(',');
            }
         }
      }
      return next;
   };

   const toggleMods = async (mods: InstanceModItem[], targetEnabled: boolean) => {
      if (!selectedId || mods.length === 0) return;

      // Optimistic UI update
      const filenames = new Set(mods.map(m => m.filename));
      const ids = new Set(mods.map(m => m.id));
      setInstanceMods(prev => prev.map(m => {
         if (filenames.has(m.filename) || ids.has(m.id)) {
            return {
               ...m,
               enabled: targetEnabled,
               filename: targetEnabled
                  ? m.filename.replace(/\.disabled$/, '')
                  : (m.filename.endsWith('.disabled') ? m.filename : `${m.filename}.disabled`)
            };
         }
         return m;
      }));

      // Mods still installing have nothing on disk to toggle yet
      const installed = mods.filter(m => m.source !== "pending");
      if (installed.length === 0) return;

      // Sequential: each request rewrites the instance's compose file
      const toggled: InstanceModItem[] = [];
      const failed: string[] = [];
      for (const mod of installed) {
         try {
            const res = await fetch(`/api/instances/${selectedId}/mods/toggle`, {
               method: "POST",
               headers: { "Content-Type": "application/json" },
               body: JSON.stringify({
                  filename: mod.filename,
                  mod_id: mod.id,
                  enabled: targetEnabled
               })
            });
            if (!res.ok) throw new Error("Failed to toggle mod");
            toggled.push(mod);
         } catch (e) {
            console.error("Error toggling mod", e);
            failed.push(mod.name);
         }
      }

      if (toggled.length > 0) {
         applySavedEnv(selectedId, env => moveModsInEnv(env, toggled, targetEnabled));
      }

      fetchInstanceMods(selectedId);
      if (failed.length > 0) {
         await showAlert(`Failed to ${targetEnabled ? "enable" : "disable"}: ${failed.join(", ")}`, "Error");
      }
   };

   const deleteMods = async (mods: InstanceModItem[]) => {
      if (!selectedId || mods.length === 0) return;
      const confirmed = mods.length === 1
         ? await showConfirm(`Are you sure you want to remove "${mods[0].name}"? This will delete the mod file.`, "Remove Mod")
         : await showConfirm(`Are you sure you want to remove ${mods.length} mods? This will delete their mod files.`, "Remove Mods");
      if (!confirmed) return;

      const removed: InstanceModItem[] = [];
      const failed: string[] = [];
      // Sequential: each request rewrites the instance's compose file
      for (const mod of mods.filter(m => m.source !== "pending")) {
         try {
            const res = await fetch(`/api/instances/${selectedId}/mods/delete`, {
               method: "POST",
               headers: { "Content-Type": "application/json" },
               body: JSON.stringify({
                  filename: mod.filename,
                  mod_id: mod.id
               })
            });
            if (!res.ok) throw new Error("Failed to delete mod");
            removed.push(mod);
         } catch (e) {
            console.error("Error deleting mod", e);
            failed.push(mod.name);
         }
      }

      if (removed.length > 0) {
         const filenames = new Set(removed.map(m => m.filename));
         const ids = new Set(removed.map(m => m.id));
         if (selectedIdRef.current === selectedId) setInstanceMods(prev => prev.filter(m => !filenames.has(m.filename) && !ids.has(m.id)));
         const removedKeys = new Set(removed.map(modKey));
         setSelectedModKeys(prev => prev.filter(k => !removedKeys.has(k)));
         applySavedEnv(selectedId, env => removeModsFromEnv(env, removed));
         fetchInstanceMods(selectedId);
      }
      if (failed.length > 0) {
         await showAlert(`Failed to remove: ${failed.join(", ")}`, "Error");
      }
   };

   const handleModUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
      if (!selectedId || !e.target.files || e.target.files.length === 0) return;
      const file = e.target.files[0];
      const formData = new FormData();
      formData.append("file", file);

      try {
         const res = await fetch(`/api/instances/${selectedId}/mods/upload`, {
            method: "POST",
            body: formData
         });
         if (!res.ok) {
            const errData = await res.json().catch(() => ({}));
            throw new Error(errData.detail || "Upload failed");
         }
         await fetchInstanceMods(selectedId);
         await showAlert(`Mod "${file.name}" uploaded successfully!`, "Mod Added");
      } catch (e: any) {
         console.error("Upload error", e);
         await showAlert("Failed to upload mod: " + e.message, "Upload Error");
      } finally {
         if (modFileInputRef.current) {
            modFileInputRef.current.value = "";
         }
      }
   };

   const exportModsList = () => {
      if (instanceMods.length === 0) {
         showAlert("No mods installed to export.", "Export List");
         return;
      }
      const text = instanceMods
         .map(m => `${m.name} (${m.version || 'unknown'}) [${m.enabled ? 'Enabled' : 'Disabled'}]`)
         .join('\n');
      navigator.clipboard.writeText(text);
      showAlert(`Copied list of ${instanceMods.length} mods to clipboard!`, "Export List");
   };

   const filteredInstanceMods = useMemo(() => {
      if (!modFilterQuery.trim()) return instanceMods;
      const q = modFilterQuery.toLowerCase();
      return instanceMods.filter(m =>
         m.name.toLowerCase().includes(q) ||
         m.id.toLowerCase().includes(q) ||
         m.filename.toLowerCase().includes(q) ||
         (m.version && m.version.toLowerCase().includes(q))
      );
   }, [instanceMods, modFilterQuery]);

   // Only visible mods count as selected, so batch actions never touch mods hidden by the search filter
   const selectedMods = useMemo(() => {
      const keys = new Set(selectedModKeys);
      return filteredInstanceMods.filter(m => keys.has(modKey(m)));
   }, [filteredInstanceMods, selectedModKeys]);
   const selectedMod = selectedMods.length === 1 ? selectedMods[0] : null;
   const selectedEnabledMods = selectedMods.filter(m => m.enabled);
   const selectedDisabledMods = selectedMods.filter(m => !m.enabled);
   const selectedModHomepage = resolveModHomepageUrl(selectedMod);

   const clearModSelection = () => {
      setSelectedModKeys([]);
      setModSelectionAnchor(null);
   };

   const handleModRowClick = (e: React.MouseEvent, mod: InstanceModItem) => {
      const key = modKey(mod);
      const additive = e.ctrlKey || e.metaKey;
      if (e.shiftKey && modSelectionAnchor) {
         const keys = filteredInstanceMods.map(modKey);
         const anchorIdx = keys.indexOf(modSelectionAnchor);
         if (anchorIdx !== -1) {
            const idx = keys.indexOf(key);
            const range = keys.slice(Math.min(anchorIdx, idx), Math.max(anchorIdx, idx) + 1);
            setSelectedModKeys(prev => additive ? Array.from(new Set([...prev, ...range])) : range);
            return;
         }
      }
      if (additive) {
         setSelectedModKeys(prev => prev.includes(key) ? prev.filter(k => k !== key) : [...prev, key]);
      } else {
         setSelectedModKeys([key]);
      }
      setModSelectionAnchor(key);
   };

   const handleModRowContextMenu = (e: React.MouseEvent, mod: InstanceModItem) => {
      e.preventDefault();
      const key = modKey(mod);
      if (!selectedModKeys.includes(key)) {
         setSelectedModKeys([key]);
         setModSelectionAnchor(key);
      }
      setModContextMenu({ x: e.clientX, y: e.clientY });
   };

   useEffect(() => {
      clearModSelection();
   }, [selectedId]);

   useEffect(() => {
      if (!editorOpen || editTab !== "mods" || editingBedrock || modListView !== "list" || dialog) return;
      const handleKeyDown = (e: KeyboardEvent) => {
         const tag = (e.target as HTMLElement)?.tagName?.toLowerCase();
         if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
         if (e.key === 'Escape') {
            clearModSelection();
         } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'a') {
            e.preventDefault();
            setSelectedModKeys(filteredInstanceMods.map(modKey));
         } else if (e.key === 'Delete' && selectedMods.length > 0) {
            e.preventDefault();
            deleteMods(selectedMods);
         }
      };
      window.addEventListener('keydown', handleKeyDown);
      return () => window.removeEventListener('keydown', handleKeyDown);
   }, [editorOpen, editTab, modListView, dialog, filteredInstanceMods, selectedMods]);

   const handleResourcePackSearch = async (query: string, provider: string) => {
      const request = ++latestResourcePackSearchRef.current;
      setIsResourcePackSearching(true);
      setResourcePackSearchError("");
      try {
         const mc_version = config?.environment ? (config.environment["VERSION"] || "") : "";
         const res = await fetch(`/api/mods/search/${provider}?q=${encodeURIComponent(query)}&class_type=resourcepack&mc_version=${mc_version}`);
         if (!res.ok) throw await responseError(res, `Server returned ${res.status}`);
         const data = await res.json();
         if (request === latestResourcePackSearchRef.current) setResourcePackResults(Array.isArray(data) ? data : []);
      } catch (e: any) {
         console.error("Resource pack search failed", e);
         if (request !== latestResourcePackSearchRef.current) return;
         setResourcePackResults([]);
         setResourcePackSearchError(errorMessage(e));
      } finally {
         if (request === latestResourcePackSearchRef.current) setIsResourcePackSearching(false);
      }
   };

   const fetchInstalledResourcePacksMeta = async () => {
      if (!configFor) return;
      const mIdsEnv = config.environment["RESOURCE_PACKS_MODRINTH"] || "";
      const cIdsEnv = config.environment["RESOURCE_PACKS_CF"] || "";
      const request = ++latestResourcePacksMetaRef.current;
      if (!mIdsEnv && !cIdsEnv) {
         setIsResourcePackMetaLoading(false);
         setInstalledResourcePacksMeta([]);
         return;
      }

      setIsResourcePackMetaLoading(true);
      try {
         const res = await fetch(`/api/mods/metadata?modrinth_ids=${mIdsEnv}&cf_ids=${cIdsEnv}`);
         const data = await res.json();
         if (Array.isArray(data)) applySavedEnv(configFor, env => withKnownIds(env, "RESOURCE_PACKS_MODRINTH", data));
         if (request !== latestResourcePacksMetaRef.current) return;
         setInstalledResourcePacksMeta(data);
      } catch (e) {
         console.error("Failed to fetch resource pack metadata", e);
      } finally {
         if (request === latestResourcePacksMetaRef.current) setIsResourcePackMetaLoading(false);
      }
   };

   const checkSystemUpdates = async (force: boolean = false) => {
      setIsCheckingUpdates(true);
      try {
         const res = await fetch(`/api/system/check-updates?force=${force}`);
         const data = await res.json();
         setUpdateInfo(data);
      } catch (e) {
         console.error("Failed to check for updates", e);
      } finally {
         setIsCheckingUpdates(false);
      }
   };

   const handleSendCommand = async (id: string, cmd: string) => {
      if (!cmd.trim()) return;
      setIsExecuting(true);

      // Add to history if not duplicate of last
      setCommandHistory(prev => {
         if (prev[prev.length - 1] === cmd) return prev;
         return [...prev, cmd];
      });
      setHistoryIndex(-1);
      setCommandDraft("");

      const appendToConsole = (content: string) => {
         const lines = (serverLogs[id] || "").split('\n').filter(Boolean);
         const lastLine = lines[lines.length - 1] || "";
         setManualLogs(prev => ({
            ...prev,
            [id]: [...(prev[id] || []), { anchor: lastLine, content }]
         }));
      };

      try {
         const res = await fetch(`/api/instances/${id}/command`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ command: cmd })
         });
         if (!res.ok) throw await responseError(res, "Failed to send command");
         const data = await res.json();
         const output = (data.output || "").trim();

         if (data.success === false) {
            // Keep the command in the box so it can be retried
            appendToConsole(`\n> ${cmd}\n${output ? output + "\n" : ""}[Isopod] Command failed.`);
            return;
         }
         appendToConsole(`\n> ${cmd}\n${output}`);
         setConsoleCommand("");
      } catch (e) {
         console.error("Failed to send command", e);
         appendToConsole(`\n> ${cmd}\n[Isopod] Command failed: ${errorMessage(e)}`);
      } finally {
         setIsExecuting(false);
      }
   };

   const performSystemUpdate = async () => {
      const confirmed = await showConfirm("This downloads the latest release and restarts Isopod. Servers on host Docker stay online. With Docker-in-Docker, running servers save and stop first, and servers set to restart come back afterwards. Proceed?", "Update Isopod");
      if (!confirmed) return;

      setIsSettingsModalOpen(false);
      setIsUpdatingSystem(true);
      setUpdateProgressState({
         stage: "initiating",
         progress: 15,
         message: "Downloading and checking the update..."
      });

      try {
         const res = await fetch("/api/system/update", { method: "POST" });
         if (!res.ok) {
            const errData = await res.json().catch(() => ({ detail: "Failed to trigger update" }));
            throw new Error(errData.detail || "Failed to trigger update");
         }

         setUpdateProgressState({
            stage: "rebuilding",
            progress: 35,
            message: "Pulling latest changes and rebuilding container..."
         });

         // Record update flag in localStorage so when page reloads, it checks version & shows success toast
         localStorage.setItem("isopod_just_updated", "true");
         localStorage.setItem("isopod_target_version", updateInfo?.latest_version || "");

         // Begin active polling
         let attempts = 0;
         const maxAttempts = 240; // 240 * 1.5s = 6 minutes, since running servers save and stop first

         // Progress animation incrementer
         const progressInterval = setInterval(() => {
            setUpdateProgressState(prev => {
               if (!prev || prev.stage === "success" || prev.stage === "error") return prev;
               const nextProgress = Math.min(prev.progress + 1, 85);
               return { ...prev, progress: nextProgress };
            });
         }, 1000);

         // Wait 3 seconds to give the backend time to initiate shutdown/rebuild
         await new Promise(r => setTimeout(r, 3000));
         setUpdateProgressState(prev => prev ? {
            ...prev,
            stage: "waiting_reconnect",
            progress: 55,
            message: "Container restarting. Waiting for application to come back online..."
         } : null);

         const pollInterval = setInterval(async () => {
            attempts++;
            try {
               const controller = new AbortController();
               const timeoutId = setTimeout(() => controller.abort(), 2000);
               const pingRes = await fetch("/api/system/info", { signal: controller.signal });
               clearTimeout(timeoutId);

               if (pingRes.ok) {
                  const info = await pingRes.json();
                  const targetVer = updateInfo?.latest_version;
                  const isTarget = Boolean(targetVer && info.version === targetVer);
                  if (isTarget) {
                     clearInterval(pollInterval);
                     clearInterval(progressInterval);

                     setUpdateProgressState({
                        stage: "success",
                        progress: 100,
                        message: `Update complete! Running ${info.version || 'latest version'}. Refreshing...`
                     });

                     setTimeout(() => {
                        window.location.reload();
                     }, 1500);
                     return;
                  }
               }
            } catch (err) {
               setUpdateProgressState(prev => prev ? {
                  ...prev,
                  progress: Math.max(prev.progress, 70),
                  message: "Rebuilding and starting updated container..."
               } : null);
            }

            if (attempts >= maxAttempts) {
               clearInterval(pollInterval);
               clearInterval(progressInterval);
               setUpdateProgressState(prev => prev ? {
                  ...prev,
                  stage: "error",
                  progress: 85,
                  message: `Isopod didn't come back on ${updateInfo?.latest_version || "the new version"}.`,
                  errorDetails: "The container may still be compiling or starting. You can manually reload the page or check your docker logs."
               } : null);
            }
         }, 1500);

      } catch (e: any) {
         setUpdateProgressState({
            stage: "error",
            progress: 0,
            message: "Failed to initiate update",
            errorDetails: e.message || "Could not connect to the update service."
         });
         setIsUpdatingSystem(false);
      }
   };

   const cacheModMeta = (res: ModSearchHit) => {
      const meta = {
         name: res.name || res.id,
         icon_url: res.icon_url || undefined,
         latest_version: res.latest_version || "-"
      };
      setModMetaCache(prev => ({
         ...prev,
         [res.id.toLowerCase()]: meta,
         [(res.name || res.id).toLowerCase()]: meta
      }));
   };

   // A row shown while a mod from search downloads
   const installingModItem = (id: string, res: ModSearchHit, provider: ModProvider): InstanceModItem => {
      const isMain = id === res.id;
      return {
         filename: `${id}.jar`,
         id,
         name: isMain ? (res.name || id) : (modMetaCache[id.toLowerCase()]?.name || id),
         version: isMain ? (res.latest_version || "-") : "-",
         enabled: true,
         size: 0,
         modified: Date.now() / 1000,
         modified_str: "Installing...",
         icon_url: isMain ? (res.icon_url || null) : null,
         summary: isMain ? (res.summary || null) : null,
         url: isMain ? (res.url || (provider === 'modrinth' ? `https://modrinth.com/mod/${id}` : null)) : null,
         provider,
         source: "pending"
      };
   };

   // Adds mods to the instance's saved config and downloads them now. Other unsaved edits stay unsaved.
   const installModsNow = async (ids: string[], res: ModSearchHit, provider: ModProvider, deleted = deletionsOf(selectedId)) => {
      if (!selectedId || !configLoaded) return;
      const id = selectedId;
      if (deletionsOf(id) !== deleted) return;
      const wanted = new Set(ids.map(x => x.toLowerCase()));
      const keys = MOD_ENV_KEYS[provider];
      const addIds = (env: Record<string, string>) => {
         const enabled = splitEnvList(env[keys.enabled]);
         const listed = new Set(enabled.map(x => envModId(x).toLowerCase()));
         const next: Record<string, string> = { ...env, [keys.enabled]: [...enabled, ...ids.filter(x => !listed.has(x.toLowerCase()))].join(',') };
         if (next[keys.disabled]) {
            next[keys.disabled] = splitEnvList(next[keys.disabled]).filter(x => !wanted.has(envModId(x).toLowerCase())).join(',');
         }
         return next;
      };

      // Looking up dependencies can take a while, and another server can be open by now
      if (selectedIdRef.current === id) setInstanceMods(prev => {
         const existing = new Set(prev.map(m => m.id.toLowerCase()));
         const rows = ids.filter(x => !existing.has(x.toLowerCase())).map(x => installingModItem(x, res, provider));
         return [...rows, ...prev];
      });
      try {
         let saved;
         if (configForRef.current === id) saved = JSON.parse(originalConfigRef.current);
         else {
            const res = await fetch(`/api/instances/${id}/config`);
            if (!res.ok) throw await responseError(res, "Failed to load the server's settings");
            saved = await res.json();
         }
         if (deletionsOf(id) !== deleted) return;
         const putRes = await fetch(`/api/instances/${id}/config`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ...saved, environment: addIds(saved.environment || {}) })
         });
         if (!putRes.ok) throw await responseError(putRes, "Failed to install mod");
         const data = await putRes.json().catch(() => ({}));
         applySavedEnv(id, addIds);
         fetchStatus(id);
         const failed = failedDownloads(data);
         if (failed) await showAlert(`Added to the server.\n${failed}`, "Mod Download Incomplete");
      } catch (e) {
         console.error("Error installing mod", e);
         await showAlert(`Could not install ${res.name || res.id}: ${errorMessage(e)}`, "Install Failed");
      } finally {
         await fetchInstanceMods(id, true);
      }
   };

   const handleAddMod = (res: any, provider: ModProvider = "modrinth") => {
      cacheModMeta(res);
      return installModsNow([res.id], res, provider);
   };

   const addWithDependencies = async (res: any, provider: ModProvider = "modrinth") => {
      const deleted = deletionsOf(selectedId);
      cacheModMeta(res);
      let toAdd = [res.id];
      try {
         // CurseForge dependencies depend on which file fits the server, so send its version and loader
         const params = new URLSearchParams({
            provider,
            project_id: res.id,
            mc_version: config.environment?.["VERSION"] || "",
            loader: getInstanceModLoader(config.environment || {}),
         });
         const depRes = await fetch(`/api/mods/dependencies?${params}`);
         if (!depRes.ok) throw await responseError(depRes, "Failed to fetch dependencies");
         const depIds: string[] = await depRes.json();
         toAdd = [...new Set([res.id, ...depIds])];
      } catch (e) {
         console.error("Failed to fetch dependencies", e);
         const install = await showConfirm(`Couldn't look up what ${res.name || res.id} needs: ${errorMessage(e)}\n\nInstall it without its dependencies?`, "Dependencies Unavailable");
         if (!install) return;
      }
      return installModsNow(toAdd, res, provider, deleted);
   };

   const countUnsavedChanges = () => {
      let count = countUserChanges();
      if (!configLoaded) return count;
      try {
         const saved = JSON.parse(originalConfig);
         if ((saved.image || "") !== (config.image || "")) count++;
         if (saved.port !== config.port) count++;
         if ((saved.restart_policy || "") !== (config.restart_policy || "")) count++;
         const before: Record<string, string> = saved.environment || {};
         const after: Record<string, string> = config.environment || {};
         for (const key of new Set([...Object.keys(before), ...Object.keys(after)])) {
            if ((before[key] ?? "") !== (after[key] ?? "")) count++;
         }
      } catch (e) {
         console.error("Failed to compare config", e);
      }
      return count;
   };

   const discardChanges = () => {
      setSavedUsers(null);
      if (configChanged) setConfig(JSON.parse(originalConfig));
   };

   const closeEditModal = async () => {
      if (isGlobalBrowser) {
         // Nothing to save there. Changes made in Console view stay.
         setIsGlobalBrowser(false);
         setEditTab("logs");
         setIsEditModalOpen(false);
         return;
      }
      const unsaved = countUnsavedChanges();
      if (unsaved > 0) {
         const discard = await showConfirm(
            `Discard ${unsaved} unsaved change${unsaved === 1 ? "" : "s"}?`,
            "Unsaved Changes",
            { confirmLabel: "Discard", cancelLabel: "Keep editing" },
         );
         if (!discard) return;
      }
      discardChanges();
      versionUpdateFor.current = null;
      setInstanceMods([]);
      if (selectedId) {
         fetchInstanceMods(selectedId, true);
      }
      setModListView("list");
      setIsEditModalOpen(false);
   };

   // Escape closes whatever is on top. The Files and Mods tabs use Escape for their own
   // menus, renames and selections first; Edit still asks before dropping unsaved changes.
   useEffect(() => {
      const handleKeyDown = (e: KeyboardEvent) => {
         if (e.key !== 'Escape') return;
         if (tours.active) return; // The tour closes itself and leaves what's under it open
         if (dialog) { dialog.onResult(null); return; }
         if (fileConflictModal || updateProgressState) return;
         if (deleteTarget) { if (!deletingServer.current) setDeleteTarget(null); return; }
         if (contextMenu) { setContextMenu(null); return; }
         if (modContextMenu) { setModContextMenu(null); return; }
         if (isExportModalOpen) { if (!isExporting) closeExport(); return; }
         if (isSettingsModalOpen) { closeSettings(); return; }
         if (isVersionModalOpen) { setIsVersionModalOpen(false); return; }
         if (isEditModalOpen) {
            if (fileContextMenu || inlineEditing || (editTab === "mods" && selectedModKeys.length > 0)) return;
            closeEditModal();
            return;
         }
         if (isAddModalOpen) setIsAddModalOpen(false);
      };
      // Capture runs before the tabs' own Escape handlers, so this sees the state they act on
      window.addEventListener('keydown', handleKeyDown, true);
      return () => window.removeEventListener('keydown', handleKeyDown, true);
   });

   // Closes a window when the click lands on its dimmed backdrop rather than the window itself
   const onBackdrop = (close: () => void) => (e: React.MouseEvent) => {
      if (e.target === e.currentTarget) close();
   };

   // The Logs tab shows either the live console or the latest crash report
   const [logView, setLogView] = useState<"console" | "crash">("console");

   const openEditModal = () => {
      if (!selectedId) return;
      setIsGlobalBrowser(false);
      setIsEditModalOpen(true);
      setEditTab("logs");
      setLogView("console");
      setFollowLatest(true);
      fetchMcVersions();
   };

   const openModpackTab = () => {
      openEditModal();
      setEditTab("modpack");
   };

   // The update already changed docker-compose.yml, so a later Save must not write the old values back
   const handleModpackUpdated = (id: string, result: ModpackUpdateResult) => {
      applySavedEnv(id, env => ({ ...env, ...result.environment }), result.image);
      fetchStatus(id);
      fetchInstanceMods(id, true);
   };

   const openCrashReport = () => {
      openEditModal();
      setLogView("crash");
   };

   const handleDismissCrash = async (id: string) => {
      try {
         const res = await fetch(`/api/instances/${id}/crash`, { method: "DELETE" });
         if (!res.ok) throw await responseError(res, "Failed to dismiss");
      } catch (e) {
         console.error("Dismiss crash failed", e);
         await showAlert(errorMessage(e), "Error");
      } finally {
         fetchStatus(id);
      }
   };

   const openSettings = (tab = "general") => {
      setOriginalGlobalSettings(JSON.stringify(globalSettings));
      setIsSettingsModalOpen(true);
      setSettingsTab(tab);
   };

   // A CurseForge error that a key in Settings would fix offers to open that tab (#178)
   const showCurseForgeError = async (message: string, title: string) => {
      if (!isCurseForgeKeyError(message)) {
         await showAlert(message, title);
         return;
      }
      if (await showConfirm(message, title, { confirmLabel: "Open CurseForge settings", cancelLabel: "Close" })) openSettings("curseforge");
   };

   const fetchGlobalSettings = async () => {
      try {
         const res = await fetch("/api/settings");
         if (res.ok) {
            const data = await res.json();
            setGlobalSettings(data);
            if (data.defaultMemory) setNewMemory(data.defaultMemory);
            if (data.defaultLoader) setSelectedAddLoader(data.defaultLoader.toUpperCase());
            if (data.defaultWhitelistEnabled !== undefined) setModalWhitelistEnabled(data.defaultWhitelistEnabled);
            if (data.defaultWhitelistUsers) setModalWhitelistUsers(data.defaultWhitelistUsers);
            if (data.showSnapshots !== undefined) {
               setVersionFilters(prev => ({ ...prev, Snapshots: !!data.showSnapshots }));
            }
         }
      } catch (e) {
         console.error("Failed to fetch settings", e);
      }
   };

   // Leaving Settings without saving puts back anything changed, such as a previewed theme
   const closeSettings = () => {
      if (isSavingGlobal) {
         // They're being saved, so they stay unless that fails
         closedWhileSaving.current = true;
      } else if (JSON.stringify(globalSettings) !== originalGlobalSettings) {
         setGlobalSettings(JSON.parse(originalGlobalSettings));
      }
      setNewWhitelistUser("");
      setIsSettingsModalOpen(false);
   };

   const handleSaveGlobalSettings = async () => {
      setIsSavingGlobal(true);
      const savedBefore = originalGlobalSettings;
      let updatedSettings = { ...globalSettings };
      if (newWhitelistUser.trim() && !updatedSettings.defaultWhitelistUsers.includes(newWhitelistUser.trim())) {
         updatedSettings.defaultWhitelistUsers = [...updatedSettings.defaultWhitelistUsers, newWhitelistUser.trim()];
         setGlobalSettings(updatedSettings);
         setNewWhitelistUser("");
         setWhitelistPreview(null);
      }
      try {
         const res = await fetch("/api/settings", {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(updatedSettings)
         });
         if (!res.ok) {
            const data = await res.json().catch(() => ({}));
            throw new Error(data.detail || "Failed to save global settings");
         }
         setOriginalGlobalSettings(JSON.stringify(updatedSettings));
         if (updatedSettings.showSnapshots !== undefined) {
            setVersionFilters(prev => ({ ...prev, Snapshots: !!updatedSettings.showSnapshots }));
         }
         if (updatedSettings.defaultMemory) setNewMemory(updatedSettings.defaultMemory);
         if (updatedSettings.defaultLoader) setSelectedAddLoader(updatedSettings.defaultLoader.toUpperCase());
         if (updatedSettings.defaultWhitelistEnabled !== undefined) setModalWhitelistEnabled(updatedSettings.defaultWhitelistEnabled);
         if (updatedSettings.defaultWhitelistUsers) setModalWhitelistUsers(updatedSettings.defaultWhitelistUsers);
      } catch (e) {
         console.error(e);
         if (closedWhileSaving.current) {
            setGlobalSettings(JSON.parse(savedBefore));
            setOriginalGlobalSettings(savedBefore);
         }
         await showAlert((e as Error).message, "Error");
      } finally {
         closedWhileSaving.current = false;
         setIsSavingGlobal(false);
      }
   };

   useEffect(() => {
      const mode = (globalSettings.theme || "Dark").toLowerCase();
      document.documentElement.setAttribute('data-theme', mode === "light" ? "light" : "dark");
   }, [globalSettings.theme]);

   const handleExportSystemLogs = () => {
      const link = document.createElement("a");
      link.href = "/api/system/logs/export";
      link.download = "isopod_application_logs.txt";
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
   };

   useEffect(() => {
      if (followLatest && scrollRef.current) {
         scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
      }
   }, [serverLogs, manualLogs, editTab, logView, followLatest, isVerbose, embeddedEditor]);

   useEffect(() => {
      fetchInstances();
      fetchGroups();
      fetchMcVersions();
      fetchGlobalSettings();

      const justUpdated = localStorage.getItem("isopod_just_updated");
      if (justUpdated) {
         localStorage.removeItem("isopod_just_updated");
         const targetVer = localStorage.getItem("isopod_target_version") || "";
         localStorage.removeItem("isopod_target_version");
         setUpdateSuccessToast(targetVer ? `Successfully updated to ${targetVer}!` : "Successfully updated to the latest version!");
         setTimeout(() => setUpdateSuccessToast(null), 6000);
         checkSystemUpdates(true);
      } else {
         checkSystemUpdates();
      }
   }, []);

   // Refs so the heartbeat below always sees the current state and handlers
   const connectionLostRef = useRef(false);
   connectionLostRef.current = connectionLost;
   const reconnectRef = useRef(() => { });
   reconnectRef.current = () => { fetchInstances(); fetchGroups(); };

   // Heartbeat, independent of auto-refresh: two misses in a row (~10 s) mean the backend is gone
   useEffect(() => {
      let misses = 0;
      const interval = setInterval(async () => {
         let ok = false;
         try {
            ok = (await fetch("/api/health")).ok;
         } catch {
            ok = false;
         }
         if (ok) {
            misses = 0;
            if (connectionLostRef.current) reconnectRef.current();
         } else if (++misses === 2) {
            markConnectionLost();
         }
      }, 5000);
      return () => clearInterval(interval);
   }, []);

   useEffect(() => {
      if (!globalSettings.autoRefresh) return;
      const interval = setInterval(() => {
         instances.forEach((inst: Instance) => fetchStatus(inst.id));
         fetchResourceUsage();
         void fetchDiskSpace();
      }, 5000);
      return () => clearInterval(interval);
   }, [instances, globalSettings.autoRefresh]);

   // Real-time Status & Progress Bar Polling in Editing View
   useEffect(() => {
      if (!editorOpen || !selectedId || isGlobalBrowser) return;
      const id = selectedId;
      fetchStatus(id);

      const status = statuses[id];
      const isTransitioning =
         (status?.is_running && !status?.is_ready) ||
         status?.startup_status === "Stopping..." ||
         status?.startup_status === "Restarting...";

      // Poll faster (1.5s) during state transitions for smooth progress bar updates; 3s otherwise
      const pollRate = isTransitioning ? 1500 : 3000;
      const interval = setInterval(() => {
         fetchStatus(id);
      }, pollRate);

      return () => clearInterval(interval);
   }, [editorOpen, selectedId, isGlobalBrowser, statuses[selectedId || ""]?.is_running, statuses[selectedId || ""]?.is_ready, statuses[selectedId || ""]?.startup_status]);

   // Live console: everything since the container started, then new output as it comes (#210)
   const consoleVisible = editorOpen && !isGlobalBrowser && editTab === "logs" && logView === "console" && !!selectedId;
   useEffect(() => {
      if (!consoleVisible || !selectedId) return;
      const id = selectedId;
      setIsLogsLoading(true);
      const source = new EventSource(`/api/instances/${encodeURIComponent(id)}/console/stream`);
      source.addEventListener("reset", (e) => {
         const run = (e as MessageEvent).data as string;
         const sameRun = consoleRunRef.current[id] === run;
         consoleRunRef.current[id] = run;
         consoleTextRef.current[id] = "";
         setServerLogs(prev => ({ ...prev, [id]: "" }));
         setClearedLogsOffset(prev => ({ ...prev, [id]: 0 }));
         // A reconnect to the same run keeps what commands printed; a new run starts clean
         if (!sameRun) setManualLogs(prev => ({ ...prev, [id]: [] }));
         setCommandsReady(prev => ({ ...prev, [id]: false }));
         setIsLogsLoading(false);
      });
      source.addEventListener("status", (e) => {
         if ((e as MessageEvent).data === "stopped") setCommandsReady(prev => ({ ...prev, [id]: false }));
         setIsLogsLoading(false);
      });
      source.onmessage = (e) => {
         const chunk = e.data as string;
         const { text, dropped } = appendConsole(consoleTextRef.current[id] || "", chunk);
         consoleTextRef.current[id] = text;
         setServerLogs(prev => ({ ...prev, [id]: text }));
         // Lines that fell off the top move Clear's cut-off point back with them
         if (dropped) setClearedLogsOffset(prev => ({ ...prev, [id]: Math.max(0, (prev[id] || 0) - dropped) }));
         if (commandsReadyIn(chunk)) setCommandsReady(prev => ({ ...prev, [id]: true }));
      };
      source.onerror = () => {
         setIsLogsLoading(false);
         // Refused for good. If that's because this login ended, any other call shows the login screen (#327).
         if (source.readyState === EventSource.CLOSED) fetch("/api/instances").catch(() => {});
      };
      return () => source.close();
   }, [consoleVisible, selectedId, consoleStreamKey]);

   // Sync mod search filters and instance mods when config is loaded or tab changed
   useEffect(() => {
      if (editorOpen && configLoaded) {
         fetchInstalledModsMeta();
         fetchInstalledResourcePacksMeta();
         fetchInstanceMods(selectedId);
      }
   }, [editorOpen, configLoaded, config.environment]);

   // Search for what fits the server. Not on every change to it, or adding a result would replace the results.
   const serverVersion = config.environment?.["VERSION"] || "";
   // Modrinth and CurseForge don't know "latest", and hardly any mod lists snapshots
   const searchableVersion = /^latest$/i.test(serverVersion) ? latestRelease?.id || "" : /^snapshot$/i.test(serverVersion) ? "" : serverVersion;
   const searchableLoader = config.environment ? getInstanceModLoader(config.environment) : "";
   useEffect(() => {
      if (!editorOpen || !configLoaded) return;
      setModSearchVersion(searchableVersion);
      setModSearchLoader(searchableLoader);
      setModSearchResults([]);
      modResultsForRef.current = "";
      handleResourcePackSearch(resourcePackQuery, resourcePackProvider);
   }, [editorOpen, configLoaded, selectedId, searchableVersion, searchableLoader]);

   // Only while the mod search is open: a failed search shows a dialog, wherever the user is.
   // Leaving it or changing what to search for drops a search that's still waiting or running.
   const lastModQueryRef = useRef("");
   const modSearchOpen = editorOpen && configLoaded && editTab === "mods" && modListView === "search" && !editingBedrock;
   useEffect(() => {
      const typed = lastModQueryRef.current !== modSearchQuery;
      lastModQueryRef.current = modSearchQuery;
      setModSearchFailed(false);
      if (!modSearchOpen) return;
      if (modResultsForRef.current !== modSearchKey) {
         setIsModSearching(true);
         modSearchTimerRef.current = window.setTimeout(handleModSearch, typed ? 500 : 0);
      }
      return () => {
         window.clearTimeout(modSearchTimerRef.current);
         latestModSearchRef.current++;
         setIsModSearching(false);
      };
   }, [modSearchOpen, modSearchKey, searchableVersion, searchableLoader]);

   useEffect(() => {
      if (editorOpen && selectedId && editTab === "mods" && !editingBedrock) {
         fetchInstanceMods(selectedId);
      }
   }, [editorOpen, selectedId, editTab, editingBedrock]);

   // A Bedrock server hides the Java-only tabs; don't leave one open from another instance
   useEffect(() => {
      if (editingBedrock && BEDROCK_HIDDEN_TABS.includes(editTab)) setEditTab("logs");
   }, [editingBedrock, editTab]);

   // The Server Settings tab shows what server.properties has for settings the server doesn't set (#89)
   useEffect(() => {
      if (!editorOpen || editTab !== "properties" || !selectedId) return;
      let cancelled = false;
      fetch(`/api/instances/${selectedId}/server-properties`)
         .then(res => (res.ok ? res.json() : null))
         .then(data => { if (!cancelled && data) setInstanceProperties({ id: selectedId, fields: data.fields || [], current: data.current || {} }); })
         .catch(() => {});
      return () => { cancelled = true; };
   }, [editorOpen, editTab, selectedId]);

   // Debounced Resource Pack search
   useEffect(() => {
      if (editTab === "resource-pack" && !editingBedrock) {
         const timer = setTimeout(() => {
            if (selectedIdRef.current === selectedId) handleResourcePackSearch(resourcePackQuery, resourcePackProvider);
         }, 500);
         return () => clearTimeout(timer);
      }
   }, [resourcePackQuery, resourcePackProvider, editTab, editingBedrock]);

   // Re-run modpack search when toggle changes
   useEffect(() => {
      if (isAddModalOpen && addTab === "modrinth") {
         handleModpackSearch(searchModpacks, addTab);
      }
   }, [onlyServerSideModpacks]);

   // Verify Minecraft User for Global Whitelist
   useEffect(() => {
      let current = true;
      setWhitelistProblem("");
      setWhitelistPreview(prev => isNamed(prev, newWhitelistUser) ? prev : null);
      const timer = setTimeout(async () => {
         let found: Player | null = null;
         let problem: LookupProblem = "";
         if (newWhitelistUser.trim().length >= 3) {
            setIsVerifyingUser(true);
            try {
               found = await lookupPlayer(newWhitelistUser.trim());
               if (!found) problem = "missing";
            } catch {
               problem = "unverified";
            }
            if (!current) return;
            setIsVerifyingUser(false);
         }
         setWhitelistPreview(found);
         setWhitelistProblem(problem);
         if (found) {
            const p = found;
            setSeenPlayers(prev => {
               if (prev.find(x => x.uuid === p.uuid)) return prev;
               return [...prev, p].slice(-20); // Keep last 20
            });
         }
      }, 600);
      return () => {
         current = false;
         clearTimeout(timer);
         setIsVerifyingUser(false);
      };
   }, [newWhitelistUser]);

   const selectedInstance = instances.find(i => i.id === selectedId);
   const selectedStatus = selectedId ? statuses[selectedId] : null;
   // Commands go over RCON, so they work from the moment it's up; the status poll is the fallback
   const commandsAccepted = !!selectedStatus?.is_running && (!!selectedStatus?.is_ready || !!(selectedId && commandsReady[selectedId]));
   const serverStopping = selectedStatus?.startup_status === "Stopping...";
   const bedrockAddress = selectedStatus?.bedrock_address ?? selectedStatus?.public_ip;
   const serverAddress = isBedrockType(selectedStatus?.type) ? bedrockAddress : selectedStatus?.public_ip;
   // Read when User Management opens; drives the Banned Players list and each row's Ban/Unban button
   const banList = useBans(selectedId ?? undefined);

   // Merge server logs with output from console commands. Each line is tagged
   // so Simplified mode can always keep what the user ran and its response.
   const getMergedLogLines = (id: string) => {
      const base = serverLogs[id] || "";
      const offset = clearedLogsOffset[id] || 0;
      const baseLogs = base.length >= offset ? base.slice(offset) : "";
      const merged = baseLogs.split('\n').map(text => ({ text, fromCommand: false }));
      (manualLogs[id] || []).forEach(entry => {
         if (!entry.content) return;
         const added = entry.content.split('\n').map(text => ({ text, fromCommand: true }));
         let anchorIdx = -1;
         for (let i = merged.length - 1; i >= 0; i--) {
            if (merged[i].text === entry.anchor) { anchorIdx = i; break; }
         }
         if (anchorIdx !== -1) {
            merged.splice(anchorIdx + 1, 0, ...added);
         } else {
            merged.push(...added);
         }
      });
      return merged;
   };

   const logLines = useMemo(
      () => selectedId ? getMergedLogLines(selectedId) : [],
      [selectedId, serverLogs, clearedLogsOffset, manualLogs]
   );
   const logs = logLines.map(l => l.text).join('\n');

   const displayLogLines = useMemo(() => {
      if (!logs) return [];
      if (isVerbose) return logLines.map(l => l.text);
      const allowedPatterns = [
         /ERROR/, /FATAL/, /Exception/,
         /Loading \d+ mods/, / - /, / \-- /,
         /Done \(/,
         /> /,
         /issued (server )?command/i,
         /joined the game/, /left the game/,
         /\[Server thread\/INFO\]: </,
         /Starting minecraft server version/,
         // Boot progress, so Simplified isn't blank while a server starts (#210)
         /^\[init\]/, /RCON running on/, /Server started\./,
         /\[Server thread\/INFO\]: \[(?!Rcon: Stopping)/
      ];
      return logLines
         .filter(({ text, fromCommand }) => {
            if (fromCommand) return true;
            if (text.includes('> ')) return true;
            return allowedPatterns.some(p => p.test(text));
         })
         .map(l => l.text);
   }, [logLines, logs, isVerbose]);

   const matchingLineIndices = useMemo(() => {
      if (!logSearchQuery.trim()) return [];
      const q = logSearchQuery.toLowerCase();
      const indices: number[] = [];
      displayLogLines.forEach((line, idx) => {
         if (line.toLowerCase().includes(q)) {
            indices.push(idx);
         }
      });
      return indices;
   }, [displayLogLines, logSearchQuery]);

   const handleFindNext = () => {
      if (matchingLineIndices.length === 0) return;
      let nextIdx = currentMatchIndex;
      if (lastSearchedQueryRef.current !== logSearchQuery) {
         lastSearchedQueryRef.current = logSearchQuery;
         nextIdx = 0;
      } else {
         nextIdx = (currentMatchIndex + 1) % matchingLineIndices.length;
      }
      setCurrentMatchIndex(nextIdx);
      const targetLineIdx = matchingLineIndices[nextIdx];
      const el = document.getElementById(`log-line-${targetLineIdx}`);
      if (el) {
         el.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }
   };

   useEffect(() => {
      if (!embeddedEditor || !selectedId) return;
      setLogView("console");
      setFollowLatest(true);
   }, [embeddedEditor, selectedId]);
   // However Edit was opened, and whenever another server is selected under it, load that server (#361)
   const editsServer = isEditModalOpen ? !isGlobalBrowser : embeddedEditor;
   useEffect(() => {
      if (!editsServer || !selectedId) return;
      // Changes made in Console view are still there in the Edit window
      const loading = configChanged ? Promise.resolve(config) : fetchConfig(selectedId);
      fetchInstanceMods(selectedId, true);
      loading.then(loaded => {
         const update = isEditModalOpen && versionUpdateFor.current === selectedId;
         if (!update) return;
         versionUpdateFor.current = null;
         if (loaded && latestRelease) handleVersionClick(latestRelease.id, loaded.environment);
      });
   }, [editsServer, isEditModalOpen, selectedId]);
   useEffect(() => {
      if (editsServer && selectedId && editTab === "users") fetchInstanceUsers(selectedId);
   }, [editsServer, selectedId, editTab]);
   useEffect(() => {
      if (embeddedEditor && !EMBEDDED_TABS.includes(editTab)) setEditTab("logs");
   }, [embeddedEditor, editTab]);

   // Leaving a server in Console view drops unsaved Server Settings, so ask first
   const confirmLeaveEmbedded = async () => {
      if (!embeddedEditor) return true;
      const unsaved = countUnsavedChanges();
      if (unsaved === 0) return true;
      const discard = await showConfirm(
         `Discard ${unsaved} unsaved change${unsaved === 1 ? "" : "s"}?`,
         "Unsaved Changes",
         { confirmLabel: "Discard", cancelLabel: "Keep editing" },
      );
      // Or they'd be back when this server is opened again
      if (discard) discardChanges();
      return discard;
   };
   const selectServer = async (id: string | null) => {
      if (id !== selectedId) {
         if (!(await confirmLeaveEmbedded())) return false;
         setSelectedId(id);
      }
      return true;
   };
   selectServerRef.current = selectServer;

   // Tabs that show or change the loaded settings
   const needsConfig = ["version", "loader", "properties", "modpack", "world", "mods", "resource-pack", "config"].includes(editTab);
   const shownTab = needsConfig && !configLoaded ? "" : editTab;

   // In Console view the editor renders into the main page instead of a window
   const placeEditor = (node: React.ReactNode) => (embeddedEditor && editorSlot ? createPortal(node, editorSlot) : node);

   const handleJumpToLatest = () => {
      setFollowLatest(true);
      if (scrollRef.current) {
         scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
      }
   };

   const handleCopyLogs = async () => {
      const textToCopy = displayLogLines.join('\n') || logs;
      if (!textToCopy) return;
      try {
         await navigator.clipboard.writeText(textToCopy);
         setLogCopied(true);
         setTimeout(() => setLogCopied(false), 2000);
      } catch (err) {
         console.error("Failed to copy logs:", err);
      }
   };

   const handleClearLogs = () => {
      if (!selectedId) return;
      const curLen = (serverLogs[selectedId] || "").length;
      setClearedLogsOffset(prev => ({ ...prev, [selectedId]: curLen }));
      setManualLogs(prev => ({ ...prev, [selectedId]: [] }));
   };

   // Fetch loader versions when selection changes (Add and Edit modals)
   useEffect(() => {
      if (isAddModalOpen && selectedAddLoader !== "VANILLA") {
         // Only fetch if we have an actual version ID or 'latest'
         const versionToFetch = selectedAddVersion === "latest" ? "" : selectedAddVersion;
         fetchLoaderVersions(selectedAddLoader, versionToFetch);
      } else if (editorOpen && editTab === "loader" && config.environment) {
         const loader = config.environment["TYPE"];
         const mcVersion = config.environment["VERSION"] || "";
         if (loader && loader !== "VANILLA") {
            fetchLoaderVersions(loader, mcVersion === "latest" ? "" : mcVersion);
         } else {
            setLoaderVersions([]);
         }
      } else {
         setLoaderVersions([]);
      }
   }, [selectedAddLoader, selectedAddVersion, isAddModalOpen, editorOpen, editTab, config.environment?.TYPE, config.environment?.VERSION]);


   const copyToClipboard = (text: string, id?: string) => {
      // Robust copy to clipboard
      const performCopy = () => {
         if (navigator.clipboard && window.isSecureContext) {
            return navigator.clipboard.writeText(text);
         } else {
            // Fallback for non-secure contexts
            const textArea = document.createElement("textarea");
            textArea.value = text;
            textArea.style.position = "fixed";
            textArea.style.left = "-9999px";
            textArea.style.top = "0";
            document.body.appendChild(textArea);
            textArea.focus();
            textArea.select();
            try {
               document.execCommand('copy');
               return Promise.resolve();
            } catch (err) {
               return Promise.reject(err);
            } finally {
               document.body.removeChild(textArea);
            }
         }
      };

      performCopy().then(() => {
         if (id) {
            setCopiedId(id);
            setTimeout(() => setCopiedId(null), 1500);
         }
      }).catch(err => {
         console.error('Failed to copy: ', err);
      });
   };


   // Spotlight tours (#302). Steps call these through a ref so they always get the current state.
   const tourActions = useRef<TourActions>({ closeOverlays: () => {}, selectFirstServer: () => {}, openSettings: () => {} });
   useLayoutEffect(() => {
      tourActions.current = {
         closeOverlays: () => {
            setContextMenu(null);
            setModContextMenu(null);
            if (isSettingsModalOpen) closeSettings();
            if (isAddModalOpen) setIsAddModalOpen(false);
            if (isExportModalOpen) closeExport();
            if (isVersionModalOpen) setIsVersionModalOpen(false);
            if (isEditModalOpen) closeEditModal();
         },
         selectFirstServer: () => {
            if (!selectedId && instances.length > 0) setSelectedId(instances[0].id);
         },
         openSettings: (tab) => {
            if (isSettingsModalOpen) setSettingsTab(tab);
            else openSettings(tab);
         },
      };
   });

   return (
      <div
         className={`flex h-screen bg-[#242424] text-[#E0E0E0] font-sans selection:bg-[#3E8ED0]/40 overflow-hidden${catMode ? " cat-mode" : ""}`}
         style={catMode ? { backgroundImage: MEOW_BACKGROUND } : undefined}
      >
         <div className="flex-1 flex flex-col">
            <header className={`h-[52px] min-h-[52px] ${catMode ? "bg-transparent" : "bg-[#3B3B3B]"} border-b border-[#1E1E1E] flex items-center px-4 gap-4 flex-shrink-0 shadow-sm z-10`}>
               <div className="flex items-center gap-2 mr-4 border-r border-[#4A4A4A] pr-4 py-1">
                  <img src="/logo.png" className="w-8 h-8 rounded" alt="Isopod Logo" />
                  <span className="text-xl font-bold tracking-tight text-white">Isopod</span>
               </div>
               <button
                  onClick={() => {
                     setIsAddModalOpen(true);
                     setNewIconFile(null);
                     setNewGroup("No group");
                     setAddStep(1);
                     setAddTab("custom");
                     setNewName("");
                     const defaultVer = mcVersions.find((v: any) => v.type === 'release')?.id || "latest";
                     setSelectedAddVersion(defaultVer);
                     const initialLoader = (globalSettings.defaultLoader || "VANILLA").toUpperCase();
                     setSelectedAddLoader(initialLoader);
                     setSelectedAddLoaderVersion("latest");
                     if (initialLoader !== "VANILLA") {
                        fetchLoaderVersions(initialLoader, defaultVer === "latest" ? "" : defaultVer);
                     }
                     setNewMemory(globalSettings.defaultMemory || "1G");
                     memoryTouched.current = false;
                     setModalWhitelistEnabled(globalSettings.defaultWhitelistEnabled ?? false);
                     setModalWhitelistUsers([...(globalSettings.defaultWhitelistUsers || [])]);
                     setModalWhitelistUserDraft("");
                     setSelectedModpack(null);
                     setImportFile(null);
                     setEulaAccepted(false);
                  }}
                  data-tour="add-instance"
                  className="flex items-center gap-2 hover:bg-[#4A4A4A] px-3 py-1.5 rounded transition-colors text-sm font-medium"
               >
                  <Plus className="w-4 h-4 text-emerald-400" />
                  Add Instance
               </button>
               <button
                  onClick={() => {
                     setIsGlobalBrowser(true);
                     setEditTab("files");
                     setIsEditModalOpen(true);
                     fetchFileList(null);
                  }}
                  className="flex items-center gap-2 hover:bg-[#4A4A4A] px-3 py-1.5 rounded transition-colors text-sm font-medium"
               >
                  <Folder className="w-4 h-4 text-yellow-500" />
                  Folders
               </button>
               <button
                  onClick={() => openSettings()}
                  data-tour="settings-button"
                  className="flex items-center gap-2 hover:bg-[#4A4A4A] px-3 py-1.5 rounded transition-colors text-sm font-medium relative"
               >
                  <Settings className="w-4 h-4 text-neutral-300" />
                  Settings
                  {updateInfo?.has_update && (
                     <span className="absolute -top-1 -right-1 flex h-2 w-2">
                        <span className="anim-ping-once absolute inline-flex h-full w-full rounded-full bg-emerald-400"></span>
                        <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500"></span>
                     </span>
                  )}
               </button>
               <HelpButton
                  topic="dashboard"
                  label="Help"
                  dataTour="help-button"
                  className="text-white hover:bg-[#4A4A4A] px-3 py-1.5 rounded text-sm font-medium"
                  iconClassName="text-neutral-300"
               />
               <div className="ml-auto flex items-center gap-4">
                  <ResourceTotals usage={resourceUsage} disk={diskSpace?.disks[0]} />
                  <div className="flex flex-col items-end">
                     <span className="text-[9px] font-black text-neutral-500 uppercase tracking-tighter leading-none mb-0.5">Version</span>
                     <span className="text-[11px] font-mono font-bold text-neutral-400 leading-none">{updateInfo?.current_version || "..."}</span>
                  </div>
                  <button
                     onClick={() => setCatMode(prev => !prev)}
                     title="Meow"
                     aria-pressed={catMode}
                     className={`hover:bg-[#4A4A4A] p-1.5 rounded transition-colors ${catMode ? "bg-[#4A4A4A]" : ""}`}
                  >
                     <Cat className="w-4 h-4 text-orange-300" />
                  </button>
                  <button
                     onClick={fetchInstances}
                     className="flex items-center gap-2 hover:bg-[#4A4A4A] px-3 py-1.5 rounded transition-colors text-sm font-medium"
                  >
                     <RefreshCw className="w-4 h-4 text-sky-400" />
                     Refresh
                  </button>
               </div>
            </header>

            {consoleLayout && selectedInstance ? (
            /* Console view (#210): the selected server's console and tabs, with a server list to switch */
            <main className={`flex-1 min-h-0 flex gap-3 p-3 ${catMode ? "bg-transparent" : "bg-[#2B2B2B]"}`}>
               <nav aria-label="Servers" data-tour="server-list" className="w-48 shrink-0 flex flex-col gap-1 overflow-y-auto">
                  <button
                     onClick={() => selectServer(null)}
                     className="flex items-center gap-2 px-2 py-1.5 mb-1 rounded text-xs font-medium text-neutral-400 hover:text-white hover:bg-[#3A3A3A] transition-colors"
                  >
                     <ArrowLeft className="w-3.5 h-3.5" /> All servers
                  </button>
                  {instances.map(inst => {
                     const st = statuses[inst.id];
                     return (
                        <button
                           key={inst.id}
                           onClick={() => selectServer(inst.id)}
                           onContextMenu={(e) => handleContextMenu(e, inst.id)}
                           aria-current={inst.id === selectedId ? "true" : undefined}
                           title={inst.name}
                           className={`flex items-center gap-2 px-2 py-1.5 rounded text-left text-sm transition-colors ${inst.id === selectedId ? 'bg-[#3E8ED0]/20 text-white outline outline-1 outline-[#3E8ED0]' : 'text-neutral-300 hover:bg-[#3A3A3A]'}`}
                        >
                           <span className={`shrink-0 w-2 h-2 rounded-full ${st?.is_running ? (st.is_paused ? 'bg-sky-500' : st.is_ready ? 'bg-emerald-500' : 'bg-amber-500 anim-pulse-stepped') : 'bg-neutral-500'}`} />
                           <span className="truncate min-w-0">{inst.name}</span>
                        </button>
                     );
                  })}
               </nav>
               <div ref={setEditorSlot} className="flex-1 min-w-0 min-h-0" />
            </main>
            ) : (
            <main className={`flex-1 overflow-auto p-6 ${catMode ? "bg-transparent" : "bg-[#2B2B2B]"}`}>
               {resourceUsage?.memory_check?.overcommitted && (
                  <div role="status" className="mb-4 rounded-lg bg-amber-500/10 p-3 text-sm text-amber-200 message-warning">{resourceUsage.memory_check.message}</div>
               )}
               {diskSpace?.disks.filter(d => d.low).map(d => (
                  <div key={d.name} role="status" className="mb-4 rounded-lg bg-amber-500/10 p-3 text-sm text-amber-200 message-warning">{d.message}</div>
               ))}
               {connectionLost && instances.length > 0 && (
                  <div role="alert" className="mb-6 flex items-center gap-3 px-4 py-3 rounded-lg border border-amber-500/40 bg-amber-500/10 text-amber-200 message-warning text-sm">
                     <AlertCircle className="w-4 h-4 flex-shrink-0" />
                     <span className="flex-1">Lost connection to Isopod. Server statuses are unknown until it's back. Retrying automatically…</span>
                     <button onClick={() => reconnectRef.current()} className="px-3 py-1 rounded bg-amber-500/20 hover:bg-amber-500/30 font-bold text-xs">Retry</button>
                  </div>
               )}
               {loading ? (
                  <div className="text-neutral-400 flex items-center gap-2">
                     <RefreshCw className="w-5 h-5 animate-spin" /> Loading Instances...
                  </div>
               ) : instances.length === 0 && connectionLost ? (
                  <div role="alert" className="flex flex-col items-center justify-center h-full text-neutral-400 gap-3">
                     <AlertCircle className="w-12 h-12 opacity-50" />
                     <p className="font-bold text-neutral-200">Can't reach Isopod</p>
                     <p className="text-sm">The dashboard can't connect to the Isopod backend. Check that it's running. This page retries automatically.</p>
                     <button onClick={() => reconnectRef.current()} className="px-4 py-1.5 rounded bg-[#3E8ED0] hover:bg-[#4B9BE0] text-white font-bold text-sm">Retry</button>
                  </div>
               ) : instances.length === 0 ? (
                  <div data-tour="server-list" className="flex flex-col items-center justify-center h-full text-neutral-500">
                     <div className="mb-4"><IsopodLogo /></div>
                     <p>No instances found. Create folders in your servers directory.</p>
                  </div>
               ) : (
                  <div data-tour="server-list" className="space-y-8">
                     {/* 1. Render Ungrouped servers directly (no folder container) */}
                     {(() => {
                        const ungroupedInstances = instances.filter(inst => !inst.group || inst.group === "No group");
                        if (ungroupedInstances.length === 0) return null;
                        return (
                           <div>
                              <div className="flex items-center gap-2 border-b border-[#404040]/30 pb-2 mb-4 cursor-default">
                                 <Layers className="w-4 h-4 text-neutral-400" />
                                 <span className="font-semibold text-neutral-300">Servers</span>
                                 <span className="text-[10px] text-neutral-500 font-mono bg-[#1A1A1A] px-2 py-0.5 rounded-full border border-[#2A2A2A]">
                                    {ungroupedInstances.length}
                                 </span>
                              </div>
                              <div className="flex flex-wrap gap-4">
                                 {ungroupedInstances.map((inst) => {
                                    const isSelected = selectedId === inst.id;
                                    const isRunning = statuses[inst.id]?.is_running;
                                    return (
                                       <div
                                          key={inst.id}
                                          onClick={() => setSelectedId(inst.id)}
                                          onContextMenu={(e) => handleContextMenu(e, inst.id)}
                                          className={`flex flex-col items-center justify-center p-3 rounded cursor-pointer transition-all w-[110px] select-none ${isSelected
                                                ? 'bg-[#3E8ED0]/20 outline outline-2 outline-[#3E8ED0] shadow-sm'
                                                : 'hover:bg-[#404040] border border-transparent'
                                             }`}
                                       >
                                          <div className="relative mb-3 flex items-center justify-center w-[72px] h-[72px] bg-[#3B3B3B] rounded shadow-inner">
                                             {inst.icon_url ? (
                                                <img
                                                   src={`${inst.icon_url}?v=${iconCacheBuster}`}
                                                   alt={inst.name}
                                                   className="w-16 h-16 object-contain rounded"
                                                />
                                             ) : (
                                                <Gamepad2 className={`w-10 h-10 ${isRunning ? (statuses[inst.id]?.is_paused ? 'text-sky-400' : statuses[inst.id]?.is_ready ? 'text-emerald-400' : 'text-amber-400') : 'text-[#878787]'}`} />
                                             )}
                                             <div className={`absolute bottom-1 right-1 w-3 h-3 rounded-full border-2 border-[#3B3B3B] ${isRunning
                                                   ? (statuses[inst.id]?.is_paused ? 'bg-sky-500' : statuses[inst.id]?.is_ready ? 'bg-emerald-500' : 'bg-amber-500 anim-pulse-stepped')
                                                   : 'bg-neutral-500'
                                                }`} title={isRunning && statuses[inst.id]?.is_paused ? "Sleeping" : undefined}></div>
                                          </div>
                                          <span className="w-full min-w-0 text-xs text-center font-medium line-clamp-2 leading-tight [overflow-wrap:anywhere]" title={inst.name}>
                                             {inst.name}
                                          </span>
                                          {isRunning && resourceUsage?.instances[inst.id] && (
                                             <span className="text-[10px] text-neutral-500 font-mono mt-0.5" title="RAM in use">
                                                {formatBytes(resourceUsage.instances[inst.id].memory_used)}
                                             </span>
                                          )}
                                          {isRunning && <PlayerCount list={playerLists[inst.id]} />}
                                          {!connectionLost && <CrashBadge crash={statuses[inst.id]?.crash} />}
                                          {!connectionLost && <BackupFailedBadge failure={statuses[inst.id]?.backup_failure} />}
                                          {!connectionLost && <ModpackUpdateBadge update={statuses[inst.id]?.modpack_update} />}
                                       </div>
                                    );
                                 })}
                              </div>
                           </div>
                        );
                     })()}

                     {/* 2. Render Custom Folder Groups */}
                     {groups.filter(g => g !== "No group" && g !== "").map((groupName) => {
                        const groupInstances = instances.filter(inst => inst.group === groupName);
                        if (groupInstances.length === 0) return null;

                        return (
                           <div key={groupName} className="bg-[#2D2D2D]/30 p-4 rounded-lg border border-[#3A3A3A]/40 shadow-sm animate-in fade-in slide-in-from-bottom-2 duration-300">
                              <div className="flex items-center justify-between border-b border-[#404040]/50 pb-2 mb-4 group/header cursor-default">
                                 <div className="flex items-center gap-2">
                                    <Folder className="w-4 h-4 text-yellow-500" />
                                    <span className="font-bold text-neutral-200 tracking-wide">
                                       {groupName}
                                    </span>
                                    <span className="text-[10px] text-neutral-500 font-mono bg-[#1A1A1A] px-2 py-0.5 rounded-full border border-[#2A2A2A]">
                                       {groupInstances.length} {groupInstances.length === 1 ? "server" : "servers"}
                                    </span>
                                 </div>

                                 <div className="flex items-center gap-2 opacity-0 group-hover/header:opacity-100 transition-opacity duration-200">
                                    <button
                                       onClick={(e) => { e.stopPropagation(); handleRenameGroup(groupName); }}
                                       className="p-1 hover:bg-[#3E8ED0]/20 rounded text-neutral-400 hover:text-sky-400 text-xs font-semibold flex items-center gap-1 transition-colors cursor-pointer"
                                       title="Rename Folder"
                                    >
                                       <Edit className="w-3.5 h-3.5" /> Rename
                                    </button>
                                    <button
                                       onClick={(e) => { e.stopPropagation(); handleDeleteGroup(groupName); }}
                                       className="p-1 hover:bg-red-500/20 rounded text-neutral-400 hover:text-red-400 text-xs font-semibold flex items-center gap-1 transition-colors cursor-pointer"
                                       title="Dissolve Folder"
                                    >
                                       <Trash2 className="w-3.5 h-3.5" /> Dissolve
                                    </button>
                                 </div>
                              </div>

                              <div className="flex flex-wrap gap-4">
                                 {groupInstances.map((inst) => {
                                    const isSelected = selectedId === inst.id;
                                    const isRunning = statuses[inst.id]?.is_running;

                                    return (
                                       <div
                                          key={inst.id}
                                          onClick={() => setSelectedId(inst.id)}
                                          onContextMenu={(e) => handleContextMenu(e, inst.id)}
                                          className={`flex flex-col items-center justify-center p-3 rounded cursor-pointer transition-all w-[110px] select-none ${isSelected
                                                ? 'bg-[#3E8ED0]/20 outline outline-2 outline-[#3E8ED0] shadow-sm'
                                                : 'hover:bg-[#404040] border border-transparent'
                                             }`}
                                       >
                                          <div className="relative mb-3 flex items-center justify-center w-[72px] h-[72px] bg-[#3B3B3B] rounded shadow-inner">
                                             {inst.icon_url ? (
                                                <img
                                                   src={`${inst.icon_url}?v=${iconCacheBuster}`}
                                                   alt={inst.name}
                                                   className="w-16 h-16 object-contain rounded"
                                                />
                                             ) : (
                                                <Gamepad2 className={`w-10 h-10 ${isRunning ? (statuses[inst.id]?.is_paused ? 'text-sky-400' : statuses[inst.id]?.is_ready ? 'text-emerald-400' : 'text-amber-400') : 'text-[#878787]'}`} />
                                             )}
                                             <div className={`absolute bottom-1 right-1 w-3 h-3 rounded-full border-2 border-[#3B3B3B] ${isRunning
                                                   ? (statuses[inst.id]?.is_paused ? 'bg-sky-500' : statuses[inst.id]?.is_ready ? 'bg-emerald-500' : 'bg-amber-500 anim-pulse-stepped')
                                                   : 'bg-neutral-500'
                                                }`} title={isRunning && statuses[inst.id]?.is_paused ? "Sleeping" : undefined}></div>
                                          </div>
                                          <span className="w-full min-w-0 text-xs text-center font-medium line-clamp-2 leading-tight [overflow-wrap:anywhere]" title={inst.name}>
                                             {inst.name}
                                          </span>
                                          {isRunning && resourceUsage?.instances[inst.id] && (
                                             <span className="text-[10px] text-neutral-500 font-mono mt-0.5" title="RAM in use">
                                                {formatBytes(resourceUsage.instances[inst.id].memory_used)}
                                             </span>
                                          )}
                                          {isRunning && <PlayerCount list={playerLists[inst.id]} />}
                                          {!connectionLost && <CrashBadge crash={statuses[inst.id]?.crash} />}
                                          {!connectionLost && <BackupFailedBadge failure={statuses[inst.id]?.backup_failure} />}
                                          {!connectionLost && <ModpackUpdateBadge update={statuses[inst.id]?.modpack_update} />}
                                       </div>
                                    );
                                 })}
                              </div>
                           </div>
                        );
                     })}
                  </div>
               )}
            </main>
            )}
         </div>

         <aside className={`w-[280px] min-w-[280px] flex-shrink-0 ${catMode ? "bg-transparent" : "bg-[#242424]"} border-l border-[#1E1E1E] flex flex-col shadow-[rgba(0,0,0,0.1)_-4px_0px_15px_-3px] z-20 relative animate-in slide-in-from-right duration-300`}>
            {selectedInstance ? (
               <>
                  <div className="p-6 flex flex-col items-center border-b border-[#323232] relative group">
                     <button
                        onClick={() => selectServer(null)}
                        title="Close"
                        className="absolute top-4 right-4 p-1 rounded-full bg-[#1E1E1E] border border-[#333] text-neutral-500 hover:text-white hover:bg-[#333] transition opacity-0 group-hover:opacity-100 shadow-lg"
                     >
                        <X className="w-3.5 h-3.5" />
                     </button>
                     <div
                        onClick={() => {
                           setPendingIconId(selectedInstance.id);
                           iconInputRef.current?.click();
                        }}
                        className="w-24 h-24 bg-[#3B3B3B] rounded-lg shadow-inner flex flex-col items-center justify-center mb-4 relative cursor-pointer group/icon overflow-hidden border border-neutral-700 hover:border-sky-500 transition-all duration-300"
                        title="Click to change icon"
                     >
                        {selectedInstance.icon_url ? (
                           <img
                              src={`${selectedInstance.icon_url}?v=${iconCacheBuster}`}
                              alt={selectedInstance.name}
                              className="w-16 h-16 object-contain rounded transition-transform duration-300 group-hover/icon:scale-105"
                           />
                        ) : (
                           <Gamepad2 className="w-12 h-12 text-[#878787] transition-transform duration-300 group-hover/icon:scale-105" />
                        )}

                        {/* Premium hover overlay */}
                        <div className="absolute inset-0 bg-black/50 opacity-0 group-hover/icon:opacity-100 flex items-center justify-center transition-opacity duration-300">
                           <Pencil className="w-6 h-6 text-white drop-shadow-md animate-in zoom-in-50 duration-200" />
                        </div>

                        {selectedStatus?.is_running && (
                           <span className="absolute top-2 right-2 flex h-3 w-3 z-10">
                              {selectedStatus.is_ready && !selectedStatus.is_paused && (
                                 <span key={selectedInstance.id} className="anim-ping-once absolute inline-flex h-full w-full rounded-full bg-emerald-400"></span>
                              )}
                              <span className={`relative inline-flex rounded-full h-3 w-3 ${selectedStatus.is_paused ? 'bg-sky-500' : selectedStatus?.is_ready ? 'bg-emerald-500' : 'bg-amber-500 anim-pulse-stepped'}`}></span>
                           </span>
                        )}
                     </div>
                     <h2 className="w-full min-w-0 text-lg font-bold text-center leading-tight mb-1 [overflow-wrap:anywhere]" title={selectedInstance.name}>{selectedInstance.name}</h2>
                     <p className="text-xs text-neutral-400 text-center">
                        {connectionLost ? 'Unknown' : !selectedStatus?.is_running
                           ? (selectedStatus?.startup_status === "Stopping..." ? 'Stopping...'
                              : (selectedStatus?.crash && selectedStatus.crash.state !== "recovered" ? crashLabel(selectedStatus.crash) : 'Offline'))
                           : (selectedStatus?.is_paused ? 'Sleeping' : selectedStatus?.is_ready ? 'Online' : (selectedStatus?.startup_status || 'Starting...'))}
                     </p>

                     {/* Progress Bar */}
                     {selectedStatus && (
                        (() => {
                           const showProgress = (selectedStatus.is_running && !selectedStatus.is_ready) ||
                              (selectedStatus.startup_status === "Stopping..." || selectedStatus.startup_status === "Restarting...");
                           const pct = selectedStatus.startup_percent;
                           const isStopping = selectedStatus.startup_status === "Stopping...";

                           if (!showProgress) return null;

                           return (
                              <div className="w-full mt-3 px-4">
                                 <div className="w-full bg-[#1A1A1A] border border-[#323232] p-2 rounded flex flex-col gap-1.5 shadow-inner">
                                    <div className="flex justify-between text-[10px] text-neutral-400 font-mono">
                                       <span className="truncate max-w-[150px]">{selectedStatus.startup_status || "Starting..."}</span>
                                       {!!pct && <span>{pct}%</span>}
                                    </div>
                                    <ServerProgressBar
                                       percent={pct}
                                       trackClassName="bg-[#323232] h-1.5"
                                       fillClassName={isStopping ? 'bg-amber-600' : 'bg-[#3E8ED0]'}
                                    />
                                 </div>
                              </div>
                           );
                        })()
                     )}

                     {!connectionLost && selectedStatus?.crash && (
                        <div role="region" aria-label="Crash" className="w-full mt-3 px-4">
                           <div className={`w-full p-3 rounded flex flex-col gap-2 border ${selectedStatus.crash.state === "recovered" ? "bg-amber-500/5 border-amber-500/30" : "bg-red-500/5 border-red-500/30"}`}>
                              <div className={`flex items-start gap-2 text-xs ${selectedStatus.crash.state === "recovered" ? "text-amber-300" : "text-red-300"}`}>
                                 <Skull className="w-4 h-4 shrink-0 mt-px" />
                                 <span className="flex-1">{crashSummary(selectedStatus.crash)}</span>
                                 <HelpButton topic="crash" iconClassName="w-3.5 h-3.5" />
                              </div>
                              <div className="flex gap-1.5">
                                 <button
                                    type="button"
                                    onClick={openCrashReport}
                                    className="flex-1 flex items-center justify-center gap-1.5 px-2 py-1.5 rounded bg-red-500/10 hover:bg-red-500/20 border border-red-500/30 text-red-300 transition-all font-bold text-xs"
                                 >
                                    <FileText className="w-3.5 h-3.5" />
                                    View Crash Report
                                 </button>
                                 <button
                                    type="button"
                                    onClick={() => handleDismissCrash(selectedInstance.id)}
                                    className="px-2 py-1.5 rounded border border-[#3A3A3A] text-neutral-400 hover:text-white hover:bg-[#323232] transition-all text-xs"
                                 >
                                    Dismiss
                                 </button>
                              </div>
                           </div>
                        </div>
                     )}

                     {!connectionLost && selectedStatus?.pending_snapshot && (
                        <div role="region" aria-label="Previous state" className="w-full mt-3 px-4">
                           <div className="w-full bg-sky-500/5 border border-sky-500/30 p-3 rounded flex flex-col gap-2">
                              <div className="flex items-start gap-2 text-xs text-sky-300">
                                 <History className="w-4 h-4 shrink-0 mt-px" />
                                 <span className="flex-1">
                                    A snapshot was taken {selectedStatus.pending_snapshot.reason.replace(/^Before/, "before")}.
                                    {" "}If the update causes problems, you can roll back.
                                 </span>
                                 <HelpButton topic="snapshot" iconClassName="w-3.5 h-3.5" />
                              </div>
                              <div className="flex gap-1.5">
                                 <button
                                    type="button"
                                    onClick={() => handleRestoreSnapshot(selectedInstance.id, selectedStatus.pending_snapshot!)}
                                    className="flex-1 flex items-center justify-center gap-1.5 px-2 py-1.5 rounded bg-sky-500/10 hover:bg-sky-500/20 border border-sky-500/30 text-sky-400 transition-all font-bold text-xs"
                                 >
                                    <RotateCcw className="w-3.5 h-3.5" />
                                    Restore previous state
                                 </button>
                                 <button
                                    type="button"
                                    onClick={() => handleDismissSnapshot(selectedInstance.id)}
                                    className="px-2 py-1.5 rounded border border-[#3A3A3A] text-neutral-400 hover:text-white hover:bg-[#323232] transition-all text-xs"
                                    title="Hide this. The snapshot stays in the Backups tab."
                                 >
                                    Dismiss
                                 </button>
                              </div>
                           </div>
                        </div>
                     )}

                     {!connectionLost && selectedStatus?.modpack_update && (
                        <div role="region" aria-label="Modpack update" className="w-full mt-3 px-4">
                           <div className="w-full bg-emerald-500/5 border border-emerald-500/30 p-3 rounded flex flex-col gap-2">
                              <div className="flex items-start gap-2 text-xs text-emerald-300">
                                 <Package className="w-4 h-4 shrink-0 mt-px" />
                                 <span className="flex-1 break-words min-w-0">
                                    Update available: modpack version {selectedStatus.modpack_update.latest}. This server is on {selectedStatus.modpack_update.current}.
                                 </span>
                                 <HelpButton topic="modpack" iconClassName="w-3.5 h-3.5" />
                              </div>
                              <button
                                 type="button"
                                 onClick={openModpackTab}
                                 className="flex items-center justify-center gap-1.5 px-2 py-1.5 rounded bg-emerald-500/10 hover:bg-emerald-500/20 border border-emerald-500/30 text-emerald-400 transition-all font-bold text-xs"
                              >
                                 <Package className="w-3.5 h-3.5" />
                                 View Update
                              </button>
                           </div>
                        </div>
                     )}

                     {selectedStatus?.is_running && (
                        <InstanceResources usage={resourceUsage?.instances[selectedInstance.id]} />
                     )}
                     <InstanceDisk key={`disk-${selectedInstance.id}`} instanceId={selectedInstance.id} disks={diskSpace?.disks || []} />

                     {selectedStatus?.is_ready && (
                        <OnlinePlayers
                           key={selectedInstance.id}
                           instanceId={selectedInstance.id}
                           list={playerLists[selectedInstance.id]}
                           onChanged={() => fetchPlayers(selectedInstance.id)}
                           readOnly={isBedrockType(selectedStatus.type)}
                           showAlert={showAlert}
                           showConfirm={showConfirm}
                           showPrompt={showPrompt}
                           showSelect={showSelect}
                        />
                     )}
                  </div>

                  <div className="p-4 flex flex-col gap-1.5 flex-1 overflow-auto">
                     {selectedStatus?.is_running ? (
                        <div data-tour="server-power" className="flex flex-col gap-1.5">
                           <div className="flex gap-1.5">
                              <button
                                 onClick={() => handleRestart(selectedInstance.id)}
                                 className="flex-1 flex items-center justify-center gap-2 px-3 py-2.5 rounded bg-[#2A2A2A] hover:bg-[#333] border border-[#3E3E3E] text-neutral-200 transition-all font-bold text-sm"
                                 title="Stops the server safely, then starts it again"
                              >
                                 <RotateCcw className="w-3.5 h-3.5" />
                                 Restart
                              </button>
                              <button
                                 onClick={(e: React.MouseEvent) => handleStop(selectedInstance.id, e)}
                                 className="flex-1 flex items-center justify-center gap-2 px-3 py-2.5 rounded bg-amber-500/10 hover:bg-amber-500/20 border border-amber-500/30 text-amber-500 transition-all font-bold text-sm"
                                 title="Saves the world, then stops the server"
                              >
                                 <Square className="w-3.5 h-3.5 fill-current" />
                                 Stop
                              </button>
                           </div>
                           <button
                              onClick={(e: React.MouseEvent) => handleKill(selectedInstance.id, e)}
                              className="flex items-center justify-center gap-2 px-3 py-2 rounded bg-red-500/10 hover:bg-red-500/20 border border-red-500/30 text-red-500 transition-all font-bold text-sm"
                              title="Powers the server off at once without saving. Use only if it's stuck"
                           >
                              <Skull className="w-3.5 h-3.5" />
                              Force Kill
                           </button>
                        </div>
                     ) : (
                        <button
                           onClick={(e: React.MouseEvent) => handleStart(selectedInstance.id, e)}
                           data-tour="server-power"
                           className="flex items-center gap-3 px-3 py-2.5 rounded bg-[#1A3A22] hover:bg-[#204A2A] border border-[#2A5030] text-emerald-400 transition-colors"
                        >
                           <Play className="w-4 h-4 fill-current" />
                           <span className="font-semibold">Start</span>
                        </button>
                     )}

                     <div className="h-px bg-[#323232] my-2"></div>

                     <button
                        onClick={openEditModal}
                        data-tour="server-edit"
                        className="flex items-center gap-3 px-3 py-1.5 rounded hover:bg-[#323232] text-neutral-300 transition-colors"
                     >
                        <Edit className="w-4 h-4" /> Edit
                     </button>
                     <button
                        onClick={() => {
                           setIsGlobalBrowser(false);
                           setIsEditModalOpen(true);
                           setEditTab("files");
                           fetchFileList(selectedInstance.id);
                        }}
                        className="flex items-center gap-3 px-3 py-1.5 rounded hover:bg-[#323232] text-neutral-300 transition-colors"
                     >
                        <Folder className="w-4 h-4" /> Folder
                     </button>
                     <button
                        onClick={() => handleExport(selectedInstance.id)}
                        className="flex items-center gap-3 px-3 py-1.5 rounded hover:bg-[#323232] text-neutral-300 transition-colors"
                     >
                        <Share className="w-4 h-4 text-sky-400" /> Export
                     </button>
                     <div className="h-px bg-[#323232] my-2"></div>
                     <button
                        onClick={() => setDeleteTarget(selectedInstance.id)}
                        className="flex items-center gap-3 px-3 py-1.5 rounded hover:bg-[#3D2525] text-red-400/80 transition-colors"
                     >
                        <Trash2 className="w-4 h-4" /> Delete
                     </button>
                  </div>

                  <div className="mt-auto p-4 bg-[#2D2D2D] border-t border-[#3A3A3A] space-y-3">
                     {serverAddress && (
                        <div
                           onClick={() => copyToClipboard(`${serverAddress}:${selectedStatus?.port || 25565}`, 'sidebar')}
                           className="flex items-center justify-between text-[11px] cursor-pointer hover:bg-[#323232] p-1.5 -mx-1.5 rounded-md transition group"
                           title="Click to copy server address"
                        >
                           <span className="flex items-center gap-1 text-neutral-500 uppercase font-bold tracking-wider">
                              Address
                              <HelpButton topic="networking" className="text-neutral-600" iconClassName="w-3 h-3" />
                           </span>
                           <div className="flex items-center gap-1.5">
                              <span className={`font-mono font-bold transition-colors ${copiedId === 'sidebar' ? 'text-emerald-400' : 'text-emerald-500 group-hover:underline'}`}>
                                 {copiedId === 'sidebar' ? 'COPIED!' : `${serverAddress}:${selectedStatus?.port || 25565}`}
                              </span>
                              <Copy className={`w-2.5 h-2.5 transition-colors ${copiedId === 'sidebar' ? 'text-emerald-400' : 'text-neutral-600 group-hover:text-emerald-400'} mt-[-2px]`} />
                           </div>
                        </div>
                     )}
                     {bedrockAddress && selectedStatus?.bedrock_port && !isBedrockType(selectedStatus.type) && (
                        <div
                           onClick={() => copyToClipboard(`${bedrockAddress}:${selectedStatus.bedrock_port}`, 'sidebar-bedrock')}
                           className="flex items-center justify-between text-[11px] cursor-pointer hover:bg-[#323232] p-1.5 -mx-1.5 rounded-md transition group"
                           title="Bedrock players join with this address and port (TCP and UDP)"
                           data-testid="bedrock-address"
                        >
                           <span className="text-neutral-500 uppercase font-bold tracking-wider">Bedrock</span>
                           <div className="flex items-center gap-1.5">
                              <span className={`font-mono font-bold transition-colors ${copiedId === 'sidebar-bedrock' ? 'text-emerald-400' : 'text-emerald-500 group-hover:underline'}`}>
                                 {copiedId === 'sidebar-bedrock' ? 'COPIED!' : `${bedrockAddress}:${selectedStatus.bedrock_port}`}
                              </span>
                              <Copy className={`w-2.5 h-2.5 transition-colors ${copiedId === 'sidebar-bedrock' ? 'text-emerald-400' : 'text-neutral-600 group-hover:text-emerald-400'} mt-[-2px]`} />
                           </div>
                        </div>
                     )}
                     <div className="flex items-center justify-between text-[11px]">
                        <span className="text-neutral-500 uppercase font-bold tracking-wider">Version</span>
                        <span className="text-[#3E8ED0] font-mono font-bold bg-[#3E8ED0]/10 px-2 py-0.5 rounded border border-[#3E8ED0]/20">
                           {selectedStatus?.version || "Unknown"}
                        </span>
                     </div>
                     {isOutdatedRelease(selectedStatus?.version) && latestRelease && (
                        <button
                           onClick={openVersionUpdate}
                           className="w-full flex items-center justify-center gap-2 px-3 py-1.5 text-[11px] font-bold rounded bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 hover:bg-emerald-500/20 transition-colors"
                           title={`Update this world to Minecraft ${latestRelease.id}`}
                        >
                           <RefreshCw className="w-3 h-3" /> Update to {latestRelease.id}
                        </button>
                     )}
                     <div className="flex items-center justify-between text-[11px]">
                        <span className="text-neutral-500 uppercase font-bold tracking-wider">Last Activity</span>
                        <span className="text-neutral-400">
                           {selectedStatus?.last_online ? (
                              new Date(selectedStatus.last_online * 1000).toLocaleString([], {
                                 month: 'short',
                                 day: 'numeric',
                                 hour: '2-digit',
                                 minute: '2-digit'
                              })
                           ) : "None"}
                        </span>
                     </div>
                  </div>
               </>
            ) : (
               <div className="flex flex-col items-center justify-center p-8 h-full text-center text-neutral-500">
                  <Layers className="w-12 h-12 mb-4 opacity-30" />
                  <p className="text-sm">Select an instance to view actions and details.</p>
               </div>
            )}
         </aside>

         {isAddModalOpen && (
            <div className="absolute inset-0 z-[100] flex items-center justify-center bg-black/70 p-6">
               <div className="bg-[#242424] border border-[#3A3A3A] rounded-lg shadow-2xl w-full max-w-5xl h-[80vh] flex flex-col overflow-hidden animate-in fade-in zoom-in duration-200">

                  {/* Top Bar: Name, Icon, Group, Port */}
                  <div className="px-6 py-5 border-b border-[#323232] bg-[#2B2B2B] flex items-center gap-6">
                     <div
                        onClick={() => newIconInputRef.current?.click()}
                        title="Click to choose an icon"
                        className="w-16 h-16 bg-[#3B3B3B] rounded flex items-center justify-center shadow-inner relative group border border-[#444] cursor-pointer"
                     >
                        {(newIconPreview || selectedModpack?.icon_url) ? <img src={newIconPreview || selectedModpack.icon_url} className="w-full h-full object-cover rounded" /> : <Gamepad2 className="w-8 h-8 text-neutral-600" />}
                        <div className="absolute inset-0 bg-black/40 opacity-0 group-hover:opacity-100 flex items-center justify-center transition-opacity cursor-pointer rounded">
                           <Edit className="w-4 h-4 text-white" />
                        </div>
                     </div>
                     <div className="flex-1 space-y-3">
                        <div className="flex items-center gap-4">
                           <div className="flex-1">
                              <label className="block text-[10px] font-bold text-neutral-500 uppercase tracking-widest mb-1">Instance Name</label>
                              <input
                                 autoFocus
                                 required
                                 type="text"
                                 value={newName}
                                 onChange={(e) => setNewName(e.target.value)}
                                 className="w-full bg-[#1A1A1A] border border-[#3A3A3A] px-3 py-1.5 rounded text-lg font-bold text-white focus:outline-none focus:border-[#3E8ED0]"
                                 placeholder="e.g. My Modded World"
                              />
                           </div>
                           <div className="w-32">
                              <label className="block text-[10px] font-bold text-neutral-500 uppercase tracking-widest mb-1">Server Port</label>
                              <input
                                 required
                                 type="number"
                                 value={newPort}
                                 min={portBounds.min}
                                 max={portBounds.max}
                                 onChange={(e) => setNewPort(e.target.value)}
                                 className="w-full bg-[#1A1A1A] border border-[#3A3A3A] px-3 py-1.5 rounded text-lg font-mono text-emerald-400 focus:outline-none focus:border-[#3E8ED0]"
                                 placeholder="Port"
                              />
                              <p className="text-xs text-neutral-400">{portHint}</p>
                              <PortRangeWarning port={Number(newPort)} bedrock={addingBedrock} />
                           </div>
                        </div>
                        <div className="flex items-start gap-4">
                        <div className="flex-1">
                           <label className="block text-[10px] font-bold text-neutral-500 uppercase tracking-widest mb-1">Group</label>
                           <select
                              aria-label="Group"
                              value={newGroup}
                              onChange={async (e) => {
                                 const sel = e.target.value;
                                 if (sel !== NEW_GROUP_OPTION) { setNewGroup(sel); return; }
                                 const name = (await showPrompt("Enter a name for the new folder:", "", "Create New Folder"))?.trim();
                                 if (name) setNewGroup(name);
                              }}
                              className="w-full bg-[#1A1A1A] border border-[#3A3A3A] px-3 py-1 text-xs text-neutral-400 rounded focus:outline-none focus:border-[#3E8ED0]"
                           >
                              {Array.from(new Set(["No group", ...groups, newGroup])).map(g => <option key={g} value={g}>{g}</option>)}
                              <option value={NEW_GROUP_OPTION}>{NEW_GROUP_OPTION}</option>
                           </select>
                        </div>
                        {!addingBedrock && addTab !== "import" && (
                           <div className="max-w-sm">
                              <label className="block text-[10px] font-bold text-neutral-500 uppercase tracking-widest mb-1">RAM</label>
                              <MemoryPicker
                                 value={newMemory}
                                 onChange={(m) => { memoryTouched.current = true; setNewMemory(m); }}
                                 advice={memoryAdvice}
                                 loading={memoryAdviceLoading}
                              />
                           </div>
                        )}
                        </div>
                     </div>
                  </div>

                  <div className="flex-1 flex overflow-hidden">
                     {/* Sidebar - Only show in Step 1 */}
                     {addStep === 1 && (
                        <div className="w-48 bg-[#1E1E1E] border-r border-[#323232] p-2 flex flex-col gap-1">
                           <div className="px-3 py-2 text-[10px] font-bold text-neutral-600 uppercase tracking-widest mb-1">Server Type</div>
                           {[
                              { id: "custom", name: "Custom", icon: Gamepad2 },
                              { id: "import", name: "Import", icon: Database },
                              { id: "modrinth", name: "Modrinth", icon: RefreshCw },
                              { id: "curseforge", name: "CurseForge", icon: Flame }
                           ].map((tab) => (
                              <button
                                 key={tab.id}
                                 onClick={() => {
                                    setAddTab(tab.id as any);
                                    if (tab.id === 'modrinth' || tab.id === 'curseforge') {
                                       handleModpackSearch("", tab.id);
                                    }
                                 }}
                                 className={`flex items-center gap-3 px-3 py-2 rounded text-sm font-medium transition-all ${addTab === tab.id ? 'bg-[#3E8ED0] text-white shadow-lg' : 'text-neutral-400 hover:bg-[#323232] hover:text-neutral-200'}`}
                              >
                                 <tab.icon className="w-4 h-4" />
                                 {tab.name}
                              </button>
                           ))}
                        </div>
                     )}

                     {/* Step Indicator Sidebar for Step 2 */}
                     {addStep === 2 && (
                        <div className="w-48 bg-[#1E1E1E] border-r border-[#323232] p-2 flex flex-col gap-1">
                           <div className="px-3 py-2 text-[10px] font-bold text-neutral-600 uppercase tracking-widest mb-1">Configuration</div>
                           <div className="flex items-center gap-3 px-3 py-2 rounded text-sm font-medium text-neutral-500 opacity-60">
                              <Check className="w-4 h-4 text-emerald-500" />
                              Server Type
                           </div>
                           <div className="flex items-center gap-3 px-3 py-2 rounded text-sm font-medium bg-[#3E8ED0] text-white shadow-lg">
                              <Globe className="w-4 h-4" />
                              World Settings
                           </div>
                        </div>
                     )}

                     {/* Content Area */}
                     <div className="flex-1 bg-[#1A1A1A] flex flex-col overflow-hidden">
                        {addStep === 1 ? (
                           <>
                              {addTab === "custom" && (
                                 <div className="flex flex-col h-full overflow-hidden">
                                    {/* Top Half: Minecraft Version Selection */}
                                    {isBedrockType(selectedAddLoader) ? (
                                    <div className="flex-1 flex flex-col p-4 overflow-auto border-b border-[#323232]">
                                       <h4 className="text-sm font-bold text-neutral-300 flex items-center gap-2 mb-3">
                                          <Layers className="w-4 h-4 text-[#3E8ED0]" />
                                          Bedrock Version
                                       </h4>
                                       <BedrockVersionOptions
                                          value={selectedAddVersion === "latest" ? "LATEST" : selectedAddVersion}
                                          onChange={(v) => setSelectedAddVersion(v === "LATEST" ? "latest" : v)}
                                       />
                                    </div>
                                    ) : (
                                    <div className="flex-1 flex flex-col p-4 overflow-hidden border-b border-[#323232]">
                                       <div className="flex items-center justify-between mb-3">
                                          <h4 className="text-sm font-bold text-neutral-300 flex items-center gap-2">
                                             <Layers className="w-4 h-4 text-[#3E8ED0]" />
                                             Minecraft Version
                                          </h4>
                                          <div className="flex items-center gap-4">
                                             <div className="flex items-center gap-4 mr-2">
                                                {(['Releases', 'Snapshots', 'Betas', 'Alphas'] as const).map(f => (
                                                   <label key={f} className="flex items-center gap-2 text-xs text-neutral-400 hover:text-white cursor-pointer">
                                                      <input
                                                         type="checkbox"
                                                         checked={versionFilters[f]}
                                                         onChange={(e) => setVersionFilters(prev => ({ ...prev, [f]: e.target.checked }))}
                                                         className="rounded bg-[#141414] border-[#333] accent-[#3E8ED0]"
                                                      />
                                                      {f}
                                                   </label>
                                                ))}
                                             </div>
                                             <div className="relative w-48">
                                                <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-neutral-600" />
                                                <input
                                                   type="text"
                                                   placeholder="Search..."
                                                   className="w-full bg-[#141414] border border-[#333] pl-9 pr-4 py-1.5 rounded text-xs focus:outline-none focus:border-[#3E8ED0]"
                                                   value={versionSearch}
                                                   onChange={(e) => setVersionSearch(e.target.value)}
                                                />
                                             </div>
                                             <button onClick={fetchMcVersions} className="p-1.5 bg-[#323232] hover:bg-[#404040] rounded text-neutral-400 transition-colors">
                                                <RefreshCw className={`w-3.5 h-3.5 ${isVersionsLoading ? 'animate-spin' : ''}`} />
                                             </button>
                                          </div>
                                       </div>

                                       <div className="flex-1 border border-[#333] bg-[#0F0F0F] rounded overflow-hidden flex flex-col shadow-inner">
                                          <div className="grid grid-cols-3 px-4 py-2 border-b border-[#333] bg-[#242424] text-[10px] font-bold text-neutral-500 uppercase tracking-widest">
                                             <div>Version</div>
                                             <div className="text-right">Released</div>
                                             <div className="text-right">Type</div>
                                          </div>
                                          <div className="flex-1 overflow-auto relative">
                                             {isVersionsLoading ? (
                                                <div className="absolute inset-0 flex items-center justify-center bg-[#0F0F0F]/50">
                                                   <div className="flex flex-col items-center gap-3">
                                                      <RefreshCw className="w-8 h-8 text-[#3E8ED0] animate-spin" />
                                                      <span className="text-xs font-medium text-neutral-500 tracking-wide">Fetching versions...</span>
                                                   </div>
                                                </div>
                                             ) : mcVersions.length === 0 && versionsError ? (
                                                <VersionsError message={versionsError} retry={fetchMcVersions} />
                                             ) : mcVersions.filter(v => {
                                                if (versionSearch && !v.id.includes(versionSearch)) return false;
                                                if (v.type === 'release' && versionFilters.Releases) return true;
                                                if (v.type === 'snapshot' && versionFilters.Snapshots) return true;
                                                if (v.type === 'old_beta' && versionFilters.Betas) return true;
                                                if (v.type === 'old_alpha' && versionFilters.Alphas) return true;
                                                return false;
                                             }).length === 0 ? (
                                                <div className="flex flex-col items-center justify-center h-full gap-2 text-neutral-600 opacity-50">
                                                   <Search className="w-6 h-6" />
                                                   <p className="text-xs">No versions match your filters</p>
                                                </div>
                                             ) : (
                                                mcVersions
                                                   .filter(v => {
                                                      if (versionSearch && !v.id.includes(versionSearch)) return false;
                                                      if (v.type === 'release' && versionFilters.Releases) return true;
                                                      if (v.type === 'snapshot' && versionFilters.Snapshots) return true;
                                                      if (v.type === 'old_beta' && versionFilters.Betas) return true;
                                                      if (v.type === 'old_alpha' && versionFilters.Alphas) return true;
                                                      return false;
                                                   })
                                                   .map((v: any) => (
                                                      <div
                                                         key={v.id}
                                                         onClick={() => setSelectedAddVersion(v.id)}
                                                         className={`grid grid-cols-3 px-4 py-2 text-sm font-mono cursor-pointer border-b border-[#1A1A1A] last:border-0 transition-all ${selectedAddVersion === v.id ? 'bg-[#3E8ED0]/20 text-[#3E8ED0] border-l-2 border-l-[#3E8ED0]' : 'text-neutral-400 hover:bg-[#222]'}`}
                                                      >
                                                         <div className="flex items-center gap-2">
                                                            {v.type === 'release' && <Check className={`w-3 h-3 ${selectedAddVersion === v.id ? 'text-[#3E8ED0]' : 'text-emerald-500'}`} />}
                                                            <span>{v.id}</span>
                                                         </div>
                                                         <div className="text-right opacity-50">{new Date(v.releaseTime).toLocaleDateString()}</div>
                                                         <div className="text-right capitalize text-[10px] font-bold opacity-60">{v.type}</div>
                                                      </div>
                                                   ))
                                             )}
                                          </div>
                                       </div>
                                    </div>
                                    )}

                                    {/* Bottom Half: Mod Loader selection */}
                                    <div className="flex-1 flex flex-col p-4 bg-[#141414] overflow-hidden">
                                       <div className="flex items-center justify-between mb-3">
                                          <h4 className="text-sm font-bold text-neutral-300 flex items-center gap-2">
                                             <Cpu className="w-4 h-4 text-[#3E8ED0]" />
                                             Mod Loader
                                          </h4>
                                          <div className="flex bg-[#1E1E1E] rounded p-1 border border-[#323232] overflow-x-auto max-w-full">
                                             {['VANILLA', 'FABRIC', 'FORGE', 'NEOFORGE', 'QUILT', 'PAPER', 'PURPUR', 'FOLIA', 'BEDROCK'].map(l => (
                                                <button
                                                   key={l}
                                                   onClick={() => selectAddLoader(l)}
                                                   className={`px-3 py-1 rounded text-[10px] font-bold transition-all flex-shrink-0 ${(selectedAddLoader || '').toUpperCase() === l ? 'bg-[#3E8ED0] text-white shadow-md' : 'text-neutral-500 hover:text-white'}`}
                                                >
                                                   {l}
                                                </button>
                                             ))}
                                          </div>
                                       </div>

                                       {selectedAddLoader === 'FOLIA' && (
                                          <div role="note" className="mb-3 bg-amber-500/10 border border-amber-500/30 p-2.5 rounded flex items-start gap-2 text-[11px] text-amber-400">
                                             <AlertCircle className="w-3.5 h-3.5 mt-px flex-shrink-0" />
                                             <span>
                                                {FOLIA_WARNING}
                                                {!isLoaderLoading && loaderVersions.length === 0 && ` Folia has no builds for Minecraft ${selectedAddVersion}; pick a version it supports (1.19.4 or newer).`}
                                             </span>
                                          </div>
                                       )}
                                       <div className="flex-1 border border-[#333] bg-[#0F0F0F] rounded overflow-hidden flex flex-col shadow-inner">
                                          {selectedAddLoader === 'VANILLA' ? (
                                             <div className="flex flex-col items-center justify-center h-full text-neutral-500 italic text-xs gap-3 p-8 text-center bg-[url('https://www.transparenttextures.com/patterns/dark-matter.png')] opacity-20">
                                                <div className="w-12 h-12 rounded-full border border-neutral-700 flex items-center justify-center">
                                                   <Box className="w-6 h-6" />
                                                </div>
                                                Vanilla does not require a mod loader.
                                             </div>
                                          ) : isBedrockType(selectedAddLoader) ? (
                                             <div role="note" className="flex flex-col items-center justify-center h-full text-neutral-400 text-xs gap-3 p-8 text-center">
                                                <Gamepad2 className="w-6 h-6 text-[#3E8ED0]" />
                                                {BEDROCK_SERVER_NOTE}
                                             </div>
                                          ) : (
                                             <>
                                                <div className="grid grid-cols-2 px-4 py-2 border-b border-[#333] bg-[#242424] text-[10px] font-bold text-neutral-500 uppercase tracking-widest">
                                                   <div>Loader Version</div>
                                                   <div className="text-right">Status</div>
                                                </div>
                                                <div className="flex-1 overflow-auto relative">
                                                   {isLoaderLoading ? (
                                                      <div className="absolute inset-0 flex items-center justify-center bg-[#0F0F0F]/50">
                                                         <div className="flex flex-col items-center gap-3">
                                                            <RefreshCw className="w-6 h-6 text-[#3E8ED0] animate-spin" />
                                                            <span className="text-[10px] text-neutral-500">Scanning versions...</span>
                                                         </div>
                                                      </div>
                                                   ) : (
                                                      <div className="divide-y divide-[#1A1A1A]">
                                                         <div
                                                            onClick={() => setSelectedAddLoaderVersion("latest")}
                                                            className={`grid grid-cols-2 px-4 py-2 text-sm cursor-pointer transition-all ${selectedAddLoaderVersion === 'latest' ? 'bg-[#3E8ED0]/20 text-[#3E8ED0] border-l-2 border-l-[#3E8ED0]' : 'text-neutral-400 hover:bg-[#222]'}`}
                                                         >
                                                            <div className="font-bold italic">Latest Recommended</div>
                                                            <div className="text-right text-[10px] opacity-60">AUTO</div>
                                                         </div>
                                                         {loaderVersions.map((lv) => (
                                                            <div
                                                               key={lv.id}
                                                               onClick={() => setSelectedAddLoaderVersion(lv.id)}
                                                               className={`grid grid-cols-2 px-4 py-2 text-sm font-mono cursor-pointer transition-all ${selectedAddLoaderVersion === lv.id ? 'bg-[#3E8ED0]/20 text-[#3E8ED0] border-l-2 border-l-[#3E8ED0]' : 'text-neutral-400 hover:bg-[#222]'}`}
                                                            >
                                                               <div>{lv.id}</div>
                                                               <div className="text-right">
                                                                  <span className={`text-[10px] px-1.5 py-0.5 rounded ${lv.stable ? 'bg-emerald-500/10 text-emerald-500 border border-emerald-500/20' : 'bg-amber-500/10 text-amber-500 border border-amber-500/20'}`}>
                                                                     {lv.stable ? 'STABLE' : 'UNSTABLE'}
                                                                  </span>
                                                               </div>
                                                            </div>
                                                         ))}
                                                      </div>
                                                   )}
                                                </div>
                                             </>
                                          )}
                                       </div>
                                    </div>
                                 </div>
                              )}

                              {addTab === "import" && (
                                 <div className="flex flex-col items-center justify-center h-full text-neutral-500 p-20 text-center space-y-6">
                                    <div className="w-20 h-20 bg-[#3E8ED0]/10 rounded-full flex items-center justify-center border border-[#3E8ED0]/20">
                                       <Database className="w-10 h-10 text-[#3E8ED0]" />
                                    </div>
                                    <div className="space-y-2">
                                       <h3 className="text-xl font-bold text-white">
                                          {importFile ? "File Selected" : "Import Server / World"}
                                       </h3>
                                       <p className="text-sm text-neutral-400 max-w-sm">
                                          {importFile ? (
                                             <span className="font-mono text-emerald-400 bg-emerald-500/10 px-2 py-1 rounded border border-emerald-500/20 block truncate max-w-xs mx-auto">
                                                {importFile.name}
                                             </span>
                                          ) : (
                                             "Upload an Isopod server export (.zip) or a Minecraft singleplayer world (.zip containing level.dat) to create a new server instance."
                                          )}
                                       </p>
                                    </div>
                                    <div className="flex gap-2">
                                       <label className="px-6 py-2.5 bg-[#3E8ED0] hover:bg-[#2B6A9E] rounded-lg font-bold text-white transition-all cursor-pointer shadow-lg shadow-[#3E8ED0]/15 text-sm">
                                          {importFile ? "Change Zip File" : "Browse Zip File"}
                                          <input type="file" className="hidden" accept=".zip" onChange={handleImport} />
                                       </label>
                                       {importFile && (
                                          <button
                                             onClick={() => {
                                                setImportFile(null);
                                                setNewName("");
                                             }}
                                             className="px-6 py-2.5 bg-red-500/10 hover:bg-red-500/20 border border-red-500/30 text-red-500 rounded-lg font-bold transition-all text-sm"
                                          >
                                             Clear
                                          </button>
                                       )}
                                    </div>
                                 </div>
                              )}

                              {(addTab === "modrinth" || addTab === "curseforge") && (
                                 <div className="flex flex-col h-full bg-[#1E1E1E]/50">
                                    <div className="p-4 bg-[#242424] border-b border-[#323232] flex flex-col gap-3">
                                       <div className="flex gap-3 w-full">
                                          <div className="flex-1 relative">
                                             <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-neutral-500" />
                                             <input
                                                type="text"
                                                placeholder={`Search ${addTab} modpacks...`}
                                                value={searchModpacks}
                                                onChange={(e) => setSearchModpacks(e.target.value)}
                                                onKeyDown={(e) => e.key === 'Enter' && handleModpackSearch(searchModpacks, addTab)}
                                                className="w-full bg-[#141414] border border-[#3A3A3A] pl-10 pr-4 py-2 rounded focus:outline-none focus:border-[#3E8ED0] text-sm"
                                             />
                                          </div>
                                          <button
                                             onClick={() => handleModpackSearch(searchModpacks, addTab)}
                                             className="px-6 py-2 bg-[#3E8ED0] hover:bg-[#2B6A9E] text-white font-bold rounded text-sm transition-all shadow-lg shadow-[#3E8ED0]/15"
                                          >
                                             Search
                                          </button>
                                       </div>
                                       {addTab === "modrinth" && (
                                          <label className="flex items-center gap-2 cursor-pointer self-start">
                                             <input
                                                type="checkbox"
                                                checked={onlyServerSideModpacks}
                                                onChange={(e) => setOnlyServerSideModpacks(e.target.checked)}
                                                className="rounded border-[#3A3A3A] bg-[#141414] text-[#3E8ED0] focus:ring-[#3E8ED0]"
                                             />
                                             <span className="text-xs text-neutral-400 select-none">Show only server-side compatible modpacks</span>
                                          </label>
                                       )}
                                    </div>
                                    <div className="flex-1 overflow-auto p-4 grid grid-cols-1 gap-2">
                                       {isModpackLoading ? (
                                          <div className="flex flex-col items-center justify-center h-64 text-neutral-600 gap-3">
                                             <RefreshCw className="w-8 h-8 animate-spin" />
                                             <span className="text-sm font-medium">Fetching modpacks...</span>
                                          </div>
                                       ) : modpackSearchError ? (
                                          <div role="alert" className="flex flex-col items-center justify-center h-64 text-red-400 gap-2 px-6 text-center">
                                             <AlertCircle className="w-10 h-10" />
                                             <p className="text-sm font-medium">Couldn't load modpacks</p>
                                             <p className="text-xs text-red-400/80 break-words max-w-md">{modpackSearchError}</p>
                                             {isCurseForgeKeyError(modpackSearchError) && (
                                                <button
                                                   type="button"
                                                   onClick={() => openSettings("curseforge")}
                                                   className="mt-2 px-3 py-1.5 rounded-lg bg-[#3E8ED0] hover:bg-[#4B9BE0] text-white font-bold text-xs"
                                                >
                                                   Open CurseForge settings
                                                </button>
                                             )}
                                          </div>
                                       ) : modpackResults.length === 0 ? (
                                          <div className="flex flex-col items-center justify-center h-64 text-neutral-600 opacity-40">
                                             <Box className="w-12 h-12 mb-3" />
                                             <p className="text-sm">Enter keywords to find modpacks</p>
                                          </div>
                                       ) : (
                                          modpackResults.map((pack) => (
                                             <div
                                                key={pack.id}
                                                onClick={() => {
                                                   setSelectedModpack(pack);
                                                   // Follow the selected pack's name unless the user has typed a custom one
                                                   if (!newName || newName === selectedModpack?.name) setNewName(pack.name);
                                                   fetchModpackVersions(pack.id, addTab);
                                                }}
                                                className={`flex items-center gap-4 p-3 rounded-lg border cursor-pointer transition-all ${selectedModpack?.id === pack.id ? 'bg-[#3E8ED0]/20 border-[#3E8ED0] shadow-lg shadow-[#3E8ED0]/5' : 'bg-[#222] border-[#333] hover:bg-[#282828] hover:border-[#444]'}`}
                                             >
                                                <div className="w-12 h-12 bg-[#333] rounded overflow-hidden flex-shrink-0 shadow-inner">
                                                   {pack.icon_url ? <img src={pack.icon_url} className="w-full h-full object-cover" /> : <Box className="w-full h-full p-2 text-neutral-600" />}
                                                </div>
                                                <div className="flex-1 min-w-0">
                                                   <div className="flex items-center justify-between mb-0.5">
                                                      <h5 className="font-bold text-[#E0E0E0] truncate text-sm">{pack.name || 'Unknown'}</h5>
                                                      <span className="text-[10px] font-mono text-neutral-500 bg-[#111] px-1.5 py-0.5 rounded italic">By {pack.author || 'Unknown'}</span>
                                                   </div>
                                                   <p className="text-[11px] text-neutral-400 line-clamp-1 leading-relaxed">{pack.summary || 'No description provided.'}</p>
                                                   <div className="flex items-center gap-4 mt-1">
                                                      <span className="text-[9px] font-bold text-neutral-500 uppercase flex items-center gap-1"><RefreshCw className="w-2.5 h-2.5" /> {(pack.downloads || 0).toLocaleString()} DL</span>
                                                   </div>
                                                   {selectedModpack?.id === pack.id && (
                                                      <div className="mt-3 pt-3 border-t border-[#3E8ED0]/20 flex flex-col gap-2" onClick={(e) => e.stopPropagation()}>
                                                         <label className="text-[10px] font-bold text-neutral-400 uppercase tracking-wider">Select Version</label>
                                                         {isModpackVersionsLoading ? (
                                                            <div className="flex items-center gap-2 text-xs text-neutral-500">
                                                               <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                                                               <span>Loading versions...</span>
                                                            </div>
                                                         ) : (
                                                            <div className="flex flex-col gap-1.5">
                                                               <select
                                                                  value={selectedModpackVersion}
                                                                  onChange={(e) => setSelectedModpackVersion(e.target.value)}
                                                                  className="w-full bg-[#141414] border border-[#3E8ED0]/40 rounded p-1.5 text-xs text-[#E0E0E0] focus:outline-none focus:border-[#3E8ED0] font-medium"
                                                               >
                                                                  {modpackVersions.map((v: any) => (
                                                                     <option key={v.id} value={v.id}>
                                                                        {v.name} ({v.game_versions?.join(', ') || 'unknown MC'})
                                                                     </option>
                                                                  ))}
                                                               </select>
                                                               {(() => {
                                                                  const activeVer = modpackVersions.find((v: any) => v.id === selectedModpackVersion);
                                                                  if (!activeVer) return null;
                                                                  return (
                                                                     <div className="flex flex-wrap gap-x-3 gap-y-1 mt-0.5 text-[10px] text-neutral-500">
                                                                        <span className="flex items-center gap-1">
                                                                           <span className="font-semibold text-neutral-400">Minecraft:</span> {activeVer.game_versions?.join(', ') || 'N/A'}
                                                                        </span>
                                                                        <span className="flex items-center gap-1">
                                                                           <span className="font-semibold text-neutral-400">Loader:</span> {activeVer.loaders?.join(', ') || 'N/A'}
                                                                        </span>
                                                                        <span className="flex items-center gap-1">
                                                                           <span className="font-semibold text-neutral-400">Type:</span>
                                                                           <span className={`px-1 rounded text-[9px] uppercase font-bold ${activeVer.version_type === 'release' ? 'bg-green-500/10 text-green-400' : 'bg-yellow-500/10 text-yellow-400'}`}>
                                                                              {activeVer.version_type || 'N/A'}
                                                                           </span>
                                                                        </span>
                                                                     </div>
                                                                  );
                                                               })()}
                                                            </div>
                                                         )}
                                                      </div>
                                                   )}
                                                </div>
                                             </div>
                                          ))
                                       )}
                                    </div>
                                 </div>
                              )}
                           </>
                        ) : (
                           <div className="flex flex-col h-full p-8 overflow-auto animate-in fade-in slide-in-from-right-4 duration-300">
                              <div className="max-w-xl mx-auto w-full space-y-8">
                                 <div className="flex items-center gap-4 mb-2">
                                    <div className="p-3 bg-[#3E8ED0]/10 rounded-xl border border-[#3E8ED0]/20 text-[#3E8ED0]">
                                       <Globe className="w-8 h-8" />
                                    </div>
                                    <div>
                                       <h3 className="text-2xl font-bold text-white">World configuration</h3>
                                       <p className="text-neutral-500 text-sm">Fine-tune your world generation and gameplay rules.</p>
                                    </div>
                                 </div>

                                 <div className="space-y-6">
                                    <div className="space-y-3">
                                       <label className="text-[10px] font-bold text-neutral-500 uppercase tracking-widest pl-1">World Seed</label>
                                       <input
                                          type="text"
                                          value={newSeed}
                                          onChange={(e) => setNewSeed(e.target.value)}
                                          placeholder="Leave empty for random seed..."
                                          className="w-full bg-[#0F0F0F] border border-[#333] p-4 rounded-xl focus:outline-none focus:border-[#3E8ED0] text-sm font-mono text-white transition-all hover:border-[#444]"
                                       />
                                       <p className="text-[10px] text-neutral-600 italic px-1">Supports text and numbers. Minecraft will hash text seeds.</p>
                                    </div>

                                    <div className="grid grid-cols-2 gap-8">
                                       <div className="space-y-3">
                                          <label className="text-[10px] font-bold text-neutral-500 uppercase tracking-widest pl-1">Level Type</label>
                                          <select
                                             value={newLevelType}
                                             onChange={(e) => setNewLevelType(e.target.value)}
                                             className="w-full bg-[#0F0F0F] border border-[#333] p-4 rounded-xl focus:outline-none focus:border-[#3E8ED0] text-sm text-neutral-300 appearance-none transition-all hover:border-[#444]"
                                          >
                                             {addingBedrock ? (
                                                BEDROCK_LEVEL_TYPES.map(t => <option key={t.id} value={t.id}>{t.name}</option>)
                                             ) : (
                                                <>
                                                   <option value="DEFAULT">Default</option>
                                                   <option value="FLAT">Flat</option>
                                                   <option value="LARGEBIOMES">Large Biomes</option>
                                                   <option value="AMPLIFIED">Amplified</option>
                                                   <option value="BUFFET">Buffet</option>
                                                </>
                                             )}
                                          </select>
                                       </div>
                                       <div className="space-y-3">
                                          <label className="text-[10px] font-bold text-neutral-500 uppercase tracking-widest pl-1">Difficulty</label>
                                          <select
                                             value={newDifficulty}
                                             onChange={(e) => setNewDifficulty(e.target.value)}
                                             className="w-full bg-[#0F0F0F] border border-[#333] p-4 rounded-xl focus:outline-none focus:border-[#3E8ED0] text-sm text-neutral-300 appearance-none transition-all hover:border-[#444]"
                                          >
                                             <option value="peaceful">Peaceful</option>
                                             <option value="easy">Easy</option>
                                             <option value="normal">Normal</option>
                                             <option value="hard">Hard</option>
                                          </select>
                                       </div>
                                    </div>

                                    <div className="grid grid-cols-2 gap-8">
                                       <div className="space-y-3">
                                          <label className="text-[10px] font-bold text-neutral-500 uppercase tracking-widest pl-1">Game Mode</label>
                                          <select
                                             value={newGamemode}
                                             onChange={(e) => setNewGamemode(e.target.value)}
                                             className="w-full bg-[#0F0F0F] border border-[#333] p-4 rounded-xl focus:outline-none focus:border-[#3E8ED0] text-sm text-neutral-300 appearance-none transition-all hover:border-[#444]"
                                          >
                                             <option value="survival">Survival</option>
                                             <option value="creative">Creative</option>
                                             <option value="adventure">Adventure</option>
                                             {!addingBedrock && <option value="spectator">Spectator</option>}
                                          </select>
                                       </div>
                                       {!addingBedrock && (
                                       <div className="space-y-3">
                                          <label className="text-[10px] font-bold text-neutral-500 uppercase tracking-widest pl-1">Structures</label>
                                          <button
                                             onClick={() => setNewGenerateStructures(!newGenerateStructures)}
                                             className={`w-full flex items-center justify-between p-4 rounded-xl border transition-all ${newGenerateStructures ? 'bg-emerald-500/5 border-emerald-500/20 text-emerald-400' : 'bg-red-500/5 border-red-500/20 text-red-400'}`}
                                          >
                                             <span className="text-sm font-bold uppercase tracking-wider">{newGenerateStructures ? 'Enabled' : 'Disabled'}</span>
                                             {newGenerateStructures ? <Check className="w-5 h-5" /> : <X className="w-5 h-5" />}
                                          </button>
                                       </div>
                                       )}
                                    </div>
                                 </div>

                                 {/* server.properties settings for the first start (#89) */}
                                 <div className="bg-[#242424] border border-[#3A3A3A] rounded-2xl shadow-xl">
                                    <button
                                       type="button"
                                       onClick={() => setShowNewProperties(!showNewProperties)}
                                       aria-expanded={showNewProperties}
                                       className="w-full flex items-center justify-between p-5 text-left"
                                    >
                                       <div>
                                          <h4 className="font-bold text-white text-base">Advanced: server settings</h4>
                                          <p className="text-xs text-neutral-400">Max players, view distance, PvP, {addingBedrock ? "server name" : "MOTD"} and more. Blank fields use Minecraft's defaults.</p>
                                       </div>
                                       <ChevronRight className={`w-5 h-5 text-neutral-400 transition-transform ${showNewProperties ? "rotate-90" : ""}`} />
                                    </button>
                                    {showNewProperties && (
                                       <div className="px-5 pb-5 pt-4 border-t border-[#333]">
                                          <ServerPropertiesForm
                                             fields={newPropertyFields}
                                             values={newProperties}
                                             errors={newPropertyErrors}
                                             allowBlank
                                             exclude={["DIFFICULTY", "MODE", "GAMEMODE"]}
                                             onChange={(env, value) => setNewProperties(prev => ({ ...prev, [env]: value }))}
                                          />
                                       </div>
                                    )}
                                 </div>

                                 {/* Server Whitelist & Player Access */}
                                 <div className="bg-[#242424] border border-[#3A3A3A] p-6 rounded-2xl space-y-4 shadow-xl">
                                    <div className="flex items-center justify-between">
                                       <div className="flex items-center gap-3">
                                          <div className="p-2 bg-amber-500/10 rounded-lg text-amber-400">
                                             <Shield className="w-5 h-5" />
                                          </div>
                                          <div>
                                             <h4 className="font-bold text-white text-base">Server Whitelist</h4>
                                             <p className="text-xs text-neutral-400">{addingBedrock ? "Restrict access to specified Xbox gamertags." : "Restrict access to specified Minecraft usernames."}</p>
                                          </div>
                                       </div>
                                       <button
                                          type="button"
                                          onClick={() => setModalWhitelistEnabled(!modalWhitelistEnabled)}
                                          className={`w-12 h-6 rounded-full transition-all relative ${modalWhitelistEnabled ? 'bg-amber-500' : 'bg-[#333]'}`}
                                       >
                                          <div className={`absolute top-1 w-4 h-4 bg-white rounded-full transition-all ${modalWhitelistEnabled ? 'left-7' : 'left-1'}`} />
                                       </button>
                                    </div>

                                    <div className="space-y-3 pt-2 border-t border-[#333]">
                                       <div className="flex items-center justify-between">
                                          <label className="text-[10px] font-bold text-neutral-400 uppercase tracking-widest block">
                                             Allowed Players ({modalWhitelistUsers.length})
                                          </label>
                                          <span className="text-[10px] text-neutral-500 font-medium">
                                             {modalWhitelistEnabled ? "Whitelist active" : "Whitelist inactive (players saved to server roster)"}
                                          </span>
                                       </div>
                                          <div className="flex gap-2">
                                             <input
                                                type="text"
                                                value={modalWhitelistUserDraft}
                                                onChange={(e) => setModalWhitelistUserDraft(e.target.value)}
                                                onKeyDown={(e) => {
                                                   if (e.key === 'Enter') {
                                                      e.preventDefault();
                                                      const val = modalWhitelistUserDraft.trim();
                                                      if (val && !modalWhitelistUsers.includes(val)) {
                                                         setModalWhitelistUsers([...modalWhitelistUsers, val]);
                                                         setModalWhitelistUserDraft("");
                                                      }
                                                   }
                                                }}
                                                placeholder={addingBedrock ? "Enter Xbox gamertag..." : "Enter Minecraft username..."}
                                                className="flex-1 bg-[#141414] border border-[#3A3A3A] px-3 py-2 rounded-lg text-sm text-white focus:outline-none focus:border-amber-500/50"
                                             />
                                             <button
                                                type="button"
                                                onClick={() => {
                                                   const val = modalWhitelistUserDraft.trim();
                                                   if (val && !modalWhitelistUsers.includes(val)) {
                                                      setModalWhitelistUsers([...modalWhitelistUsers, val]);
                                                      setModalWhitelistUserDraft("");
                                                   }
                                                }}
                                                className="px-4 py-2 bg-amber-500/20 hover:bg-amber-500/30 text-amber-300 font-bold text-xs rounded-lg border border-amber-500/30 transition-colors"
                                             >
                                                Add Player
                                             </button>
                                          </div>

                                          {modalWhitelistUsers.length > 0 ? (
                                             <div className="flex flex-wrap gap-2 pt-1">
                                                {modalWhitelistUsers.map((u) => (
                                                   <span
                                                      key={u}
                                                      className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-[#141414] border border-[#3A3A3A] text-xs font-mono text-neutral-200"
                                                   >
                                                      <img
                                                         src={playerAvatarUrl(u, 24)}
                                                         alt=""
                                                         className="w-4 h-4 rounded-sm"
                                                         onError={(e) => {
                                                            showFallbackAvatar(e.currentTarget, u, 24);
                                                         }}
                                                      />
                                                      <span>{u}</span>
                                                      <button
                                                         type="button"
                                                         onClick={() => setModalWhitelistUsers(modalWhitelistUsers.filter(x => x !== u))}
                                                         className="text-neutral-500 hover:text-red-400 ml-0.5"
                                                      >
                                                         <X className="w-3 h-3" />
                                                      </button>
                                                   </span>
                                                ))}
                                             </div>
                                          ) : (
                                             <p className="text-xs text-neutral-500 italic">
                                                {modalWhitelistEnabled
                                                   ? "No players added yet. Everyone will be blocked until added to the whitelist."
                                                   : "No players added yet. The whitelist is off, so anyone can join."}
                                             </p>
                                          )}
                                       </div>
                                 </div>

                                 <div className="bg-[#2D2D2D] border border-[#3A3A3A] p-6 rounded-2xl flex gap-5 items-start shadow-xl">
                                    <div className="p-2 bg-amber-500/10 rounded-lg text-amber-500">
                                       <AlertCircle className="w-6 h-6" />
                                    </div>
                                    <div className="space-y-2">
                                       <h4 className="font-bold text-neutral-200">World Management Info</h4>
                                       <p className="text-xs text-neutral-500 leading-relaxed">
                                          These settings apply to the world created when the server first starts.
                                          If you change them later, they may only affect newly generated chunks or require a world reset.
                                       </p>
                                    </div>
                                 </div>
                              </div>
                           </div>
                        )}

                     </div>
                  </div>

                  {addStep === 2 && (
                     <div className="px-6 py-3 bg-[#2D2D2D] border-t border-[#3A3A3A]">
                        <label className="flex items-start gap-2 cursor-pointer">
                           <input
                              type="checkbox"
                              checked={eulaAccepted}
                              onChange={(e) => setEulaAccepted(e.target.checked)}
                              className="mt-0.5 rounded border-[#3A3A3A] bg-[#141414] text-emerald-500 focus:ring-emerald-500"
                           />
                           {addingBedrock ? (
                              <span className="text-xs text-neutral-300 select-none">
                                 I accept the{" "}
                                 <a href="https://aka.ms/MinecraftEULA" target="_blank" rel="noopener noreferrer" className="text-[#3E8ED0] hover:underline">Minecraft EULA</a>
                                 {" "}and the{" "}
                                 <a href="https://go.microsoft.com/fwlink/?LinkId=521839" target="_blank" rel="noopener noreferrer" className="text-[#3E8ED0] hover:underline">Microsoft Privacy Policy</a>
                                 , which the Bedrock Dedicated Server is licensed under.
                              </span>
                           ) : (
                              <span className="text-xs text-neutral-300 select-none">
                                 I accept the{" "}
                                 <a href="https://aka.ms/MinecraftEULA" target="_blank" rel="noopener noreferrer" className="text-[#3E8ED0] hover:underline">Minecraft EULA</a>
                                 . Running a Minecraft server requires it.
                              </span>
                           )}
                        </label>
                     </div>
                  )}

                  {/* Bottom Actions */}
                  <div className="p-4 bg-[#2D2D2D] border-t border-[#3A3A3A] flex justify-between items-center px-6">
                     <div className="flex items-center gap-4">
                        <HelpButton topic={`new-${addTab}`} label="Help" className="text-xs font-medium" />
                        {addStep === 2 && <ServerPropertyErrorSummary errors={newPropertyErrors} />}
                        {isCreating && addTab === 'import' && (
                           <div className="flex flex-col gap-1.5 w-64 md:w-80">
                              <div className="flex justify-between text-xs font-semibold text-neutral-300">
                                 <span className="text-amber-500 anim-pulse-stepped">{importStatus || "Uploading & extracting..."}</span>
                                 {importProgress !== null && <span>{importProgress}%</span>}
                              </div>
                              <div className="w-full h-2 bg-neutral-800 rounded-full overflow-hidden border border-[#3A3A3A]">
                                 <div
                                    className="h-full bg-gradient-to-r from-emerald-500 to-teal-400 rounded-full transition-all duration-300 ease-out"
                                    style={{ width: `${importProgress !== null ? importProgress : 50}%` }}
                                 />
                              </div>
                           </div>
                        )}
                     </div>
                     <div className="flex gap-2">
                        {addStep === 2 && (
                           <button
                              onClick={() => setAddStep(1)}
                              className="px-6 py-2 rounded bg-transparent hover:bg-[#3A3A3A] text-neutral-400 hover:text-white font-bold transition-all text-sm border border-[#444]"
                           >
                              Back
                           </button>
                        )}
                        <button
                           onClick={() => setIsAddModalOpen(false)}
                           className="px-6 py-2 rounded bg-transparent hover:bg-[#3A3A3A] text-neutral-400 hover:text-white font-bold transition-all text-sm"
                        >
                           Cancel
                        </button>
                        {addStep === 1 ? (
                           <button
                              onClick={() => setAddStep(2)}
                              disabled={!newName || !portValid || (!addingBedrock && addTab !== 'import' && !isValidMemory(newMemory)) || (addTab === 'import' && !importFile) || (addTab !== 'custom' && addTab !== 'import' && (!selectedModpack || !selectedModpackVersion))}
                              className={`flex items-center gap-2 px-8 py-2 rounded font-bold text-sm shadow-xl transition-all ${!newName || !portValid || (!addingBedrock && addTab !== 'import' && !isValidMemory(newMemory)) || (addTab === 'import' && !importFile) || (addTab !== 'custom' && addTab !== 'import' && (!selectedModpack || !selectedModpackVersion)) ? 'bg-neutral-800 text-neutral-600 cursor-not-allowed border border-[#333]' : 'bg-[#3E8ED0] hover:bg-[#2B6A9E] text-white shadow-[#3E8ED0]/10'
                                 }`}
                           >
                              Next <ChevronRight className="w-4 h-4" />
                           </button>
                        ) : (
                           <button
                              onClick={handleAddInstance}
                              disabled={isCreating || !newName || !eulaAccepted || newPropertiesInvalid}
                              title={eulaAccepted ? undefined : "Accept the Minecraft EULA to create the server"}
                              className={`px-8 py-2 rounded font-bold text-sm shadow-xl transition-all ${isCreating || !newName || !eulaAccepted || newPropertiesInvalid ? 'bg-neutral-800 text-neutral-600 cursor-not-allowed border border-[#333]' : 'bg-emerald-600 hover:bg-emerald-500 text-white shadow-emerald-500/10'
                                 }`}
                           >
                              {isCreating ? "Creating..." : "Create Instance"}
                           </button>
                        )}
                     </div>
                  </div>

               </div>
            </div>
         )}

         {((isEditModalOpen && (selectedInstance || isGlobalBrowser)) || (embeddedEditor && editorSlot && selectedInstance)) && placeEditor(
            <div
               onMouseDown={embeddedEditor ? undefined : onBackdrop(closeEditModal)}
               className={embeddedEditor ? "h-full flex flex-col min-h-0" : "absolute inset-0 z-50 flex items-center justify-center bg-black/70 p-6"}
               data-testid={embeddedEditor ? "console-view" : undefined}
            >
               <div className={embeddedEditor
                  ? "bg-[#242424] border border-[#3A3A3A] rounded-lg w-full h-full flex flex-col overflow-hidden"
                  : "bg-[#242424] border border-[#3A3A3A] rounded-lg shadow-2xl w-full max-w-6xl h-[85vh] flex flex-col overflow-hidden animate-in fade-in zoom-in duration-200"}>
                  {embeddedEditor ? (
                     /* Console view: the tabs that live on the main page */
                     <div role="tablist" aria-label="Server" className="flex items-center gap-1 px-3 pt-2 border-b border-[#3A3A3A] bg-[#2B2B2B] overflow-x-auto overflow-y-hidden">
                        {[
                           { tab: "logs", label: "Console", Icon: Terminal },
                           { tab: "mods", label: editingBedrock ? "Add-ons" : "Mods", Icon: Box },
                           { tab: "files", label: "Files", Icon: Folder },
                           { tab: "properties", label: "Server Settings", Icon: Settings },
                           { tab: "backups", label: "Backups", Icon: Archive },
                        ].map(({ tab, label, Icon }) => (
                           <button
                              key={tab}
                              role="tab"
                              aria-selected={editTab === tab}
                              onClick={() => {
                                 setEditTab(tab);
                                 if (tab === "files") fetchFileList(selectedInstance?.id || null);
                                 if (tab === "logs") setLogView("console");
                              }}
                              className={`flex items-center gap-2 px-3 py-2 rounded-t text-sm font-medium border-b-2 -mb-px transition-colors ${editTab === tab ? 'border-[#3E8ED0] text-white bg-[#242424]' : 'border-transparent text-neutral-400 hover:text-neutral-200'}`}
                           >
                              <Icon className="w-4 h-4" />
                              {label}
                           </button>
                        ))}
                        <div className="ml-auto pb-1 flex items-center gap-2 shrink-0">
                           {configChanged && (
                              <>
                                 <ServerPropertyErrorSummary errors={editPropertyErrors} />
                                 <span className="text-[11px] text-amber-500 font-bold flex items-center gap-1"><AlertCircle className="w-3 h-3" /> Unsaved Changes</span>
                                 <button
                                    onClick={handleSaveConfig}
                                    disabled={isSaving || editPropertiesInvalid}
                                    className="flex items-center gap-1.5 px-3 py-1.5 rounded bg-[#3E8ED0] hover:bg-[#2B6A9E] disabled:opacity-50 disabled:cursor-not-allowed text-white text-xs font-bold"
                                 >
                                    {isSaving ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
                                    Save Changes
                                 </button>
                              </>
                           )}
                           <HelpButton topic={editingBedrock ? `bedrock-${editTab}` : editTab} className="p-1.5 hover:bg-[#3A3A3A] rounded-full text-neutral-400" iconClassName="w-4 h-4" />
                        </div>
                     </div>
                  ) : (
                  /* Header */
                  <div className="px-6 py-4 border-b border-[#3A3A3A] flex justify-between items-center gap-4 bg-[#2B2B2B]">
                     <div className="flex items-center gap-3 min-w-0">
                        <div className="p-1.5 bg-[#3E8ED0]/10 rounded border border-[#3E8ED0]/30 shrink-0">
                           <Edit className="w-5 h-5 text-[#3E8ED0]" />
                        </div>
                        <div className="flex flex-col gap-1 min-w-0">
                           <div className="flex items-center gap-3 min-w-0">
                              <h2 className="text-xl font-bold text-[#E0E0E0] truncate min-w-0" title={isGlobalBrowser ? "Global Folders" : (selectedInstance ? `Editing: ${selectedInstance.name}` : "Editing")}>
                                 {isGlobalBrowser ? "Global Folders" : (selectedInstance ? `Editing: ${selectedInstance.name}` : "Editing")}
                              </h2>
                              {!isGlobalBrowser && selectedInstance && (
                                 <div className="flex items-center gap-2 bg-[#1A1A1A] border border-[#3A3A3A] px-2.5 py-0.5 rounded-full shrink-0">
                                    <span className="relative flex h-2 w-2">
                                       {statuses[selectedInstance.id]?.is_ready && !statuses[selectedInstance.id]?.is_paused && (
                                          <span className="anim-ping-once absolute inline-flex h-full w-full rounded-full bg-emerald-400"></span>
                                       )}
                                       <span className={`relative inline-flex rounded-full h-2 w-2 ${statuses[selectedInstance.id]?.is_running ? (statuses[selectedInstance.id]?.is_paused ? 'bg-sky-500' : statuses[selectedInstance.id]?.is_ready ? 'bg-emerald-500' : 'bg-amber-500 anim-pulse-stepped') : 'bg-neutral-500'}`}></span>
                                    </span>
                                    <span className="text-[11px] font-medium text-neutral-300">
                                       {connectionLost ? 'Unknown' : !statuses[selectedInstance.id]?.is_running
                                          ? (statuses[selectedInstance.id]?.startup_status === "Stopping..." ? 'Stopping' : 'Offline')
                                          : (statuses[selectedInstance.id]?.is_paused ? 'Sleeping' : statuses[selectedInstance.id]?.is_ready ? 'Online' : (statuses[selectedInstance.id]?.startup_status || 'Starting...'))}
                                    </span>
                                    {statuses[selectedInstance.id]?.is_ready && playerLists[selectedInstance.id]?.available && (
                                       <span className="text-[11px] font-mono text-neutral-500 border-l border-[#3A3A3A] pl-2 flex items-center gap-1" title={playerLists[selectedInstance.id].players.join(", ") || "No players online"} data-testid="edit-player-count">
                                          <Users className="w-3 h-3" /> {playerLists[selectedInstance.id].online}/{playerLists[selectedInstance.id].max}
                                       </span>
                                    )}
                                 </div>
                              )}
                           </div>


                        </div>
                     </div>
                     <div className="flex items-center gap-2 shrink-0">
                        <HelpButton topic={editingBedrock ? `bedrock-${editTab}` : editTab} className="p-1.5 hover:bg-[#3A3A3A] rounded-full text-neutral-400" iconClassName="w-5 h-5" />
                        <button onClick={closeEditModal} className="p-1 hover:bg-[#3A3A3A] rounded-full text-neutral-400 hover:text-white transition" title="Close">
                           <X className="w-6 h-6" />
                        </button>
                     </div>
                  </div>
                  )}

                  <div className="flex flex-1 overflow-hidden">
                     {/* Left Sidebar Tabs */}
                     {!embeddedEditor && (
                     <div className="w-56 bg-[#1E1E1E] border-r border-[#3A3A3A] p-4 flex flex-col justify-between min-h-0">
                        {/* Tabs scroll on short windows so Save Changes below always stays visible */}
                        <div className="flex flex-col gap-1.5 min-h-0 overflow-y-auto">
                           {/* Global Folders isn't about a server */}
                           {!isGlobalBrowser && (<>
                           <button
                              onClick={() => setEditTab("logs")}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "logs" ? 'bg-[#3E8ED0] text-white shadow-lg' : 'text-neutral-400 hover:bg-[#323232] hover:text-neutral-200'}`}
                           >
                              <Terminal className="w-4 h-4" />
                              Console
                           </button>
                           <button
                              onClick={() => setEditTab("version")}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "version" ? 'bg-[#3E8ED0] text-white shadow-lg' : 'text-neutral-400 hover:bg-[#323232] hover:text-neutral-200'}`}
                           >
                              <Database className="w-4 h-4" />
                              Versions
                           </button>
                           {!editingBedrock && (
                           <button
                              onClick={() => setEditTab("loader")}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "loader" ? 'bg-[#3E8ED0] text-white shadow-lg' : 'text-neutral-400 hover:bg-[#323232] hover:text-neutral-200'}`}
                           >
                              <Cpu className="w-4 h-4" />
                              Loaders
                           </button>
                           )}
                           </>)}
                           <button
                              onClick={() => {
                                 setEditTab("files");
                                 fetchFileList(isGlobalBrowser ? null : (selectedInstance?.id || null));
                              }}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "files" ? 'bg-[#3E8ED0] text-white shadow-lg' : 'text-neutral-400 hover:bg-[#323232] hover:text-neutral-200'}`}
                           >
                              <Folder className="w-4 h-4" />
                              Files
                           </button>
                           {!isGlobalBrowser && (<>
                           <button
                              onClick={() => setEditTab("world")}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "world" ? 'bg-[#3E8ED0] text-white shadow-lg' : 'text-neutral-400 hover:bg-[#323232] hover:text-neutral-200'}`}
                           >
                              <Globe className="w-4 h-4" />
                              World
                           </button>
                           <button
                              onClick={() => setEditTab("properties")}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "properties" ? 'bg-[#3E8ED0] text-white shadow-lg' : 'text-neutral-400 hover:bg-[#323232] hover:text-neutral-200'}`}
                           >
                              <Settings className="w-4 h-4" />
                              Server Settings
                           </button>
                           <button
                              onClick={() => setEditTab("backups")}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "backups" ? 'bg-[#3E8ED0] text-white shadow-lg' : 'text-neutral-400 hover:bg-[#323232] hover:text-neutral-200'}`}
                           >
                              <Archive className="w-4 h-4" />
                              Backups
                           </button>
                           <button
                              onClick={() => setEditTab("mods")}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "mods" ? 'bg-[#3E8ED0] text-white shadow-lg' : 'text-neutral-400 hover:bg-[#323232] hover:text-neutral-200'}`}
                           >
                              <Box className="w-4 h-4" />
                              {editingBedrock ? "Add-ons" : "Mods"}
                           </button>
                           {!!config.environment?.["MODRINTH_MODPACK"] && (
                           <button
                              onClick={() => setEditTab("modpack")}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "modpack" ? 'bg-[#3E8ED0] text-white shadow-lg' : 'text-neutral-400 hover:bg-[#323232] hover:text-neutral-200'}`}
                           >
                              <Package className="w-4 h-4" />
                              Modpack
                           </button>
                           )}
                           <button
                              onClick={() => setEditTab("resource-pack")}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "resource-pack" ? 'bg-[#3E8ED0] text-white shadow-lg' : 'text-neutral-400 hover:bg-[#323232] hover:text-neutral-200'}`}
                           >
                              <Layers className="w-4 h-4" />
                              Resource Packs
                           </button>
                           <button
                              onClick={() => setEditTab("config")}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "config" ? 'bg-[#3E8ED0] text-white shadow-lg' : 'text-neutral-400 hover:bg-[#323232] hover:text-neutral-200'}`}
                           >
                              <Settings className="w-4 h-4" />
                              Configuration
                           </button>
                           <button
                              onClick={() => {
                                 if (editTab === "users") fetchInstanceUsers(selectedInstance?.id || "");
                                 setEditTab("users");
                                 if (!editingBedrock) banList.refresh();
                              }}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "users" ? 'bg-[#3E8ED0] text-white shadow-lg' : 'text-neutral-400 hover:bg-[#323232] hover:text-neutral-200'}`}
                           >
                              <Users className="w-4 h-4" />
                              User Management
                           </button>
                           </>)}
                        </div>

                        <div className="mt-auto pt-4 flex flex-col gap-2 shrink-0">
                           {!isGlobalBrowser && configChanged && (
                              <div className="text-[10px] text-amber-500 font-bold mb-1 flex items-center gap-1">
                                 <AlertCircle className="w-3 h-3" /> Unsaved Changes
                              </div>
                           )}
                           {!isGlobalBrowser && <ServerPropertyErrorSummary errors={editPropertyErrors} className="mb-1" />}
                           {!isGlobalBrowser && (
                              <button
                                 onClick={handleSaveConfig}
                                 disabled={isSaving || editPropertiesInvalid || !configChanged}
                                 className={`w-full flex items-center justify-center gap-2 font-bold py-2 rounded shadow-lg transition-all ${editPropertiesInvalid || !configChanged
                                       ? 'bg-neutral-800 text-neutral-500 cursor-not-allowed opacity-50'
                                       : 'bg-[#3E8ED0] hover:bg-[#2B6A9E] text-white'
                                    }`}
                              >
                                 {isSaving ? <RefreshCw className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
                                 Save Changes
                              </button>
                           )}
                        </div>
                     </div>
                     )}

                     {/* Main Area */}
                     <div className="flex-1 bg-[#1A1A1A] flex flex-col min-w-0 overflow-hidden">
                        {needsConfig && !configLoaded && (
                           <div className="h-full flex flex-col items-center justify-center gap-3 p-8 text-center text-neutral-400" role="status">
                              {configError ? (
                                 <>
                                    <AlertCircle className="w-6 h-6 text-red-400" />
                                    <p>Couldn't load this server's settings: {configError}</p>
                                    <button onClick={() => selectedId && fetchConfig(selectedId)} className="px-4 py-2 rounded bg-[#323232] hover:bg-[#3A3A3A] text-neutral-200 text-sm font-bold">Try again</button>
                                 </>
                              ) : (
                                 <>
                                    <RefreshCw className="w-6 h-6 animate-spin" />
                                    <p>Loading this server's settings...</p>
                                 </>
                              )}
                           </div>
                        )}

                        {editTab === "logs" && logView === "crash" && selectedInstance && (
                           <CrashReportPanel instanceId={selectedInstance.id} onBack={() => setLogView("console")} showAlert={showAlert} showConfirm={showConfirm} />
                        )}

                        {editTab === "logs" && logView === "console" && (
                           <div className="flex flex-col h-full bg-[#181818] overflow-hidden">
                              {/* Header with Title, Checkboxes, and Actions */}
                              <div className="flex flex-wrap justify-between items-center gap-3 px-5 py-3 border-b border-[#2C2C2C] bg-[#222222]">
                                 <div className="flex flex-wrap items-center gap-5">
                                    <div className="flex items-center gap-2">
                                       <Terminal className="w-5 h-5 text-[#3E8ED0]" />
                                       <span className="text-base font-bold text-white">Console</span>
                                       <button
                                          type="button"
                                          onClick={() => setLogView("crash")}
                                          className="ml-2 flex items-center gap-1.5 px-2 py-1 rounded border border-[#3A3A3A] text-xs text-neutral-400 hover:text-white hover:bg-[#323232] transition-colors"
                                       >
                                          <Skull className="w-3.5 h-3.5" /> Crash Report
                                       </button>
                                    </div>
                                    <div className="flex items-center gap-4 text-xs select-none">
                                       <label className="flex items-center gap-1.5 cursor-pointer text-neutral-300 hover:text-white transition-colors">
                                          <input
                                             type="checkbox"
                                             checked={logWrapLines}
                                             onChange={(e) => setLogWrapLines(e.target.checked)}
                                             className="w-4 h-4 rounded border-[#404040] bg-[#1A1A1A] text-[#3E8ED0] accent-[#3E8ED0] cursor-pointer"
                                          />
                                          <span>Wrap lines</span>
                                       </label>
                                       <label className="flex items-center gap-1.5 cursor-pointer text-neutral-300 hover:text-white transition-colors">
                                          <input
                                             type="checkbox"
                                             checked={logColorLines}
                                             onChange={(e) => setLogColorLines(e.target.checked)}
                                             className="w-4 h-4 rounded border-[#404040] bg-[#1A1A1A] text-[#3E8ED0] accent-[#3E8ED0] cursor-pointer"
                                          />
                                          <span>Color lines</span>
                                       </label>
                                    </div>
                                 </div>

                                 <div className="flex items-center gap-2.5">
                                    <div className="flex bg-[#141414] border border-[#333] p-0.5 rounded">
                                       <button
                                          onClick={() => setIsVerbose(false)}
                                          className={`px-2.5 py-1 rounded text-[11px] font-medium transition-all ${!isVerbose ? 'bg-[#3E8ED0] text-white shadow-sm' : 'text-neutral-400 hover:text-neutral-200'}`}
                                       >
                                          Simplified
                                       </button>
                                       <button
                                          onClick={() => setIsVerbose(true)}
                                          className={`px-2.5 py-1 rounded text-[11px] font-medium transition-all ${isVerbose ? 'bg-[#3E8ED0] text-white shadow-sm' : 'text-neutral-400 hover:text-neutral-200'}`}
                                       >
                                          Verbose
                                       </button>
                                    </div>
                                    <button
                                       onClick={handleCopyLogs}
                                       className="flex items-center gap-1.5 px-3 py-1.5 bg-[#2D2D2D] hover:bg-[#3D3D3D] text-neutral-200 hover:text-white border border-[#404040] rounded text-xs font-medium transition-colors cursor-pointer"
                                       title="Copy log output to clipboard"
                                    >
                                       {logCopied ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
                                       <span>{logCopied ? "Copied" : "Copy"}</span>
                                    </button>
                                    <button
                                       onClick={handleClearLogs}
                                       className="flex items-center gap-1.5 px-3 py-1.5 bg-[#2D2D2D] hover:bg-[#3D3D3D] text-neutral-200 hover:text-white border border-[#404040] rounded text-xs font-medium transition-colors cursor-pointer"
                                       title="Clear console view"
                                    >
                                       <Trash2 className="w-3.5 h-3.5" />
                                       <span>Clear</span>
                                    </button>
                                    <button
                                       onClick={() => {
                                          // Reconnects to the live output, which resends everything since the server started
                                          setFollowLatest(true);
                                          setConsoleStreamKey(k => k + 1);
                                       }}
                                       className="flex items-center gap-1.5 px-3 py-1.5 bg-[#2D2D2D] hover:bg-[#3D3D3D] text-neutral-200 hover:text-white border border-[#404040] rounded text-xs font-medium transition-colors cursor-pointer"
                                       title="Reconnect to the server's live output"
                                    >
                                       <RefreshCw className={`w-3.5 h-3.5 ${isLogsLoading ? 'animate-spin text-[#3E8ED0]' : ''}`} />
                                       <span>Refresh</span>
                                    </button>
                                 </div>
                              </div>

                              <ConsoleLogo />

                              {/* Console Log Pre View */}
                              <div className="relative flex-1 min-h-0 flex flex-col">
                              <pre
                                 ref={scrollRef}
                                 data-testid="console-output"
                                 // Scrolling up stops following new output; back at the bottom, it follows again
                                 onScroll={(e) => setFollowLatest(isScrolledToBottom(e.currentTarget))}
                                 className={`flex-1 min-h-0 bg-[#0D0D0D] p-4 overflow-auto text-xs font-mono selection:bg-[#3E8ED0]/40 shadow-inner scrollbar-custom ${
                                    logWrapLines ? 'whitespace-pre-wrap break-words' : 'whitespace-pre overflow-x-auto'
                                 }`}
                              >
                                 {displayLogLines.length === 0 ? (
                                    <span className="text-neutral-500 italic">
                                       {logs ? "No logs match current filter." : (isLogsLoading ? "Connecting..." : "Waiting for output...")}
                                    </span>
                                 ) : (
                                    displayLogLines.map((line, idx) => {
                                       const isCommand = /issued (server )?command/i.test(line) || line.includes('> ');
                                       const isError = /(\bERROR\b|\bFATAL\b|Exception|Severe|Crash)/i.test(line);
                                       const isWarn = /(\bWARN\b|\bWARNING\b)/i.test(line);
                                       const isPlayer = /(joined the game|left the game)/i.test(line);
                                       const isLauncherMeta = /(Prism Launcher|version:|Launched instance|resolves to|folder is|Java path|Java is version|OS:|CPU:|RAM:|Vulkan device|OpenGL|Starting minecraft server)/i.test(line);
                                       const isInfo = /\[Server thread\/INFO\]/i.test(line) || /\[INFO\]/i.test(line);

                                       const isCurrentMatch = matchingLineIndices.length > 0 && matchingLineIndices[currentMatchIndex] === idx;
                                       const isMatch = matchingLineIndices.includes(idx);

                                       let lineStyle = "text-neutral-300";
                                       let containerStyle = "";

                                       if (logColorLines) {
                                          if (isCommand) {
                                             lineStyle = "text-[#4ADE80] font-semibold";
                                             containerStyle = "bg-[#14532D]/30 border border-emerald-800/30 px-1.5 py-0.5 rounded my-0.5";
                                          } else if (isError) {
                                             lineStyle = "text-[#F87171] font-semibold";
                                             containerStyle = "bg-[#7F1D1D]/25 border border-red-900/30 px-1.5 py-0.5 rounded my-0.5";
                                          } else if (isWarn) {
                                             lineStyle = "text-[#FBBF24]";
                                             containerStyle = "bg-[#78350F]/20 border border-amber-900/30 px-1.5 py-0.5 rounded my-0.5";
                                          } else if (isPlayer) {
                                             lineStyle = "text-[#2DD4BF] font-medium";
                                          } else if (isLauncherMeta) {
                                             lineStyle = "text-[#C084FC] font-medium";
                                          } else if (isInfo) {
                                             lineStyle = "text-[#60A5FA]";
                                          }
                                       }

                                       let matchHighlight = "";
                                       if (isCurrentMatch) {
                                          matchHighlight = " ring-2 ring-yellow-400 bg-yellow-500/20";
                                       } else if (isMatch) {
                                          matchHighlight = " bg-yellow-500/10";
                                       }

                                       let content: React.ReactNode = line;
                                       if (logSearchQuery.trim() && isMatch) {
                                          const escaped = logSearchQuery.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
                                          const parts = line.split(new RegExp(`(${escaped})`, 'gi'));
                                          content = parts.map((part, pIdx) => {
                                             if (part.toLowerCase() === logSearchQuery.toLowerCase()) {
                                                return (
                                                   <mark
                                                      key={pIdx}
                                                      className={`${
                                                         isCurrentMatch
                                                            ? 'bg-yellow-400 text-neutral-950 font-bold ring-1 ring-yellow-300'
                                                            : 'bg-yellow-500/50 text-yellow-100 font-semibold'
                                                      } rounded px-0.5 py-0`}
                                                   >
                                                      {part}
                                                   </mark>
                                                );
                                             }
                                             return part;
                                          });
                                       }

                                       return (
                                          <div
                                             key={idx}
                                             id={`log-line-${idx}`}
                                             className={`block leading-relaxed ${lineStyle} ${containerStyle}${matchHighlight}`}
                                          >
                                             {content}
                                          </div>
                                       );
                                    })
                                 )}
                              </pre>
                              {!followLatest && (
                                 <button
                                    onClick={handleJumpToLatest}
                                    className="absolute bottom-4 left-1/2 -translate-x-1/2 flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-[#3E8ED0] hover:bg-[#2B6A9E] text-white text-xs font-bold shadow-lg"
                                 >
                                    <ArrowDown className="w-3.5 h-3.5" /> Jump to latest
                                 </button>
                              )}
                              </div>

                              {/* Search and Find Row */}
                              <div className="flex items-center gap-2 bg-[#202020] border-t border-[#2C2C2C] px-4 py-2.5">
                                 <div className="relative flex-1">
                                    <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-neutral-500" />
                                    <input
                                       type="text"
                                       placeholder="Search"
                                       value={logSearchQuery}
                                       onChange={(e) => {
                                          setLogSearchQuery(e.target.value);
                                          setCurrentMatchIndex(0);
                                       }}
                                       onKeyDown={(e) => {
                                          if (e.key === "Enter") {
                                             e.preventDefault();
                                             handleFindNext();
                                          }
                                       }}
                                       className="w-full bg-[#141414] border border-[#333] pl-9 pr-24 py-1.5 rounded text-xs text-neutral-200 placeholder-neutral-500 focus:outline-none focus:border-[#3E8ED0]"
                                    />
                                    {logSearchQuery.trim() && (
                                       <span className="absolute right-3 top-1/2 -translate-y-1/2 text-[11px] text-neutral-400 font-mono select-none">
                                          {matchingLineIndices.length > 0
                                             ? `${currentMatchIndex + 1} of ${matchingLineIndices.length}`
                                             : "No match"}
                                       </span>
                                    )}
                                 </div>
                                 <button
                                    onClick={handleFindNext}
                                    disabled={matchingLineIndices.length === 0}
                                    className="px-4 py-1.5 bg-[#2D2D2D] hover:bg-[#3D3D3D] disabled:opacity-40 disabled:hover:bg-[#2D2D2D] text-neutral-200 hover:text-white border border-[#404040] rounded text-xs font-medium transition-colors select-none cursor-pointer"
                                 >
                                    Find
                                 </button>
                              </div>

                              {/* Command Input Row: off until the server takes commands (RCON up) */}
                              <div className="flex items-center bg-[#1A1A1A] p-3 gap-3 border-t border-[#2C2C2C]">
                                 {!commandsAccepted && (
                                    <span className="text-xs font-medium text-amber-500 whitespace-nowrap" role="note" data-testid="command-unavailable">
                                       {!selectedStatus?.is_running ? "Server offline" : serverStopping ? "Server stopping" : "Server starting"}
                                    </span>
                                 )}
                                 <input
                                    type="text"
                                    aria-label="Console command"
                                    placeholder={commandsAccepted ? "Type a command (whitelist, op, kick...)" : (selectedStatus?.is_running ? "Commands open once the server is up" : "Start the server to send commands")}
                                    className="flex-1 bg-[#121212] border border-[#333] px-3 py-2 rounded text-emerald-400 font-mono text-sm focus:outline-none focus:border-[#3E8ED0]"
                                    value={consoleCommand}
                                    onChange={(e) => setConsoleCommand(e.target.value)}
                                    onKeyDown={(e) => {
                                       if (e.key === 'Enter') {
                                          handleSendCommand(selectedInstance?.id || "", consoleCommand);
                                       } else if (e.key === 'ArrowUp') {
                                          e.preventDefault();
                                          if (commandHistory.length === 0) return;

                                          let nextIndex = historyIndex;
                                          if (historyIndex === -1) {
                                             setCommandDraft(consoleCommand);
                                             nextIndex = commandHistory.length - 1;
                                          } else if (historyIndex > 0) {
                                             nextIndex = historyIndex - 1;
                                          }
                                          setHistoryIndex(nextIndex);
                                          setConsoleCommand(commandHistory[nextIndex]);
                                       } else if (e.key === 'ArrowDown') {
                                          e.preventDefault();
                                          if (historyIndex === -1) return;

                                          if (historyIndex < commandHistory.length - 1) {
                                             const nextIndex = historyIndex + 1;
                                             setHistoryIndex(nextIndex);
                                             setConsoleCommand(commandHistory[nextIndex]);
                                          } else {
                                             setHistoryIndex(-1);
                                             setConsoleCommand(commandDraft);
                                          }
                                       }
                                    }}
                                    disabled={isExecuting || !commandsAccepted}
                                 />
                                 <button
                                    onClick={() => handleSendCommand(selectedInstance?.id || "", consoleCommand)}
                                    disabled={isExecuting || !commandsAccepted}
                                    className="px-4 py-2 bg-[#2D2D2D] hover:bg-[#3D3D3D] disabled:opacity-50 disabled:cursor-not-allowed rounded text-xs font-bold text-neutral-300 hover:text-white transition-colors flex items-center gap-2 border border-[#404040] cursor-pointer"
                                 >
                                    {isExecuting ? <RefreshCw className="w-3.5 h-3.5 animate-spin text-[#3E8ED0]" /> : <Terminal className="w-3.5 h-3.5" />}
                                    Send
                                 </button>
                              </div>
                           </div>
                        )}

                        {editTab === "users" && (
                           <div className="flex flex-col h-full p-8 overflow-auto scrollbar-custom text-[#E0E0E0]">
                              <div className="max-w-4xl w-full mx-auto space-y-6">
                                 {/* Header with Whitelist Toggle */}
                                 <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-2 border-b border-[#2D2D2D]">
                                    <div className="flex items-center gap-3">
                                       <div className="p-2.5 rounded-xl bg-[#3E8ED0]/10 border border-[#3E8ED0]/30 text-[#3E8ED0]">
                                          <Users className="w-6 h-6" />
                                       </div>
                                       <div>
                                          <h3 className="text-xl font-bold tracking-tight">User Management</h3>
                                          <p className="text-xs text-neutral-400">{editingBedrock ? "Manage the allowlist and operators by Xbox gamertag." : "Manage player access, whitelist gating, and operator permissions."}</p>
                                       </div>
                                    </div>

                                    {/* Whitelist (On/Off) Toggle Switch */}
                                    <div className="flex items-center gap-3 bg-[#242424] border border-[#3A3A3A] px-4 py-2.5 rounded-xl shadow-lg">
                                       <div className="flex items-center gap-2">
                                          <Shield className={`w-4 h-4 transition-colors ${usersWhitelistOn ? 'text-amber-400' : 'text-neutral-500'}`} />
                                          <div className="flex flex-col">
                                             <span className="text-xs font-bold text-neutral-200 uppercase tracking-wider">{editingBedrock ? "Allowlist" : "Whitelist"}</span>
                                             <span className="text-[10px] text-neutral-500 font-medium">Access Restriction</span>
                                          </div>
                                       </div>
                                       <button
                                          type="button"
                                          onClick={() => setUsersWhitelistOn(on => !on)}
                                          aria-label={editingBedrock ? "Toggle Allowlist" : "Toggle Whitelist"}
                                          className={`w-12 h-6 rounded-full transition-all relative outline-none focus:ring-2 focus:ring-[#3E8ED0]/40 ${usersWhitelistOn ? 'bg-amber-500 shadow-md shadow-amber-500/25' : 'bg-neutral-800 border border-neutral-700'
                                             }`}
                                       >
                                          <div className={`absolute top-1 w-4 h-4 bg-white rounded-full transition-all shadow ${usersWhitelistOn ? 'left-7' : 'left-1'
                                             }`} />
                                       </button>
                                       <span className={`px-2.5 py-0.5 rounded text-[10px] font-bold border transition-all ${usersWhitelistOn
                                             ? 'bg-amber-500/20 border-amber-500/50 text-amber-400'
                                             : 'bg-neutral-800 border-neutral-700 text-neutral-500'
                                          }`}>
                                          {usersWhitelistOn ? 'ON' : 'OFF'}
                                       </span>
                                    </div>
                                 </div>

                                 {/* Live Permission Synchronization Status Banner (#224) */}
                                 {userPermissionSync && (userPermissionSync.status === "pending_retry" || userPermissionSync.status === "restart_required") && (
                                    <div
                                       role="alert"
                                       className={`flex flex-col gap-2.5 p-4 rounded-xl border text-xs ${
                                          userPermissionSync.status === "pending_retry"
                                             ? "bg-red-500/10 border-red-500/40 text-red-200"
                                             : "bg-amber-500/10 border-amber-500/40 text-amber-200"
                                       }`}
                                    >
                                       <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                                          <div className="flex items-start gap-2.5">
                                             <AlertTriangle className={`w-4 h-4 shrink-0 mt-0.5 ${userPermissionSync.status === "pending_retry" ? "text-red-400" : "text-amber-400"}`} />
                                             <div className="space-y-1">
                                                <div className="font-bold">
                                                   {userPermissionSync.status === "pending_retry"
                                                      ? "Saved to disk — live permission sync failed"
                                                      : "Saved to disk — restart required"}
                                                </div>
                                                <p className="text-neutral-300">{userPermissionSync.summary}</p>
                                             </div>
                                          </div>
                                          {userPermissionSync.retry_recommended && selectedInstance && (
                                             <button
                                                type="button"
                                                disabled={isUsersSyncRetrying}
                                                onClick={() => retryInstanceUserSync(selectedInstance.id)}
                                                className="shrink-0 flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-red-500/20 hover:bg-red-500/30 border border-red-400/50 text-red-100 font-bold text-xs transition-all disabled:opacity-50"
                                             >
                                                <RefreshCw className={`w-3.5 h-3.5 ${isUsersSyncRetrying ? "animate-spin" : ""}`} />
                                                Retry Live Sync
                                             </button>
                                          )}
                                       </div>
                                       {userPermissionSync.failed_commands && userPermissionSync.failed_commands.length > 0 && (
                                          <ul className="pl-6 space-y-1 text-[11px] font-mono text-red-200/90 list-disc">
                                             {userPermissionSync.failed_commands.map((f, i) => (
                                                <li key={`${f.command}-${i}`}>
                                                   <span>{f.command}</span>: <span className="font-sans text-neutral-300">{f.error}</span>
                                                </li>
                                             ))}
                                          </ul>
                                       )}
                                    </div>
                                 )}

                                 {/* State Notification Banner */}
                                 {usersWhitelistOn ? (
                                    <div className="flex items-center gap-3 p-3.5 bg-amber-500/10 border border-amber-500/30 rounded-xl text-xs text-amber-300">
                                       <Shield className="w-4 h-4 text-amber-400 shrink-0" />
                                       <div>
                                          {editingBedrock
                                             ? <><span className="font-bold">Allowlist On:</span> Only allowlisted, active players below can join this server.</>
                                             : <><span className="font-bold">Whitelist Gating Active:</span> Only explicitly whitelisted and active players listed below are permitted to join this server.</>}
                                       </div>
                                    </div>
                                 ) : (
                                    <div className="flex items-center gap-3 p-3.5 bg-[#242424] border border-[#3A3A3A] rounded-xl text-xs text-neutral-400">
                                       <Users className="w-4 h-4 text-neutral-500 shrink-0" />
                                       <div>
                                          {editingBedrock
                                             ? <><span className="font-bold text-neutral-300">Allowlist Off:</span> Anyone can join. The players below are kept for when you turn the allowlist on.</>
                                             : <><span className="font-bold text-neutral-300">Standard Access Active:</span> Whitelist gating is disabled. Standard user access rules apply without whitelist gating.</>}
                                       </div>
                                    </div>
                                 )}

                                 {/* Add Player Section (Fully functional regardless of whitelist state) */}
                                 <div className="bg-[#242424] border border-[#3A3A3A] rounded-xl shadow-xl relative z-20">
                                    <div className="px-4 py-3 bg-[#2D2D2D] border-b border-[#3A3A3A] flex justify-between items-center bg-gradient-to-r from-[#2D2D2D] to-[#242424] rounded-t-xl">
                                       <span className="text-xs font-bold text-neutral-200 uppercase tracking-wider">Add Player</span>
                                    </div>
                                    <div className="p-5 space-y-4">
                                       <div className="flex gap-2">
                                          <div className="relative flex-1 group">
                                             <div className="absolute left-3 top-1/2 -translate-y-1/2 w-6 h-6 rounded bg-[#1A1A1A] border border-[#333] flex items-center justify-center overflow-hidden">
                                                {userSearchPreview ? (
                                                   <img
                                                      src={playerAvatarUrl(userSearchPreview.uuid || userSearchPreview.name, 32)}
                                                      referrerPolicy="no-referrer"
                                                      alt=""
                                                      className="w-full h-full"
                                                      onError={(e) => {
                                                         showFallbackAvatar(e.currentTarget, userSearchPreview.name, 32);
                                                      }}
                                                   />
                                                ) : (
                                                   <Users className="w-3 h-3 text-neutral-600" />
                                                )}
                                             </div>
                                             <input
                                                type="text"
                                                value={userSearchText}
                                                onFocus={() => setIsUserSearchFocused(true)}
                                                onBlur={() => setTimeout(() => setIsUserSearchFocused(false), 200)}
                                                onChange={(e) => setUserSearchText(e.target.value)}
                                                onKeyDown={(e) => {
                                                   if (e.key === 'Tab' && userSearchSuggestions.length > 0) {
                                                      e.preventDefault();
                                                      const first = userSearchSuggestions[0];
                                                      setUserSearchText(first.name);
                                                      setUserSearchPreview({ name: first.name, uuid: first.uuid || "" });
                                                      return;
                                                   }
                                                   if (e.key === 'Enter' && userSearchText.trim()) {
                                                      const targetName = userSearchPreview ? userSearchPreview.name : userSearchText.trim();
                                                      const targetUuid = userSearchPreview ? userSearchPreview.uuid : undefined;
                                                      if (!instanceUsers.some(u => u.name.toLowerCase() === targetName.toLowerCase())) {
                                                         setInstanceUsers(prev => [
                                                            ...prev,
                                                            {
                                                               name: targetName,
                                                               uuid: targetUuid,
                                                               level: 0,
                                                               is_op: false,
                                                               whitelisted: true,
                                                               active: true
                                                            }
                                                         ]);
                                                         setSeenPlayers(prev => {
                                                            if (prev.find(x => x.name.toLowerCase() === targetName.toLowerCase())) return prev;
                                                            return [{ name: targetName, uuid: targetUuid || targetName }, ...prev].slice(0, 50);
                                                         });
                                                      }
                                                      setUserSearchText("");
                                                      setUserSearchPreview(null);
                                                      setIsUserSearchFocused(false);
                                                   }
                                                }}
                                                placeholder={editingBedrock ? "Xbox gamertag..." : "Minecraft Gamertag..."}
                                                className="w-full bg-[#1A1A1A] border border-[#333] pl-12 pr-4 py-3 rounded-lg focus:outline-none focus:border-[#3E8ED0]/60 text-sm placeholder:text-neutral-700 transition-all font-medium text-neutral-200"
                                             />
                                             {isUserSearchVerifying && (
                                                <div className="absolute right-3 top-1/2 -translate-y-1/2">
                                                   <RefreshCw className="w-3.5 h-3.5 animate-spin text-neutral-600" />
                                                </div>
                                             )}
                                             {userSearchPreview && (
                                                <div className="absolute right-3 top-1/2 -translate-y-1/2 text-[10px] font-bold text-[#3E8ED0]/80 bg-[#3E8ED0]/10 px-2 py-0.5 rounded border border-[#3E8ED0]/30">
                                                   FOUND
                                                </div>
                                             )}

                                             {/* Autocomplete Dropdown (2-3 gamertags) */}
                                             {isUserSearchFocused && userSearchText.trim().length >= 1 && userSearchSuggestions.length > 0 && (
                                                <div className="absolute top-full left-0 right-0 mt-2 bg-[#1C1C1C] border-2 border-[#3E8ED0]/70 rounded-xl shadow-[0_16px_45px_rgba(0,0,0,0.95)] z-50 overflow-hidden animate-in fade-in slide-in-from-top-1 duration-150">
                                                   <div className="px-4 py-2.5 bg-[#252525] border-b border-[#353535] flex justify-between items-center text-[10px] font-bold text-neutral-300 uppercase tracking-wider">
                                                      <span className="flex items-center gap-1.5 text-[#3E8ED0]">
                                                         <Users className="w-3.5 h-3.5" />
                                                         Suggested Gamertags ({userSearchSuggestions.length})
                                                      </span>
                                                      <span className="text-neutral-500 font-normal">Click or Tab to autocomplete</span>
                                                   </div>
                                                   <div className="divide-y divide-[#2B2B2B]">
                                                      {userSearchSuggestions.map((sug: { name: string; uuid?: string }) => (
                                                         <div
                                                            key={sug.name}
                                                            onMouseDown={(e) => {
                                                               e.preventDefault();
                                                               setUserSearchText(sug.name);
                                                               setUserSearchPreview({ name: sug.name, uuid: sug.uuid || "" });
                                                               setIsUserSearchFocused(false);
                                                            }}
                                                            className="flex items-center gap-3.5 px-4 py-3 hover:bg-[#2A2A2A] cursor-pointer transition-colors group"
                                                         >
                                                            <img
                                                               src={playerAvatarUrl(sug.uuid || sug.name, 32)}
                                                               alt=""
                                                               className="w-7 h-7 rounded-md border border-[#444] shadow-sm shrink-0 bg-[#141414]"
                                                               onError={(e) => {
                                                                  showFallbackAvatar(e.currentTarget, sug.name, 32);
                                                               }}
                                                            />
                                                            <div className="flex flex-col min-w-0">
                                                               <span className="text-sm font-bold text-neutral-200 group-hover:text-white truncate">
                                                                  {sug.name}
                                                               </span>
                                                               {sug.uuid && <span className="text-[10px] font-mono text-neutral-500 truncate">{sug.uuid}</span>}
                                                            </div>
                                                            <div className="ml-auto flex items-center">
                                                               <span className="text-[10px] font-bold text-[#3E8ED0] bg-[#3E8ED0]/15 px-2.5 py-1 rounded-md border border-[#3E8ED0]/30 group-hover:bg-[#3E8ED0] group-hover:text-white transition-all shadow-sm">
                                                                  Autocomplete
                                                               </span>
                                                            </div>
                                                         </div>
                                                      ))}
                                                   </div>
                                                </div>
                                             )}
                                          </div>
                                          <button
                                             onClick={() => {
                                                if (userSearchText.trim()) {
                                                   const targetName = userSearchPreview ? userSearchPreview.name : userSearchText.trim();
                                                   const targetUuid = userSearchPreview ? userSearchPreview.uuid : undefined;
                                                   if (!instanceUsers.some(u => u.name.toLowerCase() === targetName.toLowerCase())) {
                                                      setInstanceUsers(prev => [
                                                         ...prev,
                                                         {
                                                            name: targetName,
                                                            uuid: targetUuid,
                                                            level: 0,
                                                            is_op: false,
                                                            whitelisted: true,
                                                            active: true
                                                         }
                                                      ]);
                                                      setSeenPlayers(prev => {
                                                         if (prev.find(x => x.name.toLowerCase() === targetName.toLowerCase())) return prev;
                                                         return [{ name: targetName, uuid: targetUuid || targetName }, ...prev].slice(0, 50);
                                                      });
                                                   }
                                                   setUserSearchText("");
                                                   setUserSearchPreview(null);
                                                   setIsUserSearchFocused(false);
                                                }
                                             }}
                                             className="px-6 py-2 bg-[#3E8ED0] hover:bg-[#2B6A9E] rounded-lg text-sm font-bold transition-all text-white shadow-md shadow-[#3E8ED0]/15"
                                          >
                                             Add Player
                                          </button>
                                       </div>
                                       {userSearchProblem && <p role="status" className="text-xs text-amber-400 message-warning">{lookupMessage(userSearchProblem)}</p>}
                                    </div>
                                 </div>

                                 {/* Players List Table */}
                                 <div className="bg-[#242424] border border-[#3A3A3A] rounded-xl overflow-hidden shadow-xl">
                                    <div className="px-4 py-3 bg-[#2D2D2D] border-b border-[#3A3A3A] flex justify-between items-center bg-gradient-to-r from-[#2D2D2D] to-[#242424]">
                                       <span className="text-xs font-bold text-neutral-200 uppercase tracking-wider">Managed Players ({instanceUsers.length})</span>
                                    </div>

                                    {isUsersLoading ? (
                                       <div className="flex flex-col items-center justify-center py-12 gap-3">
                                          <RefreshCw className="w-8 h-8 text-[#3E8ED0] animate-spin" />
                                          <span className="text-xs text-neutral-500">Loading user lists...</span>
                                       </div>
                                    ) : instanceUsers.length === 0 ? (
                                       <div className="flex flex-col items-center justify-center py-12 text-neutral-600 text-sm gap-2">
                                          <Users className="w-8 h-8 opacity-20" />
                                          <span className="italic">No players configured on this server.</span>
                                       </div>
                                    ) : (
                                       <div className="overflow-x-auto">
                                          <table className="w-full text-left border-collapse text-xs">
                                             <thead>
                                                <tr className="border-b border-[#2D2D2D] text-[10px] font-bold text-neutral-500 uppercase tracking-wider">
                                                   <th className="px-5 py-3.5">Player</th>
                                                   <th className="px-5 py-3.5">Account Status</th>
                                                   <th className="px-5 py-3.5">{editingBedrock ? "Allowlist" : "Whitelist"}</th>
                                                   <th className="px-5 py-3.5">{editingBedrock ? "Permission" : "Operator (OP) Level"}</th>
                                                   <th className="px-5 py-3.5 text-right">Actions</th>
                                                </tr>
                                             </thead>
                                             <tbody className="divide-y divide-[#2D2D2D]">
                                                {instanceUsers.map((user, idx) => (
                                                   <tr key={user.name} className={`hover:bg-[#2A2A2A]/40 transition-colors ${user.active === false ? 'opacity-60 bg-black/20' : ''}`}>
                                                      <td className="px-5 py-3 flex items-center gap-3">
                                                         {editingBedrock ? (
                                                            // A gamertag isn't a Java account, so there's no skin to show
                                                            <div className="w-7 h-7 rounded bg-[#141414] border border-[#333] flex items-center justify-center">
                                                               <Users className="w-3.5 h-3.5 text-neutral-600" />
                                                            </div>
                                                         ) : (
                                                            <img
                                                               src={playerAvatarUrl(user.uuid || user.name, 32)}
                                                               alt=""
                                                               className="w-7 h-7 rounded bg-[#141414] border border-[#333]"
                                                               onError={(e) => {
                                                                  showFallbackAvatar(e.currentTarget, user.name, 32);
                                                               }}
                                                            />
                                                         )}
                                                         <div className="flex flex-col min-w-0">
                                                            <span className="flex items-center gap-2 min-w-0">
                                                               <span className={`text-sm font-bold truncate max-w-[14rem] ${user.active === false ? 'text-neutral-500 line-through' : 'text-neutral-200'}`} title={user.name}>{user.name}</span>
                                                               {selectedInstance && <OnlineBadge list={playerLists[selectedInstance.id]} name={user.name} />}
                                                               <BannedBadge banned={banList.isBanned(user.name)} />
                                                            </span>
                                                            {editingBedrock
                                                               ? user.xuid && <span className="text-[9px] font-mono text-neutral-600">XUID {user.xuid}</span>
                                                               : user.uuid && <span className="text-[9px] font-mono text-neutral-600">{user.uuid}</span>}
                                                         </div>
                                                      </td>
                                                      <td className="px-5 py-3">
                                                         <button
                                                            type="button"
                                                            onClick={() => {
                                                               setInstanceUsers(prev => prev.map((u, i) => i === idx ? { ...u, active: u.active === false ? true : false } : u));
                                                            }}
                                                            className={`px-3 py-1 rounded text-[10px] font-bold transition-all border ${user.active !== false
                                                                  ? 'bg-emerald-500/15 border-emerald-500/40 text-emerald-400 hover:bg-emerald-500/25'
                                                                  : 'bg-rose-500/15 border-rose-500/40 text-rose-400 hover:bg-rose-500/25'
                                                               }`}
                                                            title={user.active !== false ? "Click to deactivate player access" : "Click to activate player access"}
                                                         >
                                                            {user.active !== false ? 'ACTIVE' : 'DEACTIVATED'}
                                                         </button>
                                                      </td>
                                                      <td className="px-5 py-3">
                                                         <button
                                                            type="button"
                                                            onClick={() => {
                                                               setInstanceUsers(prev => prev.map((u, i) => i === idx ? { ...u, whitelisted: !u.whitelisted } : u));
                                                            }}
                                                            className={`px-3 py-1 rounded text-[10px] font-bold transition-all border ${user.whitelisted
                                                                  ? 'bg-amber-500/20 border-amber-500/50 text-amber-400 hover:bg-amber-500/30'
                                                                  : 'bg-neutral-800 border-neutral-700 text-neutral-500 hover:bg-neutral-700 hover:text-neutral-300'
                                                               }`}
                                                            title={editingBedrock ? "Toggle whether the player is on the allowlist" : "Toggle player whitelist eligibility"}
                                                         >
                                                            {editingBedrock
                                                               ? (user.whitelisted ? 'ALLOWLISTED' : 'NOT ALLOWLISTED')
                                                               : (user.whitelisted ? 'WHITELISTED' : 'NOT WHITELISTED')}
                                                         </button>
                                                      </td>
                                                      <td className="px-5 py-3">
                                                         <select
                                                            value={user.is_op ? (editingBedrock ? 4 : user.level) : 0}
                                                            aria-label={`Permission for ${user.name}`}
                                                            onChange={(e) => {
                                                               const val = parseInt(e.target.value);
                                                               setInstanceUsers(prev => prev.map((u, i) => i === idx ? {
                                                                  ...u,
                                                                  is_op: val > 0,
                                                                  level: val
                                                               } : u));
                                                            }}
                                                            className="w-44 bg-[#141414] border border-[#333] p-1.5 rounded text-xs text-neutral-300 focus:outline-none focus:border-[#3E8ED0]/40"
                                                         >
                                                            {editingBedrock ? (<>
                                                               {/* Bedrock has no operator levels */}
                                                               <option value={0}>Member</option>
                                                               <option value={4}>Operator</option>
                                                            </>) : (<>
                                                               <option value={0}>Standard Player (No OP)</option>
                                                               <option value={1}>Level 1: Bypass Spawn Protection</option>
                                                               <option value={2}>Level 2: Cheat Commands / Command Blocks</option>
                                                               <option value={3}>Level 3: Kick, Ban, Promote</option>
                                                               <option value={4}>Level 4: Full Operator</option>
                                                            </>)}
                                                         </select>
                                                      </td>
                                                      <td className="px-5 py-3">
                                                         <div className="flex flex-wrap justify-end gap-1.5 min-w-[96px]">
                                                         {selectedInstance && !editingBedrock && (
                                                            <PlayerRowActions
                                                               instanceId={selectedInstance.id}
                                                               name={user.name}
                                                               list={playerLists[selectedInstance.id]}
                                                               ready={!!selectedStatus?.is_ready}
                                                               banned={banList.isBanned(user.name)}
                                                               onChanged={(action) => {
                                                                  fetchPlayers(selectedInstance.id);
                                                                  if (action === "ban" || action === "pardon") banList.refresh();
                                                               }}
                                                               showAlert={showAlert}
                                                               showConfirm={showConfirm}
                                                               showPrompt={showPrompt}
                                                               showSelect={showSelect}
                                                            />
                                                         )}
                                                         <button
                                                            type="button"
                                                            onClick={() => {
                                                               setInstanceUsers(prev => prev.filter((_, i) => i !== idx));
                                                            }}
                                                            className="p-1.5 bg-[#3D2525]/30 hover:bg-red-500/20 text-red-400 rounded border border-red-500/20 transition-all"
                                                            title="Remove player"
                                                         >
                                                            <Trash2 className="w-3.5 h-3.5" />
                                                         </button>
                                                         </div>
                                                      </td>
                                                   </tr>
                                                ))}
                                             </tbody>
                                          </table>
                                       </div>
                                    )}
                                 </div>

                                 {editingBedrock && (
                                    <div role="note" className="flex flex-col gap-1.5 p-3.5 bg-[#242424] border border-[#3A3A3A] rounded-xl text-xs text-neutral-400">
                                       <span>{BEDROCK_OPS_NOTE}</span>
                                       <span>{BEDROCK_NO_BAN_NOTE}</span>
                                    </div>
                                 )}

                                 {selectedInstance && !editingBedrock && (
                                    <BannedPlayers
                                       instanceId={selectedInstance.id}
                                       bans={banList.bans}
                                       loading={banList.loading}
                                       refresh={banList.refresh}
                                       showAlert={showAlert}
                                       showConfirm={showConfirm}
                                       showPrompt={showPrompt}
                                       showSelect={showSelect}
                                    />
                                 )}

                                 {/* Save Panel */}
                                 <div className="flex justify-end gap-3 pt-4 border-t border-[#3A3A3A]">
                                    <button
                                       type="button"
                                       onClick={() => fetchInstanceUsers(selectedInstance?.id || "")}
                                       className="px-5 py-2.5 rounded-lg text-neutral-400 hover:bg-[#323232] hover:text-white font-bold transition-all text-xs"
                                    >
                                       Discard Changes
                                    </button>
                                    <button
                                       type="button"
                                       onClick={() => saveInstanceUsers(selectedInstance?.id || "")}
                                       disabled={isUsersSaving || !usersLoaded}
                                       className="px-6 disabled:opacity-50 disabled:cursor-not-allowed py-2.5 bg-[#3E8ED0] hover:bg-[#2B6A9E] text-white rounded-lg font-bold text-xs shadow-md shadow-[#3E8ED0]/15 transition-all flex items-center gap-2"
                                    >
                                       {isUsersSaving ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
                                       Save User Configuration
                                    </button>
                                 </div>

                              </div>
                           </div>
                        )}

                        {shownTab === "version" && (
                           <div className="flex flex-col h-full p-8 max-w-2xl mx-auto w-full">
                              <div className="flex flex-col gap-6">
                                 <div>
                                    <h3 className="text-xl font-bold mb-2 flex items-center gap-2">
                                       <Database className="text-[#3E8ED0]" /> Minecraft Version
                                    </h3>
                                    <p className="text-neutral-400 text-sm mb-6">
                                       {editingBedrock
                                          ? "Choose which Bedrock Dedicated Server release to run, or type an exact version like 1.21.50.07 to pin it."
                                          : "Select the base version of Minecraft for this instance. This will pull the appropriate server JAR."}
                                    </p>
                                 </div>

                                 <div className="space-y-4">
                                    <label className="block text-sm font-medium text-neutral-300">Current Version</label>
                                    <div className="flex gap-2">
                                       <input
                                          type="text"
                                          className="flex-1 bg-[#141414] border border-[#3A3A3A] p-3 rounded focus:outline-none focus:border-[#3E8ED0] text-[#E0E0E0] font-mono"
                                          value={config.environment["VERSION"] || "latest"}
                                          onChange={(e) => setConfig(prev => ({
                                             ...prev,
                                             environment: { ...prev.environment, VERSION: e.target.value }
                                          }))}
                                          placeholder="latest"
                                       />
                                    </div>

                                    {editingBedrock ? (
                                       <BedrockVersionOptions
                                          value={config.environment["VERSION"] || "LATEST"}
                                          onChange={(v) => setConfig(prev => ({ ...prev, environment: { ...prev.environment, VERSION: v } }))}
                                       />
                                    ) : (<>
                                    <div className="bg-[#242424] border border-[#3A3A3A] rounded-lg overflow-hidden h-72 flex flex-col">
                                       <div className="p-3 bg-[#2D2D2D] border-b border-[#3A3A3A] flex justify-between items-center">
                                          <span className="text-xs font-bold text-neutral-400 uppercase tracking-widest">Available Versions</span>
                                          <div className="text-[10px] bg-emerald-500/10 text-emerald-400 px-2 py-0.5 rounded border border-emerald-500/20">Official Manifest</div>
                                       </div>
                                       <div className="overflow-auto flex-1">
                                          {mcVersions.length === 0 && versionsError && !isVersionsLoading ? (
                                             <VersionsError message={versionsError} retry={fetchMcVersions} />
                                          ) : mcVersions.length === 0 ? (
                                             <div className="p-8 text-center text-neutral-500 italic">Loading versions...</div>
                                          ) : (
                                             mcVersions.slice(0, 50).map((v: any) => (
                                                <div
                                                   key={v.id}
                                                   onClick={() => handleVersionClick(v.id)}
                                                   className={`px-4 py-2.5 flex items-center justify-between cursor-pointer border-b border-[#2D2D2D] transition-colors ${config.environment["VERSION"] === v.id ? 'bg-[#3E8ED0]/20 text-[#3E8ED0]' : 'hover:bg-[#2D2D2D]'}`}
                                                >
                                                   <span className="font-mono text-sm">{v.id}</span>
                                                   <span className={`text-[10px] px-2 py-0.5 rounded uppercase font-bold ${v.type === 'release' ? 'bg-emerald-500/20 text-emerald-400' : 'bg-orange-500/20 text-orange-400'}`}>
                                                      {v.type}
                                                   </span>
                                                </div>
                                             ))
                                          )}
                                       </div>
                                    </div>
                                    <p className="text-xs text-neutral-500 mt-2">Showing the 50 most recent versions from Mojang manifest.</p>
                                    </>)}
                                 </div>
                              </div>
                           </div>
                        )}

                        {shownTab === "loader" && (
                           <div className="flex flex-col h-full p-8 max-w-2xl mx-auto w-full overflow-auto scrollbar-custom">
                              <div className="flex flex-col gap-6 text-neutral-300">
                                 <div>
                                    <h3 className="text-xl font-bold mb-2 flex items-center gap-2">
                                       <Cpu className="text-[#3E8ED0]" /> Mod Loader
                                    </h3>
                                    <p className="text-neutral-400 text-sm">Choose how Minecraft should load its mods. Vanilla has no mod support.</p>
                                 </div>

                                 <div className="grid grid-cols-2 gap-4">
                                    {[
                                       { id: "VANILLA", name: "Vanilla", icon: Gamepad2, desc: "Standard Minecraft experience" },
                                       { id: "FABRIC", name: "Fabric", icon: Cpu, desc: "Lightweight and modular" },
                                       { id: "FORGE", name: "Forge", icon: Settings, desc: "Traditional and powerful" },
                                       { id: "QUILT", name: "Quilt", icon: RefreshCw, desc: "The open community loader" },
                                       { id: "NEOFORGE", name: "NeoForge", icon: Layers, desc: "Modern community fork" },
                                       { id: "PAPER", name: "Paper", icon: FileText, desc: "Fast server for Spigot/Bukkit plugins" },
                                       { id: "PURPUR", name: "Purpur", icon: Box, desc: "Paper fork with extra gameplay options" },
                                       { id: "FOLIA", name: "Folia", icon: Cpu, desc: "Multithreaded Paper fork for big servers" }
                                    ].map((l) => (
                                       <div
                                          key={l.id}
                                          onClick={() => setConfig(prev => {
                                             const environment: Record<string, string> = { ...prev.environment, TYPE: l.id };
                                             // Geyser can't run on every server type
                                             if (environment[CROSSPLAY_ENV] === "true" && !supportsCrossplay(l.id)) environment[CROSSPLAY_ENV] = "false";
                                             return { ...prev, environment };
                                          })}
                                          className={`p-4 rounded-lg border-2 cursor-pointer transition-all ${config.environment["TYPE"] === l.id ? 'border-[#3E8ED0] bg-[#3E8ED0]/10' : 'border-[#333] hover:border-[#444] bg-[#222]'}`}
                                       >
                                          <div className="flex items-center gap-3 mb-2">
                                             <l.icon className={`w-5 h-5 ${config.environment["TYPE"] === l.id ? 'text-[#3E8ED0]' : 'text-neutral-500'}`} />
                                             <span className="font-bold">{l.name}</span>
                                          </div>
                                          <p className="text-xs text-neutral-500 leading-tight">{l.desc}</p>
                                       </div>
                                    ))}
                                 </div>

                                 <CrossplayCard
                                    environment={config.environment}
                                    onChange={(environment) => setConfig(prev => ({ ...prev, environment }))}
                                 />

                                 {config.environment["TYPE"] !== "VANILLA" && (
                                    <>
                                       <div className="bg-amber-500/10 border border-amber-500/30 p-4 rounded-lg flex items-start gap-2.5 text-xs text-amber-400">
                                          <AlertCircle className="w-4 h-4 mt-0.5 flex-shrink-0" />
                                          <p>Warning: Changing the mod loader type or version may cause existing mods to stop loading or fail to start. Ensure your mods are compatible with the selected loader and version.</p>
                                       </div>

                                       {config.environment["TYPE"] === "FOLIA" && (
                                          <div role="note" className="bg-amber-500/10 border border-amber-500/30 p-4 rounded-lg flex items-start gap-2.5 text-xs text-amber-400">
                                             <AlertCircle className="w-4 h-4 mt-0.5 flex-shrink-0" />
                                             <p>
                                                {FOLIA_WARNING}
                                                {!isLoaderLoading && loaderVersions.length === 0 && ` Folia has no builds for Minecraft ${config.environment["VERSION"] || "latest"}; pick a version it supports (1.19.4 or newer).`}
                                             </p>
                                          </div>
                                       )}

                                       <div className="bg-[#242424] border border-[#3A3A3A] rounded-lg overflow-hidden h-60 flex flex-col">
                                          <div className="grid grid-cols-2 px-4 py-2.5 border-b border-[#3A3A3A] bg-[#2D2D2D] text-[10px] font-bold text-neutral-400 uppercase tracking-widest">
                                             <div>Loader Version</div>
                                             <div className="text-right">Status</div>
                                          </div>
                                          <div className="flex-1 overflow-auto relative">
                                             {isLoaderLoading ? (
                                                <div className="absolute inset-0 flex items-center justify-center bg-[#0F0F0F]/50">
                                                   <div className="flex flex-col items-center gap-3">
                                                      <RefreshCw className="w-5 h-5 text-[#3E8ED0] animate-spin" />
                                                      <span className="text-[10px] text-neutral-500">Scanning versions...</span>
                                                   </div>
                                                </div>
                                             ) : (
                                                <div className="divide-y divide-[#1A1A1A]">
                                                   <div
                                                      onClick={() => setConfig(prev => {
                                                         const environment = { ...prev.environment };
                                                         delete environment[loaderVersionKey(environment["TYPE"])];
                                                         return { ...prev, environment };
                                                      })}
                                                      className={`grid grid-cols-2 px-4 py-2 text-sm cursor-pointer transition-all ${(!config.environment[loaderVersionKey(config.environment["TYPE"])] || config.environment[loaderVersionKey(config.environment["TYPE"])] === 'latest') ? 'bg-[#3E8ED0]/20 text-[#3E8ED0] border-l-2 border-l-[#3E8ED0]' : 'text-neutral-400 hover:bg-[#222]'}`}
                                                   >
                                                      <div className="font-bold italic">Latest Recommended</div>
                                                      <div className="text-right text-[10px] opacity-60">AUTO</div>
                                                   </div>
                                                   {loaderVersions.map((lv) => (
                                                      <div
                                                         key={lv.id}
                                                         onClick={() => setConfig(prev => ({
                                                            ...prev,
                                                            environment: { ...prev.environment, [loaderVersionKey(prev.environment["TYPE"])]: lv.id }
                                                         }))}
                                                         className={`grid grid-cols-2 px-4 py-2 text-sm font-mono cursor-pointer transition-all ${config.environment[loaderVersionKey(config.environment["TYPE"])] === lv.id ? 'bg-[#3E8ED0]/20 text-[#3E8ED0] border-l-2 border-l-[#3E8ED0]' : 'text-neutral-400 hover:bg-[#222]'}`}
                                                      >
                                                         <div>{lv.id}</div>
                                                         <div className="text-right">
                                                            <span className={`text-[10px] px-1.5 py-0.5 rounded ${lv.stable ? 'bg-emerald-500/10 text-emerald-500 border border-emerald-500/20' : 'bg-amber-500/10 text-amber-500 border border-amber-500/20'}`}>
                                                               {lv.stable ? 'STABLE' : 'UNSTABLE'}
                                                            </span>
                                                         </div>
                                                      </div>
                                                   ))}
                                                </div>
                                             )}
                                          </div>
                                       </div>
                                    </>
                                 )}
                              </div>
                           </div>
                        )}

                        {shownTab === "properties" && (
                           <div className="flex flex-col h-full p-10 overflow-auto animate-in fade-in slide-in-from-bottom-4 duration-300">
                              <div className="max-w-2xl mx-auto w-full space-y-8">
                                 <div>
                                    <div className="flex items-center gap-3 mb-2">
                                       <Settings className="w-8 h-8 text-[#3E8ED0]" />
                                       <h3 className="text-2xl font-bold text-white">Server Settings</h3>
                                    </div>
                                    <p className="text-neutral-500 text-sm">
                                       Common <span className="font-mono text-neutral-400">server.properties</span> settings. Isopod keeps them in the server's
                                       environment, so they aren't overwritten when it starts. For anything else, edit the file in the Files tab.
                                    </p>
                                    <p className="text-amber-500/80 text-sm font-medium mt-2" role="note">
                                       {selectedStatus?.is_running
                                          ? "The server is running. Saving restarts it to apply these settings."
                                          : "Click Save to keep your changes. They apply the next time the server starts."}
                                    </p>
                                 </div>
                                 {instanceProperties?.id === selectedId ? (
                                    <ServerPropertiesForm
                                       fields={instanceProperties.fields}
                                       // The compose file holds `$` as `$$`; the form shows and takes the plain text
                                       values={Object.fromEntries(instanceProperties.fields
                                          .filter(f => config.environment[f.env] !== undefined)
                                          .map(f => [f.env, config.environment[f.env].replace(/\$\$/g, "$")]))}
                                       current={instanceProperties.current}
                                       errors={editPropertyErrors}
                                       onChange={(env, value) => setConfig(prev => ({ ...prev, environment: { ...prev.environment, [env]: value.replace(/\$/g, "$$$$") } }))}
                                    />
                                 ) : (
                                    <div className="flex items-center gap-2 text-sm text-neutral-500"><RefreshCw className="w-4 h-4 animate-spin" /> Loading settings…</div>
                                 )}
                              </div>
                           </div>
                        )}

                        {editTab === "backups" && selectedId && (
                           <BackupsPanel
                              key={selectedId}
                              instanceId={selectedId}
                              isRunning={!!selectedStatus?.is_running}
                              failure={selectedStatus?.backup_failure}
                              disk={diskSpace?.disks.find(d => d.name === "backups") || diskSpace?.disks[0]}
                              onBackedUp={() => fetchStatus(selectedId)}
                              showAlert={showAlert}
                              showConfirm={showConfirm}
                           />
                        )}

                        {shownTab === "modpack" && selectedId && (
                           <ModpackPanel
                              key={selectedId}
                              instanceId={selectedId}
                              isRunning={!!selectedStatus?.is_running}
                              showAlert={showAlert}
                              onUpdated={(result) => handleModpackUpdated(selectedId, result)}
                           />
                        )}

                        {shownTab === "world" && (
                           <div className="flex flex-col h-full p-10 overflow-auto animate-in fade-in slide-in-from-bottom-4 duration-300">
                              <div className="max-w-2xl mx-auto w-full space-y-10">
                                 <div>
                                    <div className="flex items-center gap-3 mb-2">
                                       <Globe className="w-8 h-8 text-[#3E8ED0]" />
                                       <h3 className="text-2xl font-bold text-white">World Settings</h3>
                                    </div>
                                    <p className="text-neutral-500 text-sm">Configure your world generation and core gameplay settings.
                                       <span className="text-amber-500/80 ml-1 font-medium">Note: Most changes require a server restart.</span></p>
                                 </div>

                                 <div className="grid grid-cols-1 gap-8">
                                    <div className="space-y-3">
                                       <label className="text-[10px] font-bold text-neutral-500 uppercase tracking-widest pl-1">World Seed</label>
                                       <div className="relative group">
                                          <input
                                             type="text"
                                             value={config.environment[worldEnv.seed] || ""}
                                             onChange={(e) => setConfig(prev => ({
                                                ...prev,
                                                environment: { ...prev.environment, [worldEnv.seed]: e.target.value }
                                             }))}
                                             placeholder="Random Seed"
                                             className="w-full bg-[#0F0F0F] border border-[#333] p-4 rounded-xl focus:outline-none focus:border-[#3E8ED0] text-sm font-mono text-white transition-all group-hover:border-[#444]"
                                          />
                                       </div>
                                       <p className="text-[10px] text-neutral-600 pl-1 italic">Used for terrain generation. Changing this won't alter already generated terrain.</p>
                                    </div>

                                    <div className="grid grid-cols-2 gap-8">
                                       <div className="space-y-3">
                                          <label className="text-[10px] font-bold text-neutral-500 uppercase tracking-widest pl-1">Level Type</label>
                                          <select
                                             value={config.environment["LEVEL_TYPE"] || "DEFAULT"}
                                             onChange={(e) => setConfig(prev => ({
                                                ...prev,
                                                environment: { ...prev.environment, LEVEL_TYPE: e.target.value }
                                             }))}
                                             className="w-full bg-[#0F0F0F] border border-[#333] p-4 rounded-xl focus:outline-none focus:border-[#3E8ED0] text-sm text-neutral-300 appearance-none transition-all hover:border-[#444]"
                                          >
                                             {editingBedrock ? (
                                                BEDROCK_LEVEL_TYPES.map(t => <option key={t.id} value={t.id}>{t.name}</option>)
                                             ) : (
                                                <>
                                                   <option value="DEFAULT">Default</option>
                                                   <option value="FLAT">Flat</option>
                                                   <option value="LARGEBIOMES">Large Biomes</option>
                                                   <option value="AMPLIFIED">Amplified</option>
                                                   <option value="BUFFET">Buffet</option>
                                                </>
                                             )}
                                          </select>
                                       </div>
                                       {!editingBedrock && (
                                       <div className="space-y-3">
                                          <label className="text-[10px] font-bold text-neutral-500 uppercase tracking-widest pl-1">Structures</label>
                                          <button
                                             onClick={() => setConfig(prev => ({
                                                ...prev,
                                                environment: { ...prev.environment, GENERATE_STRUCTURES: prev.environment["GENERATE_STRUCTURES"] === "false" ? "true" : "false" }
                                             }))}
                                             className={`w-full flex items-center justify-between p-4 rounded-xl border transition-all ${config.environment["GENERATE_STRUCTURES"] !== "false" ? 'bg-emerald-500/5 border-emerald-500/20 text-emerald-400' : 'bg-red-500/5 border-red-500/20 text-red-400'}`}
                                          >
                                             <span className="text-sm font-bold uppercase tracking-wider">{config.environment["GENERATE_STRUCTURES"] !== "false" ? 'Enabled' : 'Disabled'}</span>
                                             {config.environment["GENERATE_STRUCTURES"] !== "false" ? <Check className="w-5 h-5" /> : <X className="w-5 h-5" />}
                                          </button>
                                       </div>
                                       )}
                                    </div>
                                 </div>

                                 <div className="bg-[#2D2D2D] border border-[#3A3A3A] p-6 rounded-2xl flex gap-5 items-start shadow-xl">
                                    <div className="p-2 bg-amber-500/10 rounded-lg text-amber-500">
                                       <AlertCircle className="w-6 h-6" />
                                    </div>
                                    <div className="space-y-2">
                                       <h4 className="font-bold text-neutral-200">World Management Info</h4>
                                       <p className="text-xs text-neutral-500 leading-relaxed">
                                          Seed and Level Type only take effect during initial world creation. To generate a completely
                                          new world with these settings, you may need to delete the <span className="font-mono text-neutral-400 bg-black/30 px-1 rounded">world</span> folder
                                          in the instance files.
                                       </p>
                                    </div>
                                 </div>
                              </div>
                           </div>
                        )}
                        {shownTab === "mods" && editingBedrock && selectedId && (
                           <BedrockAddonsPanel kind="behavior" instanceId={selectedId} isRunning={!!selectedStatus?.is_running} showAlert={showAlert} showConfirm={showConfirm} />
                        )}

                        {shownTab === "mods" && !editingBedrock && (
                           <div className="flex flex-col h-full overflow-hidden bg-[#1E1E1E]">
                              {modListView === "list" ? (
                                 /* PRISM LAUNCHER STYLE MOD CONSOLE VIEW */
                                 <div className="flex flex-col h-full bg-[#1A1A1A] text-neutral-200 select-none">
                                    {/* Hidden file input for "Add File" */}
                                    <input
                                       type="file"
                                       ref={modFileInputRef}
                                       accept=".jar,.zip,.disabled"
                                       onChange={handleModUpload}
                                       className="hidden"
                                    />

                                    {/* Top Header */}
                                    <div className="px-5 py-3 border-b border-[#2C2C2C] bg-[#222222] flex items-center justify-between">
                                       <h3 className="text-base font-bold text-white flex items-center gap-2">
                                          {isPluginServer ? "Plugins" : "Mods"} ({installedModCount} installed{pendingModCount > 0 ? `, ${pendingModCount} pending` : ""})
                                          {isInstanceModsLoading && <RefreshCw className="w-3.5 h-3.5 animate-spin text-[#3E8ED0]" />}
                                          <span className="text-[11px] font-normal text-neutral-500">Changes here apply right away; no need to Save.</span>
                                       </h3>
                                       {selectedMods.length > 1 && (
                                          <div className="flex items-center gap-2 text-xs" data-testid="mod-selection-count">
                                             <span className="font-semibold text-[#3E8ED0]">{selectedMods.length} mods selected</span>
                                             <button
                                                onClick={clearModSelection}
                                                className="text-neutral-500 hover:text-white transition-colors"
                                             >
                                                Clear
                                             </button>
                                          </div>
                                       )}
                                    </div>

                                    {/* Main Content: Split Table (Left) + Action Sidebar (Right) */}
                                    <div className="flex-1 flex overflow-hidden p-3 gap-3">
                                       {/* Left Panel: Table & Bottom Search */}
                                       <div className="flex-1 flex flex-col min-w-0 bg-[#1E1E1E] border border-[#2D2D2D] rounded">
                                          {/* Table Container */}
                                          <div
                                             className="flex-1 overflow-auto scrollbar-custom"
                                             onClick={(e) => { if (e.target === e.currentTarget) clearModSelection(); }}
                                          >
                                             <table className="w-full text-left border-collapse table-fixed">
                                                <thead>
                                                   <tr className="bg-[#262626] border-b border-[#333333] text-[11px] font-bold text-neutral-400 sticky top-0 z-10 select-none">
                                                      <th className="px-2 py-2 w-16 text-center">Enable</th>
                                                      <th className="px-2 py-2 w-14 text-center">Image</th>
                                                      <th className="px-3 py-2">Name</th>
                                                      <th className="px-3 py-2 w-28">Version</th>
                                                      <th className="px-3 py-2 w-36">Last Modified</th>
                                                   </tr>
                                                </thead>
                                                <tbody className="divide-y divide-[#282828]">
                                                   {filteredInstanceMods.length === 0 ? (
                                                      <tr>
                                                         <td colSpan={5} className="py-16 text-center text-neutral-500 italic text-xs">
                                                            {instanceMods.length === 0
                                                               ? 'No mods installed. Click "Download Mods" or "Add File" to install mods.'
                                                               : 'No mods match your search filter.'}
                                                         </td>
                                                      </tr>
                                                   ) : (
                                                      filteredInstanceMods.map((mod) => {
                                                         const isSelected = selectedModKeys.includes(modKey(mod));
                                                         const meta = installedModsMeta.find((m: any) => 
                                                            m.id?.toLowerCase() === mod.id?.toLowerCase() || 
                                                            m.requested_id?.toLowerCase() === mod.id?.toLowerCase()
                                                         );
                                                         const cached = modMetaCache[mod.id.toLowerCase()] || modMetaCache[mod.name.toLowerCase()];

                                                         // Resolving icon: mod.icon_url, cached icon, or meta icon
                                                         const displayIcon = mod.icon_url || cached?.icon_url || meta?.icon_url;

                                                         // Resolving clean name: strictly the mod name, NO trailing version and NO filename underneath
                                                         let displayName = meta?.name || cached?.name || mod.name || mod.id;
                                                         displayName = displayName.replace(/\.jar(\.disabled)?$/i, '');
                                                         displayName = displayName.replace(/[-_vV]?\d+(\.\d+)+.*$/, '');
                                                         displayName = displayName.replace(/[-_]\d+.*$/, '').trim();
                                                         if (!displayName) displayName = mod.name || mod.id;
                                                         if (displayName.includes('-') || displayName.includes('_')) {
                                                            displayName = displayName.split(/[-_]/).map((w: string) => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
                                                         }

                                                         // Resolving version
                                                         let displayVersion = mod.version && mod.version !== "-" ? mod.version : (cached?.latest_version || meta?.latest_version || "-");
                                                         if (displayVersion === "-") {
                                                            const vm = mod.filename.replace(/\.jar(\.disabled)?$/i, '').match(/[-_vV](\d+(\.\d+).*)$/);
                                                            if (vm) displayVersion = vm[1];
                                                         }

                                                         return (
                                                            <tr
                                                               key={mod.filename || mod.id}
                                                               onClick={(e) => handleModRowClick(e, mod)}
                                                               onContextMenu={(e) => handleModRowContextMenu(e, mod)}
                                                               onDoubleClick={() => toggleMods([mod], !mod.enabled)}
                                                               aria-selected={isSelected}
                                                               className={`cursor-pointer transition-colors text-xs ${
                                                                  isSelected
                                                                     ? 'bg-[#3E8ED0]/25 text-white shadow-[inset_3px_0_0_#3E8ED0]'
                                                                     : 'hover:bg-[#252525] text-neutral-300'
                                                               } ${!mod.enabled ? (isSelected ? 'text-neutral-400' : 'opacity-50 text-neutral-500') : ''}`}
                                                            >
                                                               {/* Enable Checkbox */}
                                                               <td className="px-2 py-2 text-center" onClick={(e) => e.stopPropagation()}>
                                                                  <input
                                                                     type="checkbox"
                                                                     checked={mod.enabled}
                                                                     onChange={(e) => toggleMods([mod], e.target.checked)}
                                                                     className="rounded border-[#444] bg-[#181818] accent-[#3E8ED0] w-4 h-4 cursor-pointer"
                                                                  />
                                                               </td>

                                                               {/* Mod Thumbnail Image */}
                                                               <td className="px-2 py-2 text-center">
                                                                  <div className="w-8 h-8 rounded bg-[#2A2A2A] border border-[#383838] overflow-hidden flex items-center justify-center mx-auto shadow-sm">
                                                                     {displayIcon ? (
                                                                        <img src={displayIcon} alt="" className="w-full h-full object-cover" />
                                                                     ) : (
                                                                        <Box className="w-4 h-4 text-neutral-500" />
                                                                     )}
                                                                  </div>
                                                               </td>

                                                               {/* Name (Clean name ONLY) */}
                                                               <td className="px-3 py-2 min-w-0">
                                                                  <div className="flex items-center gap-1.5 min-w-0">
                                                                     <span className={`font-semibold truncate ${isSelected ? 'text-white' : mod.enabled ? 'text-neutral-100' : 'text-neutral-400'}`} title={displayName}>
                                                                        {displayName}
                                                                     </span>
                                                                     {mod.source === "pending" && (
                                                                        <span className="text-[9px] font-bold text-amber-400 bg-amber-500/10 px-1.5 py-0.5 rounded border border-amber-500/20 whitespace-nowrap">
                                                                           Pending
                                                                        </span>
                                                                     )}
                                                                  </div>
                                                               </td>

                                                               {/* Version */}
                                                               <td className="px-3 py-2 font-mono text-[11px] truncate text-neutral-400" title={displayVersion}>
                                                                  {displayVersion}
                                                               </td>

                                                               {/* Last Modified */}
                                                               <td className="px-3 py-2 font-mono text-[11px] text-neutral-400 whitespace-nowrap">
                                                                  {mod.source === "pending" ? (
                                                                     <span className="text-amber-400 font-semibold bg-amber-400/10 px-1.5 py-0.5 rounded border border-amber-400/20 text-[10px]">
                                                                        Installing...
                                                                     </span>
                                                                  ) : (
                                                                     mod.modified_str || "-"
                                                                  )}
                                                               </td>
                                                            </tr>
                                                         );
                                                      })
                                                   )}
                                                </tbody>
                                             </table>
                                          </div>

                                          {/* Bottom Search Bar */}
                                          <div className="px-3 py-2 border-t border-[#2D2D2D] bg-[#222222] flex items-center gap-2">
                                             <span className="text-xs font-semibold text-neutral-400">Search</span>
                                             <div className="relative flex-1 max-w-sm">
                                                <input
                                                   type="text"
                                                   value={modFilterQuery}
                                                   onChange={(e) => setModFilterQuery(e.target.value)}
                                                   placeholder=""
                                                   className="w-full bg-[#161616] border border-[#333] px-2.5 py-1 rounded text-xs text-neutral-200 focus:outline-none focus:border-[#3E8ED0]"
                                                />
                                                {modFilterQuery && (
                                                   <button
                                                      onClick={() => setModFilterQuery("")}
                                                      className="absolute right-2 top-1/2 -translate-y-1/2 text-neutral-500 hover:text-white text-xs font-bold"
                                                   >
                                                      ×
                                                   </button>
                                                )}
                                             </div>
                                          </div>
                                       </div>

                                       {/* Right Panel: Prism Launcher Action Sidebar */}
                                       <div className="w-44 flex flex-col gap-1.5 flex-shrink-0 select-none">
                                          <button
                                             onClick={() => setModListView("search")}
                                             className="w-full text-left px-3 py-1.5 rounded text-xs font-medium bg-[#2A2A2A] hover:bg-[#343434] text-neutral-200 border border-[#383838] transition-colors"
                                          >
                                             {isPluginServer ? "Download Plugins" : "Download Mods"}
                                          </button>

                                          <button
                                             onClick={handleCheckUpdatesAndSyncMods}
                                             className="w-full text-left px-3 py-1.5 rounded text-xs font-medium bg-[#2A2A2A] hover:bg-[#343434] text-neutral-200 border border-[#383838] transition-colors flex items-center justify-between"
                                          >
                                             <span>Check for Updates</span>
                                             {isInstanceModsLoading && <RefreshCw className="w-3 h-3 animate-spin text-[#3E8ED0]" />}
                                          </button>

                                          <button
                                             disabled
                                             className="w-full text-left px-3 py-1.5 rounded text-xs font-medium text-neutral-600 bg-[#222222] border border-[#2A2A2A] cursor-not-allowed"
                                          >
                                             Change Version
                                          </button>

                                          <button
                                             onClick={() => modFileInputRef.current?.click()}
                                             className="w-full text-left px-3 py-1.5 rounded text-xs font-medium bg-[#2A2A2A] hover:bg-[#343434] text-neutral-200 border border-[#383838] transition-colors"
                                          >
                                             Add File
                                          </button>

                                          <div className="h-px bg-[#303030] my-1" />

                                          <button
                                             disabled={selectedMods.length === 0}
                                             onClick={() => deleteMods(selectedMods)}
                                             className={`w-full text-left px-3 py-1.5 rounded text-xs font-medium transition-colors ${selectedMods.length > 0
                                                   ? 'bg-[#2A2A2A] hover:bg-red-950/40 text-neutral-200 hover:text-red-400 border border-[#383838] hover:border-red-900/50'
                                                   : 'text-neutral-600 bg-[#222222] border border-[#2A2A2A] cursor-not-allowed'
                                                }`}
                                          >
                                             {selectedMods.length > 1 ? `Remove (${selectedMods.length})` : 'Remove'}
                                          </button>

                                          <button
                                             disabled={selectedDisabledMods.length === 0}
                                             onClick={() => toggleMods(selectedDisabledMods, true)}
                                             className={`w-full text-left px-3 py-1.5 rounded text-xs font-medium transition-colors ${selectedDisabledMods.length > 0
                                                   ? 'bg-[#2A2A2A] hover:bg-[#343434] text-neutral-200 border border-[#383838]'
                                                   : 'text-neutral-600 bg-[#222222] border border-[#2A2A2A] cursor-not-allowed'
                                                }`}
                                          >
                                             {selectedMods.length > 1 ? `Enable (${selectedDisabledMods.length})` : 'Enable'}
                                          </button>

                                          <button
                                             disabled={selectedEnabledMods.length === 0}
                                             onClick={() => toggleMods(selectedEnabledMods, false)}
                                             className={`w-full text-left px-3 py-1.5 rounded text-xs font-medium transition-colors ${selectedEnabledMods.length > 0
                                                   ? 'bg-[#2A2A2A] hover:bg-[#343434] text-neutral-200 border border-[#383838]'
                                                   : 'text-neutral-600 bg-[#222222] border border-[#2A2A2A] cursor-not-allowed'
                                                }`}
                                          >
                                             {selectedMods.length > 1 ? `Disable (${selectedEnabledMods.length})` : 'Disable'}
                                          </button>

                                          <div className="h-px bg-[#303030] my-1" />

                                          <button
                                             disabled={!selectedModHomepage}
                                             onClick={() => openModHomepage(selectedModHomepage)}
                                             title={selectedMod && !selectedModHomepage ? "No valid HTTP/HTTPS homepage URL for this mod" : undefined}
                                             className={`w-full text-left px-3 py-1.5 rounded text-xs font-medium transition-colors ${selectedModHomepage
                                                   ? 'bg-[#2A2A2A] hover:bg-[#343434] text-neutral-200 border border-[#383838]'
                                                   : 'text-neutral-600 bg-[#222222] border border-[#2A2A2A] cursor-not-allowed'
                                                }`}
                                          >
                                             View Homepage
                                          </button>

                                          <button
                                             onClick={exportModsList}
                                             className="w-full text-left px-3 py-1.5 rounded text-xs font-medium bg-[#2A2A2A] hover:bg-[#343434] text-neutral-200 border border-[#383838] transition-colors"
                                          >
                                             Export List
                                          </button>

                                          <div className="h-px bg-[#303030] my-1" />

                                          <button
                                             onClick={() => {
                                                setEditTab("files");
                                                fetchFileList(selectedId, "data/mods");
                                             }}
                                             className="w-full text-left px-3 py-1.5 rounded text-xs font-medium bg-[#2A2A2A] hover:bg-[#343434] text-neutral-200 border border-[#383838] transition-colors"
                                          >
                                             View Folder
                                          </button>

                                          <button
                                             onClick={() => {
                                                setEditTab("files");
                                                fetchFileList(selectedId, "data/config");
                                             }}
                                             className="w-full text-left px-3 py-1.5 rounded text-xs font-medium bg-[#2A2A2A] hover:bg-[#343434] text-neutral-200 border border-[#383838] transition-colors"
                                          >
                                             View Configs
                                          </button>
                                       </div>
                                    </div>
                                 </div>
                              ) : (
                                 /* SEARCH / DOWNLOAD VIEW */
                                 <div className="flex flex-col h-full overflow-hidden">
                                    <div className="p-4 border-b border-[#323232] bg-[#242424] flex items-center gap-4 shadow-sm">
                                       <button
                                          onClick={() => setModListView("list")}
                                          className="flex items-center gap-1.5 px-3 py-1.5 hover:bg-[#333] text-neutral-300 hover:text-white rounded border border-[#383838] transition-colors text-xs font-semibold"
                                       >
                                          <ArrowLeft className="w-4 h-4" /> Back to Mods
                                       </button>
                                       <h3 className="text-xl font-bold flex items-center gap-2">
                                          Mod Search
                                          {isModSearching && <RefreshCw className="w-4 h-4 animate-spin text-[#3E8ED0]" />}
                                       </h3>
                                       <div className="ml-auto flex rounded border border-[#383838] overflow-hidden" role="group" aria-label="Mod source">
                                          {MOD_PROVIDERS.map(p => (
                                             <button
                                                key={p.id}
                                                onClick={() => {
                                                   if (p.id === modSearchProvider) return;
                                                   setModSearchResults([]);
                                                   modResultsForRef.current = "";
                                                   setModSearchProvider(p.id);
                                                }}
                                                aria-pressed={modSearchProvider === p.id}
                                                className={`px-3 py-1.5 text-xs font-semibold transition-colors ${modSearchProvider === p.id ? 'bg-[#3E8ED0] text-white' : 'bg-[#1A1A1A] text-neutral-400 hover:text-white hover:bg-[#333]'}`}
                                             >
                                                {p.name}
                                             </button>
                                          ))}
                                       </div>
                                       <HelpButton topic="mod-search" />
                                    </div>

                                    <div className="p-6 bg-[#242424] border-b border-[#323232] flex flex-col gap-4">
                                       <div className="flex items-center gap-3">
                                          <div className="flex-1 relative group">
                                             <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-neutral-500 group-focus-within:text-[#3E8ED0] transition-colors" />
                                             <input
                                                type="text"
                                                className="w-full bg-[#1A1A1A] border border-[#3A3A3A] pl-10 pr-4 py-2 rounded focus:outline-none focus:border-[#3E8ED0] text-sm transition-all"
                                                placeholder="Search for mods..."
                                                value={modSearchQuery}
                                                onChange={(e) => setModSearchQuery(e.target.value)}
                                                onKeyDown={(e) => e.key === 'Enter' && handleModSearch()}
                                             />
                                          </div>

                                          <select
                                             className="bg-[#1A1A1A] border border-[#3A3A3A] px-3 py-2 rounded text-xs focus:outline-none focus:border-[#3E8ED0]"
                                             value={modSearchVersion}
                                             onChange={(e) => setModSearchVersion(e.target.value)}
                                          >
                                             <option value="">Any Version</option>
                                             {mcVersions.filter((v: any) => v.type === "release").slice(0, 150).map((v: any) => (
                                                <option key={v.id} value={v.id}>{v.id}</option>
                                             ))}
                                          </select>

                                          <select
                                             className="bg-[#1A1A1A] border border-[#3A3A3A] px-3 py-2 rounded text-xs focus:outline-none focus:border-[#3E8ED0]"
                                             value={modSearchLoader}
                                             onChange={(e) => setModSearchLoader(e.target.value)}
                                          >
                                             <option value="">Any Loader</option>
                                             {/* The server's own, when it isn't one of the mod loaders below */}
                                             {searchableLoader && !MOD_LOADER_FILTERS.includes(searchableLoader) && (
                                                <option value={searchableLoader}>{searchableLoader[0] + searchableLoader.slice(1).toLowerCase()}</option>
                                             )}
                                             <option value="VANILLA">Vanilla</option>
                                             <option value="FABRIC">Fabric</option>
                                             <option value="FORGE">Forge</option>
                                             <option value="QUILT">Quilt</option>
                                             <option value="NEOFORGE">NeoForge</option>
                                          </select>

                                          <button
                                             onClick={handleModSearch}
                                             className="px-6 py-2 bg-[#3E8ED0] hover:bg-[#2B6A9E] text-white rounded font-bold text-sm shadow-sm transition-all whitespace-nowrap"
                                          >
                                             Search
                                          </button>
                                       </div>
                                    </div>

                                    <div className="flex-1 overflow-auto p-4 bg-[#1E1E1E]">
                                       <div className="grid grid-cols-1 gap-2">
                                          {modSearchResults.length === 0 ? (
                                             <div className="flex flex-col items-center justify-center p-12 text-neutral-600 opacity-50">
                                                <Search className="w-12 h-12 mb-3" />
                                                <p className="text-sm font-medium text-center">{modSearchFailed ? "The search failed. Click Search to try again." : modSearchQuery ? "No mods found matching your query and filters." : "Search for something above!"}</p>
                                             </div>
                                          ) : (
                                             modSearchResults.map((res) => {
                                                const envKey = MOD_ENV_KEYS[modSearchProvider].enabled;
                                                const currentList: string = config.environment[envKey] || "";
                                                const isAdded = currentList.split(',').map(s => envModId(s.trim()).toLowerCase()).includes(res.id.toLowerCase()) || instanceMods.some(m => m.id.toLowerCase() === res.id.toLowerCase());
                                                const blockedReason = res.downloadable === false ? "The author only allows downloads through the CurseForge app, so Isopod can't install this mod." : undefined;

                                                return (
                                                   <div key={res.id} className="flex gap-4 p-3 rounded-lg border border-[#333] bg-[#222] hover:bg-[#282828] transition-colors group">
                                                      <div className="w-12 h-12 bg-[#333] rounded overflow-hidden flex-shrink-0 shadow-inner">
                                                         {res.icon_url ? <img src={res.icon_url} alt="" className="w-full h-full object-cover" /> : <Box className="w-full h-full p-2 text-neutral-600" />}
                                                      </div>
                                                      <div className="flex-1 min-w-0">
                                                         <div className="flex items-center justify-between mb-0.5">
                                                            <h5 className="font-bold text-[#E0E0E0] truncate text-sm">{res.name}</h5>
                                                            <a href={res.url} target="_blank" className="text-neutral-500 hover:text-white group-hover:block hidden"><ExternalLink className="w-3 h-3" /></a>
                                                         </div>
                                                         <p className="text-[11px] text-neutral-400 line-clamp-2 leading-relaxed mb-2">{res.summary}</p>
                                                         <div className="flex items-center justify-between">
                                                            <div className="flex flex-col gap-1">
                                                               <span className="text-[10px] text-neutral-500 font-mono">By {res.author} • {res.downloads.toLocaleString()} downloads</span>
                                                               {/* Conflict/Warning display */}
                                                               {(() => {
                                                                  const instanceLoader = getInstanceModLoader(config.environment);
                                                                  const modCats = res.categories || [];
                                                                  const hasFabric = modCats.includes("fabric");
                                                                  const hasForge = modCats.includes("forge") || modCats.includes("neoforge");

                                                                  if (instanceLoader === "FABRIC" && hasForge && !hasFabric) {
                                                                     return <div className="text-[9px] text-red-400 font-bold flex items-center gap-1"><AlertCircle className="w-3 h-3" /> Potential Forge-only mod</div>;
                                                                  }
                                                                  if ((instanceLoader === "FORGE" || instanceLoader === "NEOFORGE") && hasFabric && !hasForge) {
                                                                     return <div className="text-[9px] text-red-400 font-bold flex items-center gap-1"><AlertCircle className="w-3 h-3" /> Potential Fabric-only mod</div>;
                                                                  }
                                                                  return null;
                                                               })()}
                                                            </div>
                                                            {isAdded ? (
                                                               <div className="flex items-center gap-1 text-emerald-400 text-[10px] font-bold bg-emerald-400/10 px-2 py-0.5 rounded border border-emerald-400/20">
                                                                  <Check className="w-3 h-3" /> Added
                                                               </div>
                                                            ) : blockedReason ? (
                                                               <div title={blockedReason} className="flex items-center gap-1 text-neutral-500 text-[10px] font-bold bg-[#2A2A2A] px-2 py-0.5 rounded border border-[#383838]">
                                                                  <AlertCircle className="w-3 h-3" /> CurseForge app only
                                                               </div>
                                                            ) : (
                                                               <div className="flex gap-2">
                                                                  <button
                                                                     onClick={() => handleAddMod(res, modSearchProvider)}
                                                                     className="flex items-center gap-1.5 px-3 py-1 bg-[#222] hover:bg-[#333] text-neutral-400 hover:text-white rounded border border-[#333] transition-all text-[11px] font-bold"
                                                                  >
                                                                     <Plus className="w-3 h-3" /> Add
                                                                  </button>
                                                                  <button
                                                                     onClick={() => addWithDependencies(res, modSearchProvider)}
                                                                     title="Also installs every mod this one requires"
                                                                     className="flex items-center gap-1.5 px-3 py-1 bg-[#3E8ED0]/10 hover:bg-[#3E8ED0] text-[#3E8ED0] hover:text-white rounded border border-[#3E8ED0]/30 transition-all text-[11px] font-bold"
                                                                  >
                                                                     <RefreshCw className="w-3 h-3" /> Add with Deps
                                                                  </button>
                                                               </div>
                                                            )}
                                                         </div>
                                                      </div>
                                                   </div>
                                                );
                                             })
                                          )}
                                       </div>
                                    </div>
                                 </div>
                              )}
                           </div>
                        )}
                        {shownTab === "resource-pack" && editingBedrock && selectedId && (
                           <BedrockAddonsPanel
                              kind="resource"
                              instanceId={selectedId}
                              isRunning={!!selectedStatus?.is_running}
                              showAlert={showAlert}
                              showConfirm={showConfirm}
                              packRequired={(config.environment[BEDROCK_TEXTUREPACK_REQUIRED_ENV] || "").toLowerCase() === "true"}
                              onPackRequiredChange={(required) => setConfig(prev => ({ ...prev, environment: { ...prev.environment, [BEDROCK_TEXTUREPACK_REQUIRED_ENV]: required ? "true" : "false" } }))}
                           />
                        )}

                        {shownTab === "resource-pack" && !editingBedrock && (
                           <div className="flex flex-col h-full overflow-hidden bg-[#1E1E1E]">
                              {resourcePackListView === "list" ? (
                                 /* INSTALLED RESOURCE PACKS LIST VIEW */
                                 <div className="flex flex-col h-full">
                                    <div className="p-4 border-b border-[#323232] bg-[#242424] flex items-center justify-between">
                                       <h3 className="text-lg font-bold flex items-center gap-2">
                                          Resource Packs ({installedResourcePacksMeta.length} selected)
                                       </h3>
                                       <div className="flex gap-2">
                                          <button
                                             onClick={() => setResourcePackListView("search")}
                                             className="flex items-center gap-2 bg-[#3E8ED0] hover:bg-[#2B6A9E] text-white px-4 py-1.5 rounded text-sm font-bold transition-all"
                                          >
                                             <Plus className="w-4 h-4" /> Add Packs
                                          </button>
                                          <button
                                             onClick={fetchInstalledResourcePacksMeta}
                                             className="flex items-center gap-2 bg-[#333] hover:bg-[#444] text-white px-3 py-1.5 rounded text-sm font-bold transition-all"
                                          >
                                             <RefreshCw className={`w-4 h-4 ${isResourcePackMetaLoading ? 'animate-spin' : ''}`} /> Refresh
                                          </button>
                                       </div>
                                    </div>

                                    <div className="flex-1 overflow-x-auto p-4">
                                       <div className="bg-[#242424] border border-[#323232] rounded-lg overflow-x-auto scrollbar-custom">
                                          <table className="w-full text-left border-collapse min-w-[700px]">
                                             <thead>
                                                <tr className="bg-[#2D2D2D] border-b border-[#323232] text-[11px] font-bold text-neutral-500 uppercase tracking-widest">
                                                   <th className="px-4 py-2 w-16">Image</th>
                                                   <th className="px-4 py-2">Name</th>
                                                   <th className="px-4 py-2">Provider</th>
                                                   <th className="px-4 py-2 text-right">Actions</th>
                                                </tr>
                                             </thead>
                                             <tbody className="divide-y divide-[#323232]">
                                                {installedResourcePacksMeta.length === 0 ? (
                                                   <tr>
                                                      <td colSpan={5} className="p-12 text-center text-neutral-600 italic text-sm">
                                                         No resource packs selected. Click "Add Packs" to search!
                                                      </td>
                                                   </tr>
                                                ) : (
                                                   installedResourcePacksMeta.map((pack) => {
                                                      return (
                                                         <tr key={pack.id} className="hover:bg-[#2A2A2A] transition-colors group">
                                                            <td className="px-4 py-3">
                                                               <div className="w-10 h-10 bg-[#333] rounded overflow-hidden shadow-inner flex items-center justify-center">
                                                                  {pack.icon_url ? <img src={pack.icon_url} className="w-full h-full object-cover" /> : <Layers className="w-5 h-5 text-neutral-600" />}
                                                               </div>
                                                            </td>
                                                            <td className="px-4 py-3">
                                                               <div className="flex flex-col min-w-0">
                                                                  <span className="font-bold text-sm text-[#E0E0E0] truncate max-w-md" title={pack.name}>{pack.name}</span>
                                                                  <span className="text-[10px] text-neutral-500 truncate max-w-md">{pack.summary || "No description available"}</span>
                                                               </div>
                                                            </td>
                                                            <td className="px-4 py-3">
                                                               <span className="text-[10px] font-bold bg-[#333] px-2 py-0.5 rounded text-neutral-400 capitalize">{pack.provider}</span>
                                                            </td>
                                                            <td className="px-4 py-3 text-right">
                                                               <div className="flex justify-end gap-2 items-center">
                                                                  <a href={pack.url} target="_blank" rel="noopener noreferrer" className="p-1.5 hover:text-white text-neutral-500"><ExternalLink className="w-4 h-4" /></a>
                                                                  <button
                                                                     onClick={() => {
                                                                        const envKey = pack.provider === 'modrinth' ? 'RESOURCE_PACKS_MODRINTH' : 'RESOURCE_PACKS_CF';
                                                                        const current = (config.environment[envKey] || "").split(',').map(s => s.trim()).filter(Boolean);
                                                                        const newList = current.filter(x => x !== pack.id && x !== pack.requested_id).join(',');
                                                                        setConfig(prev => ({
                                                                           ...prev,
                                                                           environment: { ...prev.environment, [envKey]: newList }
                                                                        }));
                                                                     }}
                                                                     className="p-1.5 hover:text-red-400 text-neutral-500"
                                                                  >
                                                                     <Trash2 className="w-4 h-4" />
                                                                  </button>
                                                               </div>
                                                            </td>
                                                         </tr>
                                                      );
                                                   })
                                                )}
                                             </tbody>
                                          </table>
                                       </div>
                                    </div>

                                    <div className="p-6 bg-[#242424] border-t border-[#323232] flex items-center justify-between">
                                       <div className="flex flex-col gap-1">
                                          <div className="flex items-center gap-2">
                                             <span className="text-[10px] font-bold text-neutral-500 uppercase tracking-widest pl-1">Requirement Policy</span>
                                             <div className="flex bg-[#141414] rounded-md p-1 border border-[#333] h-[32px]">
                                                <button
                                                   onClick={() => setConfig(prev => ({
                                                      ...prev,
                                                      environment: {
                                                         ...prev.environment,
                                                         RESOURCE_PACK_ENFORCE: "FALSE",
                                                         REQUIRE_RESOURCE_PACK: "FALSE"
                                                      }
                                                   }))}
                                                   className={`px-3 rounded text-[9px] font-bold transition-all ${String(config.environment["RESOURCE_PACK_ENFORCE"]).toUpperCase() !== "TRUE" && String(config.environment["REQUIRE_RESOURCE_PACK"]).toUpperCase() !== "TRUE" ? 'bg-[#333] text-white shadow-inner' : 'text-neutral-500 hover:text-neutral-300'}`}
                                                >
                                                   SUGGESTED
                                                </button>
                                                <button
                                                   onClick={() => setConfig(prev => {
                                                      const { RESOURCE_PACK_ID: _, ...rest } = prev.environment;
                                                      const newEnv: Record<string, string> = {
                                                         ...rest,
                                                         RESOURCE_PACK_ENFORCE: "TRUE",
                                                         REQUIRE_RESOURCE_PACK: "TRUE"
                                                      };

                                                      // Automatic JSON-wrapping if missing
                                                      if (newEnv["RESOURCE_PACK_PROMPT"] && !newEnv["RESOURCE_PACK_PROMPT"].trim().startsWith('{')) {
                                                         newEnv["RESOURCE_PACK_PROMPT"] = JSON.stringify({ text: newEnv["RESOURCE_PACK_PROMPT"] });
                                                      }

                                                      return { ...prev, environment: newEnv };
                                                   })}
                                                   className={`px-3 rounded text-[9px] font-bold transition-all ${String(config.environment["RESOURCE_PACK_ENFORCE"]).toUpperCase() === "TRUE" || String(config.environment["REQUIRE_RESOURCE_PACK"]).toUpperCase() === "TRUE" ? 'bg-amber-600/20 text-amber-500 border border-amber-600/30 shadow-inner' : 'text-neutral-500 hover:text-neutral-300'}`}
                                                >
                                                   REQUIRED
                                                </button>
                                             </div>
                                          </div>
                                          <span className="text-[10px] text-neutral-600 italic">All selected packs will be automatically bundled and served to players via MCPacks.</span>
                                       </div>
                                       <div className="flex flex-col gap-2 min-w-[300px]">
                                          <label className="text-[9px] font-bold text-neutral-500 uppercase tracking-widest px-1">Bundle Install Message</label>
                                          <input
                                             type="text"
                                             value={config.environment["RESOURCE_PACK_PROMPT"] || ""}
                                             onChange={(e) => setConfig(prev => ({ ...prev, environment: { ...prev.environment, RESOURCE_PACK_PROMPT: e.target.value } }))}
                                             className="bg-[#141414] border border-[#3A3A3A] px-3 py-1.5 rounded text-xs text-neutral-400 focus:outline-none focus:border-[#3E8ED0]"
                                             placeholder="Message shown when players join"
                                          />
                                       </div>
                                    </div>
                                 </div>
                              ) : (
                                 /* SEARCH / DOWNLOAD VIEW */
                                 <div className="flex flex-col h-full overflow-hidden">
                                    <div className="p-4 border-b border-[#323232] bg-[#242424] flex items-center gap-4 shadow-sm">
                                       <button
                                          onClick={() => setResourcePackListView("list")}
                                          className="p-2 hover:bg-[#333] rounded-full transition-colors text-neutral-400 hover:text-white"
                                       >
                                          <X className="w-5 h-5" />
                                       </button>
                                       <h3 className="text-xl font-bold flex items-center gap-2">
                                          Search Resource Packs (Modrinth)
                                          {isResourcePackSearching && <RefreshCw className="w-4 h-4 animate-spin text-[#3E8ED0]" />}
                                       </h3>
                                    </div>

                                    <div className="p-6 bg-[#242424] border-b border-[#323232] flex flex-col gap-4">
                                       <div className="flex items-center gap-3">
                                          <div className="flex-1 relative group">
                                             <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-neutral-500 group-focus-within:text-[#3E8ED0] transition-colors" />
                                             <input
                                                type="text"
                                                className="w-full bg-[#1A1A1A] border border-[#3A3A3A] pl-10 pr-4 py-2 rounded focus:outline-none focus:border-[#3E8ED0] text-sm transition-all"
                                                placeholder="Search for textures, packs, assets..."
                                                value={resourcePackQuery}
                                                onChange={(e) => setResourcePackQuery(e.target.value)}
                                                onKeyDown={(e) => e.key === 'Enter' && handleResourcePackSearch(resourcePackQuery, resourcePackProvider)}
                                             />
                                          </div>

                                          <button
                                             onClick={() => handleResourcePackSearch(resourcePackQuery, resourcePackProvider)}
                                             className="px-6 py-2 bg-[#3E8ED0] hover:bg-[#2B6A9E] text-white rounded font-bold text-sm shadow-sm transition-all whitespace-nowrap"
                                          >
                                             Search
                                          </button>
                                       </div>
                                    </div>

                                    <div className="flex-1 overflow-auto p-4 bg-[#1E1E1E]">
                                       <div className="grid grid-cols-1 gap-2">
                                          {resourcePackSearchError ? (
                                             <div role="alert" className="flex flex-col items-center justify-center p-12 text-red-400 message-error gap-2 text-center">
                                                <AlertCircle className="w-10 h-10" />
                                                <p className="text-sm font-medium">Couldn't load resource packs</p>
                                                <p className="text-xs break-words max-w-md">{resourcePackSearchError}</p>
                                                {isCurseForgeKeyError(resourcePackSearchError) ? (
                                                   <button
                                                      type="button"
                                                      onClick={() => openSettings("curseforge")}
                                                      className="mt-2 px-3 py-1.5 rounded-lg bg-[#3E8ED0] hover:bg-[#2B6A9E] text-[#fff] font-bold text-xs"
                                                   >
                                                      Open CurseForge settings
                                                   </button>
                                                ) : (
                                                   <button
                                                      type="button"
                                                      onClick={() => handleResourcePackSearch(resourcePackQuery, resourcePackProvider)}
                                                      className="mt-2 px-3 py-1.5 rounded-lg bg-[#3E8ED0] hover:bg-[#2B6A9E] text-[#fff] font-bold text-xs"
                                                   >
                                                      Retry
                                                   </button>
                                                )}
                                             </div>
                                          ) : resourcePackResults.length === 0 ? (
                                             <div className="flex flex-col items-center justify-center p-12 text-neutral-600 opacity-50">
                                                <Search className="w-12 h-12 mb-3" />
                                                <p className="text-sm font-medium text-center">{resourcePackQuery ? "No packs found matching your query." : "Search for a pack above!"}</p>
                                             </div>
                                          ) : (
                                             resourcePackResults.map((res) => {
                                                const envKey = "RESOURCE_PACKS_MODRINTH";
                                                const currentList: string = config.environment[envKey] || "";
                                                const isAdded = currentList.split(',').map(s => s.trim()).includes(res.id);

                                                return (
                                                   <div key={res.id} className="flex gap-4 p-3 rounded-lg border border-[#333] bg-[#222] hover:bg-[#282828] transition-colors group">
                                                      <div className="w-12 h-12 bg-[#333] rounded overflow-hidden flex-shrink-0 shadow-inner">
                                                         {res.icon_url ? <img src={res.icon_url} alt="" className="w-full h-full object-cover" /> : <Layers className="w-full h-full p-2 text-neutral-600" />}
                                                      </div>
                                                      <div className="flex-1 min-w-0">
                                                         <div className="flex items-center justify-between mb-0.5">
                                                            <h5 className="font-bold text-[#E0E0E0] truncate text-sm">{res.name}</h5>
                                                            <a href={res.url} target="_blank" rel="noopener noreferrer" className="text-neutral-500 hover:text-white group-hover:block hidden"><ExternalLink className="w-3 h-3" /></a>
                                                         </div>
                                                         <p className="text-[11px] text-neutral-400 line-clamp-1 leading-relaxed mb-1">{res.summary}</p>
                                                         <div className="flex items-center justify-between">
                                                            <span className="text-[10px] text-neutral-500 font-mono">By {res.author} • {res.downloads.toLocaleString()} dl</span>
                                                            {isAdded ? (
                                                               <div className="flex items-center gap-1 text-emerald-400 text-[10px] font-bold bg-emerald-400/10 px-2 py-0.5 rounded border border-emerald-400/20 shadow-sm">
                                                                  <Check className="w-3 h-3" /> Added
                                                               </div>
                                                            ) : (
                                                               <button
                                                                  onClick={() => {
                                                                     const currentList: string = config.environment[envKey] || "";
                                                                     const currentItems = currentList.split(',').map(s => s.trim()).filter(Boolean);
                                                                     const newListSet = new Set([...currentItems, res.id]);
                                                                     setConfig(prev => ({
                                                                        ...prev,
                                                                        environment: { ...prev.environment, [envKey]: Array.from(newListSet).join(',') }
                                                                     }));
                                                                  }}
                                                                  className="flex items-center gap-1.5 px-4 py-1 bg-[#3E8ED0] hover:bg-[#2B6A9E] text-white rounded transition-all text-xs font-bold shadow-md"
                                                               >
                                                                  <Plus className="w-3.5 h-3.5" /> Add
                                                               </button>
                                                            )}
                                                         </div>
                                                      </div>
                                                   </div>
                                                );
                                             })
                                          )}
                                       </div>
                                    </div>
                                 </div>
                              )}
                           </div>
                        )}
                        {editTab === "files" && (
                           <div
                              className="flex flex-col h-full bg-[#1A1A1A] p-6 overflow-hidden relative select-none"
                              onContextMenu={(e) => {
                                 e.preventDefault();
                                 setFileContextMenu({ x: e.clientX, y: e.clientY, target: null });
                              }}
                              onDragOver={(e) => {
                                 e.preventDefault();
                                 if (e.dataTransfer.types.includes("Files")) {
                                    setIsExternalDragOver(true);
                                 }
                              }}
                              onDragLeave={(e) => {
                                 if (!e.currentTarget.contains(e.relatedTarget as Node)) {
                                    setIsExternalDragOver(false);
                                    setDragTargetFolder(null);
                                 }
                              }}
                              onDrop={(e) => {
                                 e.preventDefault();
                                 setIsExternalDragOver(false);
                                 setDragTargetFolder(null);
                                 if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
                                    handleUploadFileList(e.dataTransfer.files, currentFilePath);
                                 }
                              }}
                           >
                              {/* External Drag Overlay */}
                              {isExternalDragOver && (
                                 <div className="absolute inset-0 z-40 bg-[#3E8ED0]/20 border-2 border-dashed border-[#3E8ED0] rounded-xl flex flex-col items-center justify-center pointer-events-none animate-in fade-in duration-150">
                                    <Upload className="w-12 h-12 text-[#3E8ED0] mb-2" />
                                    <span className="text-lg font-bold text-white">Drop files to upload here</span>
                                    <span className="text-xs text-neutral-300 mt-1 max-w-full px-6 text-center break-all">Uploading to: {currentFilePath === "." ? "root" : currentFilePath}</span>
                                 </div>
                              )}

                              {/* Hidden File Input */}
                              <input
                                 type="file"
                                 multiple
                                 ref={fileUploadInputRef}
                                 className="hidden"
                                 onChange={(e) => {
                                    if (e.target.files && e.target.files.length > 0) {
                                       handleUploadFileList(e.target.files, currentFilePath);
                                       e.target.value = "";
                                    }
                                 }}
                              />

                              {/* Header & Breadcrumbs & Action Toolbar */}
                              <div className="flex flex-wrap justify-between items-center gap-4 mb-4">
                                 <div className="flex flex-col min-w-0">
                                    <h3 className="text-xl font-bold flex items-center gap-2 text-white">
                                       <Folder className="w-6 h-6 text-yellow-500" /> {isGlobalBrowser ? "Global Folders" : "Files"}
                                    </h3>
                                    {/* Breadcrumbs with Drop Targets */}
                                    <div className="flex items-center gap-1 text-xs text-neutral-400 mt-1 flex-wrap">
                                       <span
                                          onClick={() => fetchFileList(isGlobalBrowser ? null : selectedId, ".")}
                                          onDragOver={(e) => {
                                             e.preventDefault();
                                             e.stopPropagation();
                                             setDragTargetFolder(".");
                                          }}
                                          onDragLeave={() => {
                                             if (dragTargetFolder === ".") setDragTargetFolder(null);
                                          }}
                                          onDrop={(e) => {
                                             e.preventDefault();
                                             e.stopPropagation();
                                             setDragTargetFolder(null);
                                             if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
                                                handleUploadFileList(e.dataTransfer.files, ".");
                                             } else if (draggedFileNames && draggedFileNames.length > 0) {
                                                const sourcePaths = draggedFileNames.map(f => currentFilePath === "." ? f : `${currentFilePath}/${f}`);
                                                handleExecuteMoveOrCopy("cut", sourcePaths, ".", "fail");
                                                setDraggedFileNames(null);
                                             }
                                          }}
                                          className={`px-1.5 py-0.5 rounded cursor-pointer transition ${dragTargetFolder === "." ? 'bg-[#3E8ED0] text-white font-bold ring-2 ring-[#3E8ED0]' : 'hover:bg-[#333] hover:text-white'}`}
                                       >
                                          {isGlobalBrowser ? "isopod" : "root"}
                                       </span>
                                       {currentFilePath !== "." && currentFilePath.split('/').map((seg, i, arr) => {
                                          const segPath = arr.slice(0, i + 1).join('/');
                                          const isLast = i === arr.length - 1;
                                          return (
                                             <React.Fragment key={i}>
                                                <ChevronRight className="w-3.5 h-3.5 text-neutral-600" />
                                                <span
                                                   onClick={() => !isLast && fetchFileList(isGlobalBrowser ? null : selectedId, segPath)}
                                                   onDragOver={(e) => {
                                                      e.preventDefault();
                                                      e.stopPropagation();
                                                      setDragTargetFolder(segPath);
                                                   }}
                                                   onDragLeave={() => {
                                                      if (dragTargetFolder === segPath) setDragTargetFolder(null);
                                                   }}
                                                   onDrop={(e) => {
                                                      e.preventDefault();
                                                      e.stopPropagation();
                                                      setDragTargetFolder(null);
                                                      if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
                                                         handleUploadFileList(e.dataTransfer.files, segPath);
                                                      } else if (draggedFileNames && draggedFileNames.length > 0) {
                                                         const sourcePaths = draggedFileNames.map(f => currentFilePath === "." ? f : `${currentFilePath}/${f}`);
                                                         handleExecuteMoveOrCopy("cut", sourcePaths, segPath, "fail");
                                                         setDraggedFileNames(null);
                                                      }
                                                   }}
                                                   className={`px-1.5 py-0.5 rounded transition break-all ${isLast ? 'text-neutral-200 font-semibold cursor-default' : 'cursor-pointer hover:bg-[#333] hover:text-white'} ${dragTargetFolder === segPath ? 'bg-[#3E8ED0] text-white font-bold ring-2 ring-[#3E8ED0]' : ''}`}
                                                >
                                                   {seg}
                                                </span>
                                             </React.Fragment>
                                          );
                                       })}
                                    </div>
                                 </div>

                                 {/* Toolbar Actions */}
                                 <div className="flex items-center gap-1.5 flex-wrap">
                                    {currentFilePath !== "." && (
                                       <button
                                          onClick={() => {
                                             const parts = currentFilePath.split('/');
                                             parts.pop();
                                             const instanceId = isGlobalBrowser ? null : selectedId;
                                             fetchFileList(instanceId, parts.join('/') || ".");
                                          }}
                                          className="flex items-center gap-1.5 px-2.5 py-1.5 bg-[#2A2A2A] hover:bg-[#383838] border border-[#3A3A3A] rounded text-xs text-neutral-300 transition"
                                          title="Go to parent directory"
                                       >
                                          <ArrowLeft className="w-3.5 h-3.5" /> Back
                                       </button>
                                    )}

                                    <button
                                       onClick={() => setInlineEditing({ type: "new_file", value: "" })}
                                       className="flex items-center gap-1.5 px-2.5 py-1.5 bg-[#2A2A2A] hover:bg-[#383838] border border-[#3A3A3A] rounded text-xs text-neutral-300 hover:text-white transition"
                                       title="New File"
                                    >
                                       <FilePlus className="w-3.5 h-3.5 text-[#3E8ED0]" /> New File
                                    </button>

                                    <button
                                       onClick={() => setInlineEditing({ type: "new_folder", value: "" })}
                                       className="flex items-center gap-1.5 px-2.5 py-1.5 bg-[#2A2A2A] hover:bg-[#383838] border border-[#3A3A3A] rounded text-xs text-neutral-300 hover:text-white transition"
                                       title="New Folder"
                                    >
                                       <FolderPlus className="w-3.5 h-3.5 text-yellow-500" /> New Folder
                                    </button>

                                    <button
                                       onClick={() => fileUploadInputRef.current?.click()}
                                       className="flex items-center gap-1.5 px-2.5 py-1.5 bg-[#2A2A2A] hover:bg-[#383838] border border-[#3A3A3A] rounded text-xs text-neutral-300 hover:text-white transition"
                                       title="Upload Files from OS"
                                    >
                                       <Upload className="w-3.5 h-3.5 text-green-400" /> Upload
                                    </button>

                                    {fileClipboard && (
                                       <button
                                          onClick={handlePasteClipboard}
                                          className="flex items-center gap-1.5 px-2.5 py-1.5 bg-[#3E8ED0]/20 hover:bg-[#3E8ED0]/30 border border-[#3E8ED0]/50 rounded text-xs text-[#3E8ED0] font-semibold transition"
                                          title={`Paste ${fileClipboard.files.length} items (${fileClipboard.action})`}
                                       >
                                          <Clipboard className="w-3.5 h-3.5" /> Paste ({fileClipboard.files.length})
                                       </button>
                                    )}

                                    {selectedFileNames.length > 0 && (
                                       <>
                                          <button
                                             onClick={() => handleDownloadFilesOrFolders(selectedFileNames)}
                                             className="flex items-center gap-1.5 px-2.5 py-1.5 bg-[#2A2A2A] hover:bg-[#383838] border border-[#3A3A3A] rounded text-xs text-neutral-300 hover:text-white transition"
                                             title="Download selected items"
                                          >
                                             <Download className="w-3.5 h-3.5 text-blue-400" /> Download ({selectedFileNames.length})
                                          </button>
                                          <button
                                             onClick={() => {
                                                setFileClipboard({
                                                   action: "cut",
                                                   files: [...selectedFileNames],
                                                   sourceDir: currentFilePath,
                                                   instanceId: isGlobalBrowser ? null : selectedId
                                                });
                                             }}
                                             className="flex items-center gap-1.5 px-2.5 py-1.5 bg-[#2A2A2A] hover:bg-[#383838] border border-[#3A3A3A] rounded text-xs text-neutral-300 hover:text-white transition"
                                             title="Cut selected items"
                                          >
                                             <Scissors className="w-3.5 h-3.5" /> Cut
                                          </button>
                                          <button
                                             onClick={() => {
                                                setFileClipboard({
                                                   action: "copy",
                                                   files: [...selectedFileNames],
                                                   sourceDir: currentFilePath,
                                                   instanceId: isGlobalBrowser ? null : selectedId
                                                });
                                             }}
                                             className="flex items-center gap-1.5 px-2.5 py-1.5 bg-[#2A2A2A] hover:bg-[#383838] border border-[#3A3A3A] rounded text-xs text-neutral-300 hover:text-white transition"
                                             title="Copy selected items"
                                          >
                                             <Copy className="w-3.5 h-3.5" /> Copy
                                          </button>
                                          <button
                                             onClick={() => handleDeleteFilesOrFolders(selectedFileNames)}
                                             className="flex items-center gap-1.5 px-2.5 py-1.5 bg-red-950/40 hover:bg-red-900/60 border border-red-800/60 rounded text-xs text-red-300 font-medium transition"
                                             title="Delete selected items"
                                          >
                                             <Trash2 className="w-3.5 h-3.5" /> Delete ({selectedFileNames.length})
                                          </button>
                                       </>
                                    )}

                                    <button
                                       onClick={() => fetchFileList(isGlobalBrowser ? null : selectedId, currentFilePath)}
                                       className="flex items-center justify-center p-2 bg-[#2A2A2A] hover:bg-[#383838] border border-[#3A3A3A] rounded text-neutral-300 transition"
                                       title="Refresh file list"
                                    >
                                       <RefreshCw className={`w-3.5 h-3.5 ${isFilesLoading ? 'animate-spin' : ''}`} />
                                    </button>
                                 </div>
                              </div>

                              {/* File Viewer or Table */}
                              {viewingFile && viewingFile.instanceId === (isGlobalBrowser ? null : selectedId) ? (
                                 <div className="flex flex-col flex-1 bg-[#0D0D0D] border border-[#333] rounded-lg overflow-hidden animate-in slide-in-from-bottom-4 duration-300">
                                    <div className="px-4 py-2.5 bg-[#1F1F1F] border-b border-[#333] flex justify-between items-center gap-3">
                                       <div className="flex items-center gap-2 min-w-0">
                                          <FileText className="w-4 h-4 text-[#3E8ED0] shrink-0" />
                                          <span className="text-sm font-bold text-neutral-300 truncate" title={viewingFile.name}>{viewingFile.name}</span>
                                          {viewingFile.content !== viewingFile.original && <span aria-label="Unsaved changes" title="Unsaved changes" className="text-amber-400">●</span>}
                                       </div>
                                       <div className="flex items-center gap-2 shrink-0">
                                          {!isGlobalBrowser && <button onClick={saveViewingFile} disabled={viewingFile.saving || viewingFile.content === viewingFile.original} className="px-2 py-1 rounded text-sm text-neutral-200 hover:bg-[#333] disabled:opacity-40">
                                             {viewingFile.saving ? "Saving…" : "Save"}
                                          </button>}
                                          <button
                                             onClick={() => handleDownloadFilesOrFolders([viewingFile.name])}
                                             className="p-1 hover:bg-[#333] rounded text-neutral-400 hover:text-white transition"
                                             title="Download file"
                                          >
                                             <Download className="w-4 h-4" />
                                          </button>
                                          <button aria-label="Close file" disabled={viewingFile.saving} onClick={async () => {
                                             if (viewingFile.content === viewingFile.original || await showConfirm("Discard unsaved changes?", "Unsaved Changes")) setViewingFile(null);
                                          }} className="p-1 hover:bg-[#333] rounded text-neutral-500 hover:text-white transition">
                                             <X className="w-5 h-5" />
                                          </button>
                                       </div>
                                    </div>
                                    {viewingFile.notice && <div role="status" className="px-4 py-2 text-xs text-amber-400">{viewingFile.notice}</div>}
                                    <FileEditor key={viewingFile.path} fileName={viewingFile.name} value={viewingFile.content} readOnly={isGlobalBrowser || !viewingFile.instanceId}
                                       onChange={content => setViewingFile(current => current && { ...current, content, notice: "" })}
                                       onSave={saveViewingFile} />
                                 </div>
                              ) : (
                                 <div
                                    className="flex-1 flex flex-col bg-[#1E1E1E]/50 border border-[#333] rounded-lg overflow-hidden shadow-2xl"
                                    onClick={(e) => {
                                       if (e.target === e.currentTarget) {
                                          setSelectedFileNames([]);
                                       }
                                    }}
                                 >
                                    {/* Table Header */}
                                    <div className="grid grid-cols-12 px-4 py-2.5 border-b border-[#333] text-[10px] uppercase font-bold text-neutral-400 tracking-wider bg-[#242424] items-center">
                                       <div className="col-span-1 flex items-center">
                                          <input
                                             type="checkbox"
                                             checked={fileList.length > 0 && selectedFileNames.length === fileList.length}
                                             onChange={(e) => {
                                                if (e.target.checked) {
                                                   setSelectedFileNames(fileList.map(f => f.name));
                                                } else {
                                                   setSelectedFileNames([]);
                                                }
                                             }}
                                             className="w-3.5 h-3.5 rounded bg-[#1A1A1A] border-[#444] text-[#3E8ED0] focus:ring-0 cursor-pointer"
                                          />
                                       </div>
                                       <div className="col-span-6">Name</div>
                                       <div className="col-span-2">Size</div>
                                       <div className="col-span-3">Modified</div>
                                    </div>

                                    {/* Table Body */}
                                    <div
                                       className="flex-1 overflow-auto max-h-[calc(85vh-250px)] scrollbar-custom"
                                       onClick={(e) => {
                                          if (e.target === e.currentTarget) {
                                             setSelectedFileNames([]);
                                          }
                                       }}
                                    >
                                       {/* Synthetic Inline Creation Row */}
                                       {inlineEditing && (inlineEditing.type === "new_file" || inlineEditing.type === "new_folder") && (
                                          <div className="grid grid-cols-12 px-4 py-2.5 border-b border-[#3E8ED0]/40 bg-[#3E8ED0]/10 items-center animate-in fade-in duration-150">
                                             <div className="col-span-1 flex items-center">
                                                {inlineEditing.type === "new_folder" ? (
                                                   <Folder className="w-4 h-4 text-yellow-500 fill-current" />
                                                ) : (
                                                   <FileText className="w-4 h-4 text-[#3E8ED0]" />
                                                )}
                                             </div>
                                             <div className="col-span-6 flex items-center gap-2">
                                                <input
                                                   type="text"
                                                   autoFocus
                                                   placeholder={inlineEditing.type === "new_folder" ? "Folder name..." : "File name..."}
                                                   value={inlineEditing.value}
                                                   onChange={(e) => setInlineEditing(prev => prev ? { ...prev, value: e.target.value } : null)}
                                                   onKeyDown={(e) => {
                                                      if (e.key === "Enter") {
                                                         handleCreateFileOrFolder(inlineEditing.value, inlineEditing.type === "new_folder");
                                                      } else if (e.key === "Escape") {
                                                         setInlineEditing(null);
                                                      }
                                                   }}
                                                   onBlur={() => {
                                                      if (inlineEditing.value.trim()) {
                                                         handleCreateFileOrFolder(inlineEditing.value, inlineEditing.type === "new_folder");
                                                      } else {
                                                         setInlineEditing(null);
                                                      }
                                                   }}
                                                   className="bg-[#141414] border border-[#3E8ED0] rounded px-2 py-1 text-xs text-white focus:outline-none w-full"
                                                />
                                             </div>
                                             <div className="col-span-5 text-neutral-500 text-[11px] italic">
                                                Press Enter to save, Esc to cancel
                                             </div>
                                          </div>
                                       )}

                                       {isFilesLoading ? (
                                          <div className="flex flex-col items-center justify-center h-64 text-neutral-500 gap-3">
                                             <RefreshCw className="w-8 h-8 animate-spin text-[#3E8ED0]" />
                                             <span className="text-sm font-medium">Scanning directory...</span>
                                          </div>
                                       ) : filesError ? (
                                          <div role="alert" className="flex flex-col items-center justify-center h-64 text-red-400 message-error gap-2 px-6 text-center">
                                             <AlertCircle className="w-10 h-10" />
                                             <p className="text-sm font-medium">Couldn't load this folder</p>
                                             <p className="text-xs break-words max-w-md">{filesError}</p>
                                             <button
                                                type="button"
                                                onClick={() => fetchFileList(isGlobalBrowser ? null : selectedId, currentFilePath)}
                                                className="mt-2 px-3 py-1.5 rounded-lg bg-[#3E8ED0] hover:bg-[#2B6A9E] text-[#fff] font-bold text-xs"
                                             >
                                                Retry
                                             </button>
                                          </div>
                                       ) : fileList.length === 0 && !inlineEditing ? (
                                          <div
                                             className="flex flex-col items-center justify-center h-64 text-neutral-500 gap-2 opacity-60"
                                             onContextMenu={(e) => {
                                                e.preventDefault();
                                                e.stopPropagation();
                                                setFileContextMenu({ x: e.clientX, y: e.clientY, target: null });
                                             }}
                                          >
                                             <Box className="w-10 h-10" />
                                             <span className="text-sm">Empty folder</span>
                                             <span className="text-xs text-neutral-600">Drag files here to upload or right-click to create</span>
                                          </div>
                                       ) : (
                                          fileList.map((file, i) => {
                                             const isText = ['.txt', '.log', '.properties', '.yml', '.yaml', '.json', '.conf', '.cfg', '.env', '.toml'].includes(file.ext);
                                             const isSelected = selectedFileNames.includes(file.name);
                                             const isEditingThis = inlineEditing?.type === "rename" && inlineEditing?.targetName === file.name;
                                             const folderFullPath = currentFilePath === "." ? file.name : `${currentFilePath}/${file.name}`;
                                             const isDropTarget = file.is_dir && dragTargetFolder === folderFullPath;
                                             const isCut = fileClipboard?.action === "cut" && fileClipboard.sourceDir === currentFilePath && fileClipboard.files.includes(file.name);

                                             return (
                                                <div
                                                   key={i}
                                                   draggable={!isEditingThis}
                                                   onDragStart={(e) => {
                                                      const dragged = selectedFileNames.includes(file.name) ? selectedFileNames : [file.name];
                                                      setDraggedFileNames(dragged);
                                                      e.dataTransfer.setData("text/plain", file.name);
                                                      e.dataTransfer.effectAllowed = "move";
                                                   }}
                                                   onDragOver={(e) => {
                                                      if (file.is_dir) {
                                                         e.preventDefault();
                                                         e.stopPropagation();
                                                         if (dragTargetFolder !== folderFullPath) {
                                                            setDragTargetFolder(folderFullPath);
                                                         }
                                                      }
                                                   }}
                                                   onDragLeave={(e) => {
                                                      if (file.is_dir && dragTargetFolder === folderFullPath) {
                                                         setDragTargetFolder(null);
                                                      }
                                                   }}
                                                   onDrop={(e) => {
                                                      if (file.is_dir) {
                                                         e.preventDefault();
                                                         e.stopPropagation();
                                                         setDragTargetFolder(null);
                                                         if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
                                                            handleUploadFileList(e.dataTransfer.files, folderFullPath);
                                                         } else if (draggedFileNames && draggedFileNames.length > 0) {
                                                            const sourcePaths = draggedFileNames.map(f => currentFilePath === "." ? f : `${currentFilePath}/${f}`);
                                                            handleExecuteMoveOrCopy("cut", sourcePaths, folderFullPath, "fail");
                                                            setDraggedFileNames(null);
                                                         }
                                                      }
                                                   }}
                                                   onClick={(e) => {
                                                      if (isEditingThis) return;
                                                      if (e.shiftKey && selectedFileNames.length > 0) {
                                                         const lastSelectedIdx = fileList.findIndex(f => f.name === selectedFileNames[selectedFileNames.length - 1]);
                                                         const start = Math.min(lastSelectedIdx, i);
                                                         const end = Math.max(lastSelectedIdx, i);
                                                         const slice = fileList.slice(start, end + 1).map(f => f.name);
                                                         setSelectedFileNames(Array.from(new Set([...selectedFileNames, ...slice])));
                                                      } else if (e.ctrlKey || e.metaKey) {
                                                         setSelectedFileNames(prev =>
                                                            prev.includes(file.name) ? prev.filter(n => n !== file.name) : [...prev, file.name]
                                                         );
                                                      } else {
                                                         setSelectedFileNames([file.name]);
                                                      }
                                                   }}
                                                   onDoubleClick={() => {
                                                      const newPath = currentFilePath === "." ? file.name : `${currentFilePath}/${file.name}`;
                                                      const instanceId = isGlobalBrowser ? null : selectedId;
                                                      if (file.is_dir) {
                                                         setSelectedFileNames([]);
                                                         fetchFileList(instanceId, newPath);
                                                      } else if (isText) {
                                                         handleOpenFile(instanceId, newPath, file.name);
                                                      }
                                                   }}
                                                   onContextMenu={(e) => {
                                                      e.preventDefault();
                                                      e.stopPropagation();
                                                      if (!selectedFileNames.includes(file.name)) {
                                                         setSelectedFileNames([file.name]);
                                                      }
                                                      setFileContextMenu({ x: e.clientX, y: e.clientY, target: file });
                                                   }}
                                                   className={`grid grid-cols-12 px-4 py-2.5 border-b border-[#282828] transition-colors cursor-pointer group items-center ${
                                                      isDropTarget
                                                         ? 'bg-[#3E8ED0]/20 ring-2 ring-inset ring-[#3E8ED0]'
                                                         : isSelected
                                                         ? 'bg-[#3E8ED0]/15 border-[#3E8ED0]/30'
                                                         : 'hover:bg-white/[0.04]'
                                                   } ${isCut ? 'opacity-40' : ''}`}
                                                >
                                                   {/* Checkbox */}
                                                   <div
                                                      className="col-span-1 flex items-center"
                                                      onClick={(e) => e.stopPropagation()}
                                                   >
                                                      <input
                                                         type="checkbox"
                                                         checked={isSelected}
                                                         onChange={(e) => {
                                                            if (e.target.checked) {
                                                               setSelectedFileNames(prev => [...prev, file.name]);
                                                            } else {
                                                               setSelectedFileNames(prev => prev.filter(n => n !== file.name));
                                                            }
                                                         }}
                                                         className="w-3.5 h-3.5 rounded bg-[#1A1A1A] border-[#444] text-[#3E8ED0] focus:ring-0 cursor-pointer"
                                                      />
                                                   </div>

                                                   {/* Name column */}
                                                   <div className="col-span-6 flex items-center gap-2.5 min-w-0 pr-2">
                                                      {file.is_dir ? (
                                                         <Folder className="w-4 h-4 text-yellow-500 fill-current shrink-0" />
                                                      ) : (
                                                         <FileText className="w-4 h-4 text-neutral-400 shrink-0" />
                                                      )}

                                                      {isEditingThis ? (
                                                         <input
                                                            type="text"
                                                            autoFocus
                                                            value={inlineEditing.value}
                                                            onClick={(e) => e.stopPropagation()}
                                                            onChange={(e) => setInlineEditing(prev => prev ? { ...prev, value: e.target.value } : null)}
                                                            onKeyDown={(e) => {
                                                               if (e.key === "Enter") {
                                                                  handleRenameFileOrFolder(file.name, inlineEditing.value);
                                                               } else if (e.key === "Escape") {
                                                                  setInlineEditing(null);
                                                               }
                                                            }}
                                                            onBlur={() => {
                                                               if (inlineEditing.value && inlineEditing.value !== file.name) {
                                                                  handleRenameFileOrFolder(file.name, inlineEditing.value);
                                                               } else {
                                                                  setInlineEditing(null);
                                                               }
                                                            }}
                                                            className="bg-[#141414] border border-[#3E8ED0] rounded px-1.5 py-0.5 text-xs text-white focus:outline-none w-full"
                                                         />
                                                      ) : (
                                                         <span className={`text-sm truncate ${file.is_dir ? 'text-neutral-200 font-medium' : 'text-neutral-300 font-normal'} group-hover:text-white transition-colors`} title={file.name}>
                                                            {file.name}
                                                         </span>
                                                      )}

                                                      {isText && !isEditingThis && (
                                                         <span
                                                            onClick={(e) => {
                                                               e.stopPropagation();
                                                               const instanceId = isGlobalBrowser ? null : selectedId;
                                                               handleOpenFile(instanceId, folderFullPath, file.name);
                                                            }}
                                                            className="bg-[#3E8ED0]/15 text-[9px] px-1.5 py-0.5 rounded text-[#3E8ED0] font-bold border border-[#3E8ED0]/30 hidden group-hover:block shrink-0 cursor-pointer hover:bg-[#3E8ED0]/30"
                                                         >
                                                            VIEW
                                                         </span>
                                                      )}
                                                   </div>

                                                   {/* Size column */}
                                                   <div className="col-span-2 text-xs text-neutral-400 flex items-center">
                                                      {file.is_dir ? '--' : (file.size > 1024 * 1024 ? `${(file.size / (1024 * 1024)).toFixed(1)} MB` : `${(file.size / 1024).toFixed(1)} KB`)}
                                                   </div>

                                                   {/* Modified column */}
                                                   <div className="col-span-3 text-xs text-neutral-500 flex items-center justify-between pr-2">
                                                      <span>{new Date(file.modified * 1000).toLocaleString(undefined, { dateStyle: 'short', timeStyle: 'short' })}</span>
                                                      <button
                                                         onClick={(e) => {
                                                            e.stopPropagation();
                                                            handleDownloadFilesOrFolders([file.name]);
                                                         }}
                                                         className="opacity-0 group-hover:opacity-100 p-1 hover:bg-[#333] rounded text-neutral-400 hover:text-white transition"
                                                         title="Download"
                                                      >
                                                         <Download className="w-3.5 h-3.5" />
                                                      </button>
                                                   </div>
                                                </div>
                                             );
                                          })
                                       )}
                                    </div>
                                 </div>
                              )}

                              {/* Right-Click Context Menu */}
                              {fileContextMenu && (
                                 <div
                                    className="fixed z-50 bg-[#222222] border border-[#3A3A3A] rounded-lg shadow-2xl py-1 text-xs text-neutral-200 min-w-[170px] animate-in fade-in zoom-in-95 duration-100"
                                    style={{
                                       top: Math.min(fileContextMenu.y, window.innerHeight - 250),
                                       left: Math.min(fileContextMenu.x, window.innerWidth - 190)
                                    }}
                                    onClick={(e) => e.stopPropagation()}
                                 >
                                    {fileContextMenu.target ? (
                                       <>
                                          {fileContextMenu.target.is_dir ? (
                                             <button
                                                onClick={() => {
                                                   const newPath = currentFilePath === "." ? fileContextMenu.target.name : `${currentFilePath}/${fileContextMenu.target.name}`;
                                                   const instanceId = isGlobalBrowser ? null : selectedId;
                                                   setSelectedFileNames([]);
                                                   fetchFileList(instanceId, newPath);
                                                   setFileContextMenu(null);
                                                }}
                                                className="w-full text-left px-3 py-1.5 hover:bg-[#3E8ED0] hover:text-white flex items-center gap-2 transition"
                                             >
                                                <Folder className="w-3.5 h-3.5 text-yellow-500" /> Open Folder
                                             </button>
                                          ) : (
                                             <button
                                                onClick={() => {
                                                   const newPath = currentFilePath === "." ? fileContextMenu.target.name : `${currentFilePath}/${fileContextMenu.target.name}`;
                                                   const instanceId = isGlobalBrowser ? null : selectedId;
                                                   handleOpenFile(instanceId, newPath, fileContextMenu.target.name);
                                                   setFileContextMenu(null);
                                                }}
                                                className="w-full text-left px-3 py-1.5 hover:bg-[#3E8ED0] hover:text-white flex items-center gap-2 transition"
                                             >
                                                <FileText className="w-3.5 h-3.5 text-[#3E8ED0]" /> View Content
                                             </button>
                                          )}

                                          <button
                                             onClick={() => {
                                                const targets = selectedFileNames.includes(fileContextMenu.target.name)
                                                   ? selectedFileNames
                                                   : [fileContextMenu.target.name];
                                                handleDownloadFilesOrFolders(targets);
                                                setFileContextMenu(null);
                                             }}
                                             className="w-full text-left px-3 py-1.5 hover:bg-[#3E8ED0] hover:text-white flex items-center gap-2 transition"
                                          >
                                             <Download className="w-3.5 h-3.5 text-blue-400" /> Download
                                          </button>

                                          <div className="h-[1px] bg-[#333] my-1" />

                                          <button
                                             onClick={() => {
                                                setInlineEditing({
                                                   type: "rename",
                                                   targetName: fileContextMenu.target.name,
                                                   value: fileContextMenu.target.name
                                                });
                                                setFileContextMenu(null);
                                             }}
                                             className="w-full text-left px-3 py-1.5 hover:bg-[#3E8ED0] hover:text-white flex items-center gap-2 transition"
                                          >
                                             <Edit className="w-3.5 h-3.5 text-neutral-400" /> Rename (F2)
                                          </button>

                                          <button
                                             onClick={() => {
                                                const targets = selectedFileNames.includes(fileContextMenu.target.name)
                                                   ? selectedFileNames
                                                   : [fileContextMenu.target.name];
                                                setFileClipboard({
                                                   action: "cut",
                                                   files: targets,
                                                   sourceDir: currentFilePath,
                                                   instanceId: isGlobalBrowser ? null : selectedId
                                                });
                                                setFileContextMenu(null);
                                             }}
                                             className="w-full text-left px-3 py-1.5 hover:bg-[#3E8ED0] hover:text-white flex items-center gap-2 transition"
                                          >
                                             <Scissors className="w-3.5 h-3.5 text-neutral-400" /> Cut (Ctrl+X)
                                          </button>

                                          <button
                                             onClick={() => {
                                                const targets = selectedFileNames.includes(fileContextMenu.target.name)
                                                   ? selectedFileNames
                                                   : [fileContextMenu.target.name];
                                                setFileClipboard({
                                                   action: "copy",
                                                   files: targets,
                                                   sourceDir: currentFilePath,
                                                   instanceId: isGlobalBrowser ? null : selectedId
                                                });
                                                setFileContextMenu(null);
                                             }}
                                             className="w-full text-left px-3 py-1.5 hover:bg-[#3E8ED0] hover:text-white flex items-center gap-2 transition"
                                          >
                                             <Copy className="w-3.5 h-3.5 text-neutral-400" /> Copy (Ctrl+C)
                                          </button>

                                          <div className="h-[1px] bg-[#333] my-1" />

                                          <button
                                             onClick={() => {
                                                const targets = selectedFileNames.includes(fileContextMenu.target.name)
                                                   ? selectedFileNames
                                                   : [fileContextMenu.target.name];
                                                handleDeleteFilesOrFolders(targets);
                                                setFileContextMenu(null);
                                             }}
                                             className="w-full text-left px-3 py-1.5 hover:bg-red-600 hover:text-white text-red-400 flex items-center gap-2 transition"
                                          >
                                             <Trash2 className="w-3.5 h-3.5" /> Delete (Del)
                                          </button>
                                       </>
                                    ) : (
                                       <>
                                          <button
                                             onClick={() => {
                                                setInlineEditing({ type: "new_file", value: "" });
                                                setFileContextMenu(null);
                                             }}
                                             className="w-full text-left px-3 py-1.5 hover:bg-[#3E8ED0] hover:text-white flex items-center gap-2 transition"
                                          >
                                             <FilePlus className="w-3.5 h-3.5 text-[#3E8ED0]" /> New File
                                          </button>

                                          <button
                                             onClick={() => {
                                                setInlineEditing({ type: "new_folder", value: "" });
                                                setFileContextMenu(null);
                                             }}
                                             className="w-full text-left px-3 py-1.5 hover:bg-[#3E8ED0] hover:text-white flex items-center gap-2 transition"
                                          >
                                             <FolderPlus className="w-3.5 h-3.5 text-yellow-500" /> New Folder
                                          </button>

                                          <button
                                             onClick={() => {
                                                fileUploadInputRef.current?.click();
                                                setFileContextMenu(null);
                                             }}
                                             className="w-full text-left px-3 py-1.5 hover:bg-[#3E8ED0] hover:text-white flex items-center gap-2 transition"
                                          >
                                             <Upload className="w-3.5 h-3.5 text-green-400" /> Upload Files...
                                          </button>

                                          {fileClipboard && (
                                             <button
                                                onClick={() => {
                                                   handlePasteClipboard();
                                                   setFileContextMenu(null);
                                                }}
                                                className="w-full text-left px-3 py-1.5 hover:bg-[#3E8ED0] hover:text-white flex items-center gap-2 transition"
                                             >
                                                <Clipboard className="w-3.5 h-3.5 text-neutral-300" /> Paste ({fileClipboard.files.length})
                                             </button>
                                          )}

                                          <div className="h-[1px] bg-[#333] my-1" />

                                          <button
                                             onClick={() => {
                                                setSelectedFileNames(fileList.map(f => f.name));
                                                setFileContextMenu(null);
                                             }}
                                             className="w-full text-left px-3 py-1.5 hover:bg-[#3E8ED0] hover:text-white flex items-center gap-2 transition"
                                          >
                                             <Check className="w-3.5 h-3.5" /> Select All (Ctrl+A)
                                          </button>

                                          <button
                                             onClick={() => {
                                                fetchFileList(isGlobalBrowser ? null : selectedId, currentFilePath);
                                                setFileContextMenu(null);
                                             }}
                                             className="w-full text-left px-3 py-1.5 hover:bg-[#3E8ED0] hover:text-white flex items-center gap-2 transition"
                                          >
                                             <RefreshCw className="w-3.5 h-3.5" /> Refresh
                                          </button>
                                       </>
                                    )}
                                 </div>
                              )}

                              {/* Conflict Modal */}
                              {fileConflictModal && (
                                 <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 animate-in fade-in duration-200">
                                    <div className="bg-[#242424] border border-[#3E3E3E] rounded-xl p-6 max-w-md w-full shadow-2xl space-y-4">
                                       <div className="flex items-center gap-3 text-amber-400">
                                          <AlertCircle className="w-6 h-6 shrink-0" />
                                          <h4 className="text-lg font-bold text-white">{fileConflictModal.title}</h4>
                                       </div>
                                       <p className="text-xs text-neutral-300 whitespace-pre-line leading-relaxed">
                                          {fileConflictModal.message}
                                       </p>
                                       <div className="flex justify-end gap-2 pt-2">
                                          <button
                                             onClick={() => fileConflictModal.onResolve("cancel")}
                                             className="px-3 py-1.5 bg-[#333] hover:bg-[#444] rounded text-xs text-neutral-300 transition"
                                          >
                                             Cancel
                                          </button>
                                          <button
                                             onClick={() => fileConflictModal.onResolve("rename_new")}
                                             className="px-3 py-1.5 bg-[#3E8ED0]/20 hover:bg-[#3E8ED0]/30 border border-[#3E8ED0]/40 rounded text-xs text-[#3E8ED0] font-semibold transition"
                                          >
                                             Keep Both (Auto-Rename)
                                          </button>
                                          <button
                                             onClick={() => fileConflictModal.onResolve("overwrite")}
                                             className="px-3 py-1.5 bg-red-600 hover:bg-red-700 rounded text-xs text-white font-semibold transition shadow-md"
                                          >
                                             Overwrite
                                          </button>
                                       </div>
                                    </div>
                                 </div>
                              )}
                           </div>
                        )}

                        {shownTab === "config" && (
                           <div className="flex flex-col h-full p-8 overflow-auto">
                              <div className="max-w-4xl w-full mx-auto">
                                 <div className="flex items-center gap-3 mb-6">
                                    <Settings className="w-6 h-6 text-[#3E8ED0]" />
                                    <h3 className="text-xl font-bold">Advanced: RAW Environment</h3>
                                 </div>

                                 <div className="space-y-6">
                                    {config.port != null && <label className="flex items-center gap-4 text-sm font-bold">Server port
                                       <input type="number" value={config.port || ""} className="bg-[#141414] border border-[#3A3A3A] p-2 rounded"
                                          onChange={e => setConfig(prev => ({ ...prev, port: Number(e.target.value) }))} />
                                    </label>}
                                    {config.port != null && <PortRangeWarning port={config.port} bedrock={editingBedrock} />}
                                    {!editingBedrock && (
                                       <div className="bg-[#242424] border border-[#3A3A3A] rounded-lg p-4 flex items-start justify-between gap-4">
                                          <div>
                                             <label className="text-sm font-bold text-white">RAM</label>
                                             <p className="text-xs text-neutral-500">
                                                Memory for the Minecraft server (Java heap). Modpacks need more than vanilla; too little and the server runs out of memory while loading mods. Takes effect the next time the server starts.
                                             </p>
                                          </div>
                                          <div className="shrink-0 max-w-sm">
                                             <MemoryPicker
                                                instanceId={selectedInstance?.id}
                                                value={config.environment.MAX_MEMORY || config.environment.MEMORY || ""}
                                                onChange={(m) => setConfig(prev => ({ ...prev, environment: { ...prev.environment, MEMORY: m, ...(prev.environment.MAX_MEMORY ? { MAX_MEMORY: m } : {}) } }))}
                                                advice={instanceMemoryAdvice}
                                             />
                                          </div>
                                       </div>
                                    )}
                                    <div className="bg-[#242424] border border-[#3A3A3A] rounded-lg p-4 flex items-center justify-between gap-4">
                                       <div>
                                          <label htmlFor="restart-policy" className="text-sm font-bold text-white">Restart automatically</label>
                                          <p className="text-xs text-neutral-500">
                                             If the server crashes 3 times within 2 minutes, Isopod stops it instead of restarting it again. Takes effect the next time the server starts.
                                          </p>
                                       </div>
                                       <select
                                          id="restart-policy"
                                          value={config.restart_policy || "always"}
                                          onChange={(e) => setConfig(prev => ({ ...prev, restart_policy: e.target.value }))}
                                          className="bg-[#141414] border border-[#3A3A3A] p-2 rounded text-sm text-[#E0E0E0] focus:outline-none focus:border-[#3E8ED0]"
                                       >
                                          <option value="always">Always (also after a reboot)</option>
                                          <option value="on-failure">Only after a crash</option>
                                          <option value="never">Never</option>
                                       </select>
                                    </div>

                                    {!editingBedrock && (
                                       <div className="bg-[#242424] border border-[#3A3A3A] rounded-lg p-4 flex items-center justify-between gap-4">
                                          <div>
                                             <label htmlFor="auto-pause" className="text-sm font-bold text-white">Sleep when empty</label>
                                             <p className="text-xs text-neutral-500">
                                                Pauses the server after nobody has been online for a while, so it stops using CPU. The first player to connect (or refresh their server list) wakes it within a few seconds. Takes effect the next time the server starts.
                                             </p>
                                          </div>
                                          <div className="flex items-center gap-3 shrink-0">
                                             {autoPauseOn && (
                                                <label className="flex items-center gap-2 text-xs text-neutral-400">
                                                   after
                                                   <input
                                                      type="number"
                                                      min={1}
                                                      aria-label="Minutes before sleeping"
                                                      value={autoPauseMinutes}
                                                      onChange={(e) => setConfig(prev => ({
                                                         ...prev,
                                                         environment: { ...prev.environment, AUTOPAUSE_TIMEOUT_EST: String(Math.max(1, Math.round(Number(e.target.value) || 1)) * 60) }
                                                      }))}
                                                      className="w-16 bg-[#141414] border border-[#3A3A3A] p-2 rounded text-sm text-[#E0E0E0] focus:outline-none focus:border-[#3E8ED0]"
                                                   />
                                                   min
                                                </label>
                                             )}
                                             <input
                                                id="auto-pause"
                                                type="checkbox"
                                                checked={autoPauseOn}
                                                onChange={(e) => setConfig(prev => ({
                                                   ...prev,
                                                   environment: {
                                                      ...prev.environment,
                                                      ENABLE_AUTOPAUSE: e.target.checked ? "TRUE" : "FALSE",
                                                      AUTOPAUSE_TIMEOUT_EST: prev.environment.AUTOPAUSE_TIMEOUT_EST || String(AUTO_PAUSE_DEFAULT_MINUTES * 60),
                                                   }
                                                }))}
                                                className="w-4 h-4 accent-[#3E8ED0]"
                                             />
                                          </div>
                                       </div>
                                    )}

                                    <div className="bg-[#242424] border border-[#3A3A3A] rounded-lg overflow-hidden">
                                       <div className="px-4 py-2.5 bg-[#2D2D2D] border-b border-[#3A3A3A] flex justify-between items-center">
                                          <span className="text-xs font-bold text-neutral-400 uppercase">Environment Variables</span>
                                       </div>
                                       <div className="p-4 space-y-3">
                                          {Object.entries(config.environment).map(([k, v]) => (
                                             <div key={k} className="flex gap-2">
                                                <input
                                                   type="text"
                                                   readOnly
                                                   value={k}
                                                   className="flex-[0.4] bg-[#1A1A1A] border border-[#333] p-2 rounded text-xs font-mono text-[#3E8ED0] focus:outline-none"
                                                />
                                                <input
                                                   type="text"
                                                   aria-label={`Value of ${k}`}
                                                   value={v}
                                                   onChange={(e) => setConfig(prev => ({
                                                      ...prev,
                                                      environment: { ...prev.environment, [k]: e.target.value }
                                                   }))}
                                                   className="flex-1 bg-[#141414] border border-[#3A3A3A] p-2 rounded text-xs font-mono text-neutral-200 focus:outline-none focus:border-[#3E8ED0]"
                                                />
                                             </div>
                                          ))}
                                       </div>
                                    </div>



                                    <div className="bg-[#3D2525]/10 border border-[#4D2525] p-4 rounded-lg">
                                       <div className="flex items-center gap-2 text-red-400 mb-2 font-bold text-sm">
                                          <AlertCircle className="w-4 h-4" /> Hard Reset
                                       </div>
                                       <p className="text-xs text-neutral-500 mb-3 leading-relaxed">
                                          Manually editing the environment variables can cause the container to fail if invalid values are provided.
                                          It is recommended to use the dedicated tabs for Versions, Loaders, and Mods.
                                       </p>
                                    </div>
                                 </div>
                              </div>
                           </div>
                        )}
                     </div>
                  </div>

                  {/* Server Status Bar for Editing View */}
                  {!isGlobalBrowser && selectedInstance && (() => {
                     const status = statuses[selectedInstance.id];
                     const isRunning = status?.is_running;
                     const isReady = status?.is_ready;
                     const isPaused = isRunning && status?.is_paused;
                     const isStopping = status?.startup_status === "Stopping...";
                     const isRestarting = status?.startup_status === "Restarting...";
                     const isStarting = isRunning && !isReady && !isStopping;
                     const showProgress = isStarting || isStopping || isRestarting;
                     const pct = status?.startup_percent;

                     const version = config.environment?.["VERSION"] || status?.version || "Unknown";
                     const loader = config.environment?.["TYPE"] || "VANILLA";
                     const port = status?.port || config.environment?.["SERVER_PORT"] || 25565;
                     const address = `${serverAddress}:${port}`;

                     return (
                        <div role="region" aria-label="Server controls" className="bg-[#1C1C1C] border-t border-[#3A3A3A] px-5 py-2.5 flex flex-col gap-2 select-none shadow-2xl z-20">
                           {/* Progress Bar Section (Visible during Starting, Stopping, or Restarting) */}
                           {showProgress && (
                              <div className="w-full bg-[#141414] border border-[#2F2F2F] rounded-lg p-2.5 flex flex-col gap-1.5 shadow-inner animate-in fade-in slide-in-from-bottom-1 duration-200">
                                 <div className="flex justify-between items-center text-[11px] font-mono">
                                    <div className="flex items-center gap-2">
                                       <Loader className={`w-3.5 h-3.5 anim-spin-stepped ${isStopping ? 'text-amber-400' : 'text-[#3E8ED0]'}`} />
                                       <span className={`font-semibold ${isStopping ? 'text-amber-300' : 'text-neutral-200'}`}>
                                          {status?.startup_status || (isStopping ? "Stopping server..." : "Starting server...")}
                                       </span>
                                    </div>
                                    {!!pct && (
                                       <span className="font-bold text-neutral-300 bg-[#242424] px-2 py-0.5 rounded border border-[#383838] text-[10px]">
                                          {pct}%
                                       </span>
                                    )}
                                 </div>
                                 <ServerProgressBar
                                    percent={pct}
                                    trackClassName="bg-[#262626] h-1.5"
                                    fillClassName={isStopping
                                       ? 'bg-gradient-to-r from-amber-600 to-amber-400 shadow-[0_0_8px_rgba(245,158,11,0.5)]'
                                       : 'bg-gradient-to-r from-[#3E8ED0] to-cyan-400 shadow-[0_0_8px_rgba(62,142,208,0.5)]'}
                                 />
                              </div>
                           )}

                           {/* Status Bar Controls & Metadata */}
                           <div className="flex items-center justify-between flex-wrap gap-3">
                              {/* Left: Server Status & Metadata */}
                              <div className="flex items-center gap-3">
                                 {/* Status Badge */}
                                 <div className={`flex items-center gap-2 px-3 py-1 rounded-full border text-xs font-bold transition-colors ${isPaused
                                       ? 'bg-sky-500/10 border-sky-500/30 text-sky-400'
                                       : isReady
                                       ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-400'
                                       : isRunning
                                          ? 'bg-amber-500/10 border-amber-500/30 text-amber-400'
                                          : isStopping
                                             ? 'bg-red-500/10 border-red-500/30 text-red-400'
                                             : 'bg-neutral-800 border-neutral-700 text-neutral-400'
                                    }`}>
                                    <span className="relative flex h-2 w-2">
                                       {isReady && !isPaused && (
                                          <span className="anim-ping-once absolute inline-flex h-full w-full rounded-full bg-emerald-400" />
                                       )}
                                       <span className={`relative inline-flex rounded-full h-2 w-2 ${isPaused ? 'bg-sky-500' : isReady ? 'bg-emerald-500' : (isRunning ? 'bg-amber-500 anim-pulse-stepped' : 'bg-neutral-500')
                                          }`} />
                                    </span>
                                    <span>
                                       {!isRunning
                                          ? (isStopping ? 'STOPPING...' : (status?.crash && status.crash.state !== "recovered" ? crashLabel(status.crash).toUpperCase() : 'OFFLINE'))
                                          : (isPaused ? 'SLEEPING' : isReady ? 'ONLINE' : (status?.startup_status || 'STARTING...'))}
                                    </span>
                                 </div>

                                 {/* Version & Loader Pill */}
                                 <div className="hidden sm:flex items-center gap-1.5 px-2.5 py-1 rounded bg-[#242424] border border-[#333] text-[11px] text-neutral-300 font-mono">
                                    <span className="text-neutral-500 font-bold uppercase">{loader}</span>
                                    <span className="text-neutral-300">{version}</span>
                                 </div>

                                 {/* Address Pill */}
                                 {serverAddress && (
                                    <button
                                       onClick={() => copyToClipboard(address, 'statusBar')}
                                       className="flex items-center gap-1.5 px-2.5 py-1 rounded bg-[#242424] hover:bg-[#2A2A2A] border border-[#333] hover:border-[#444] text-[11px] font-mono transition group"
                                       title="Click to copy server address"
                                    >
                                       <span className="text-neutral-500 font-bold text-[10px]">IP:</span>
                                       <span className={copiedId === 'statusBar' ? 'text-emerald-400 font-bold' : 'text-neutral-300'}>
                                          {copiedId === 'statusBar' ? 'COPIED!' : address}
                                       </span>
                                       <Copy className={`w-3 h-3 ${copiedId === 'statusBar' ? 'text-emerald-400' : 'text-neutral-500 group-hover:text-[#3E8ED0]'}`} />
                                    </button>
                                 )}

                                 {/* Bedrock players' address when cross-play is on */}
                                 {bedrockAddress && status?.bedrock_port && !isBedrockType(status.type) && (
                                    <button
                                       onClick={() => copyToClipboard(`${bedrockAddress}:${status.bedrock_port}`, 'statusBarBedrock')}
                                       className="flex items-center gap-1.5 px-2.5 py-1 rounded bg-[#242424] hover:bg-[#2A2A2A] border border-[#333] hover:border-[#444] text-[11px] font-mono transition group"
                                       title="Bedrock players join with this address and port (TCP and UDP)"
                                    >
                                       <span className="text-neutral-500 font-bold text-[10px]">BEDROCK:</span>
                                       <span className={copiedId === 'statusBarBedrock' ? 'text-emerald-400 font-bold' : 'text-neutral-300'}>
                                          {copiedId === 'statusBarBedrock' ? 'COPIED!' : `${bedrockAddress}:${status.bedrock_port}`}
                                       </span>
                                       <Copy className={`w-3 h-3 ${copiedId === 'statusBarBedrock' ? 'text-emerald-400' : 'text-neutral-500 group-hover:text-[#3E8ED0]'}`} />
                                    </button>
                                 )}
                              </div>

                              {/* Right: Quick Action Controls */}
                              <div className="flex items-center gap-2 ml-auto">
                                 {editTab !== "logs" && (
                                    <button
                                       onClick={() => setEditTab("logs")}
                                       className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#262626] hover:bg-[#323232] text-neutral-300 hover:text-white font-semibold text-xs border border-[#383838] transition-all"
                                       title="Switch to live Minecraft logs"
                                    >
                                       <Terminal className="w-3.5 h-3.5 text-[#3E8ED0]" />
                                       <span>Console</span>
                                    </button>
                                 )}

                                 {!isRunning ? (
                                    <button
                                       onClick={(e) => handleStart(selectedInstance.id, e)}
                                       className="flex items-center gap-1.5 px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-bold text-xs shadow-md shadow-emerald-600/20 transition-all"
                                    >
                                       <Play className="w-3.5 h-3.5 fill-current" />
                                       <span>Start</span>
                                    </button>
                                 ) : (
                                    <>
                                       <button
                                          onClick={() => handleRestart(selectedInstance.id)}
                                          className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#2A2A2A] hover:bg-[#333] text-neutral-200 font-bold text-xs border border-[#3E3E3E] transition-all"
                                          title="Stops the server safely, then starts it again"
                                       >
                                          <RotateCcw className="w-3.5 h-3.5 text-neutral-400" />
                                          <span>Restart</span>
                                       </button>
                                       <button
                                          onClick={(e) => handleStop(selectedInstance.id, e)}
                                          className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-amber-600 hover:bg-amber-500 text-white font-bold text-xs shadow-md shadow-amber-600/20 transition-all"
                                          title="Saves the world, then stops the server"
                                       >
                                          <Square className="w-3.5 h-3.5 fill-current" />
                                          <span>Stop</span>
                                       </button>
                                       <button
                                          onClick={(e) => handleKill(selectedInstance.id, e)}
                                          className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-red-950/40 hover:bg-red-900/60 text-red-400 hover:text-red-300 font-bold text-xs border border-red-900/40 transition-all"
                                          title="Powers the server off at once without saving. Use only if it's stuck"
                                       >
                                          <Skull className="w-3.5 h-3.5" />
                                          <span>Force Kill</span>
                                       </button>
                                    </>
                                 )}
                              </div>
                           </div>
                        </div>
                     );
                  })()}
               </div>
            </div>
         )}
         {isVersionModalOpen && (
            <div onMouseDown={onBackdrop(() => setIsVersionModalOpen(false))} className="absolute inset-0 z-[60] flex items-center justify-center bg-black/80 p-6">
               <div className="bg-[#1E1E1E] border border-[#3A3A3A] rounded-xl shadow-2xl w-full max-w-2xl max-h-full flex flex-col overflow-hidden animate-in fade-in zoom-in duration-200">
                  <div className="shrink-0 p-6 border-b border-[#3A3A3A] flex justify-between items-center bg-[#242424]">
                     <div className="flex items-center gap-3">
                        <Database className="w-6 h-6 text-[#3E8ED0]" />
                        <h3 className="text-xl font-bold text-white">Change Minecraft Version</h3>
                     </div>
                     <button onClick={() => setIsVersionModalOpen(false)} className="text-neutral-500 hover:text-white transition">
                        <X className="w-6 h-6" />
                     </button>
                  </div>

                  <div className="p-8 space-y-8 overflow-y-auto min-h-0">
                     <div className="flex items-center justify-center gap-8 py-4">
                        <div className="flex flex-col items-center gap-2">
                           <span className="text-[10px] font-bold text-neutral-500 uppercase tracking-widest">Current</span>
                           <div className="px-4 py-2 bg-[#2D2D2D] rounded border border-[#3A3A3A] font-mono text-[#3E8ED0] font-bold shadow-inner">
                              {config.environment["VERSION"] || "latest"}
                           </div>
                        </div>
                        <ChevronRight className="w-6 h-6 text-neutral-600 mt-6" />
                        <div className="flex flex-col items-center gap-2">
                           <span className="text-[10px] font-bold text-emerald-500 uppercase tracking-widest">Target</span>
                           <div className="px-4 py-2 bg-emerald-500/10 rounded border border-emerald-500/30 font-mono text-emerald-400 font-bold shadow-lg">
                              {pendingVersion}
                           </div>
                        </div>
                     </div>

                     <div className="space-y-4">
                        <div className="flex items-center gap-3 p-4 rounded-lg bg-[#242424] border border-[#333] hover:border-[#3E8ED0]/40 transition-colors cursor-pointer group" onClick={() => setUpdateLoader(!updateLoader)}>
                           <div className={`w-5 h-5 rounded border-2 flex items-center justify-center transition-all ${updateLoader ? 'bg-[#3E8ED0] border-[#3E8ED0]' : 'border-[#444] group-hover:border-[#555]'}`}>
                              {updateLoader && <Check className="w-3.5 h-3.5 text-white" />}
                           </div>
                           <div className="flex-1">
                              <p className="text-sm font-bold text-neutral-200">Automatically update Mod Loader</p>
                              <p className="text-xs text-neutral-500">Pick the latest recommended loader for {pendingVersion}</p>
                           </div>
                        </div>

                        <div className="flex items-center gap-3 p-4 rounded-lg bg-[#242424] border border-[#333] hover:border-[#3E8ED0]/40 transition-colors cursor-pointer group" onClick={() => setUpdateMods(!updateMods)}>
                           <div className={`w-5 h-5 rounded border-2 flex items-center justify-center transition-all ${updateMods ? 'bg-[#3E8ED0] border-[#3E8ED0]' : 'border-[#444] group-hover:border-[#555]'}`}>
                              {updateMods && <Check className="w-3.5 h-3.5 text-white" />}
                           </div>
                           <div className="flex-1">
                              <p className="text-sm font-bold text-neutral-200">Verify & Disable incompatible Mods</p>
                              <p className="text-xs text-neutral-500">Check compatibility and keep only working mods.</p>
                           </div>
                        </div>
                     </div>

                     {isCheckingCompatibility ? (
                        <div className="flex flex-col items-center justify-center p-8 bg-[#242424] border border-dashed border-[#333] rounded-lg gap-3">
                           <RefreshCw className="w-8 h-8 text-[#3E8ED0] animate-spin" />
                           <p className="text-sm text-neutral-400 font-medium">Checking mod compatibility with {pendingVersion}...</p>
                        </div>
                     ) : (
                        <div className="space-y-4 animate-in slide-in-from-top-2 duration-300">
                           {compatibilityUnknown && (
                              <div role="alert" className="p-5 bg-amber-500/10 border border-amber-500/30 rounded-lg space-y-3">
                                 <div className="flex items-center gap-2 text-amber-400 message-warning font-bold">
                                    <AlertCircle className="w-5 h-5 shrink-0" />
                                    <span>{compatibilityError ? "Couldn't check mod compatibility" : `Couldn't check ${compatibility.unchecked.length} of your mods`}</span>
                                 </div>
                                 <p className="text-xs text-neutral-400 leading-relaxed break-words">
                                    {compatibilityError && <>{compatibilityError.replace(/\.$/, "")}. </>}
                                    If you continue, {compatibilityError ? "all your mods" : "these mods"} are kept, but they may not work on {pendingVersion}.
                                 </p>
                                 {compatibility.unchecked.length > 0 && (
                                    <div className="flex flex-wrap gap-2">
                                       {compatibility.unchecked.map((m: any) => (
                                          <span key={`${m.provider}:${m.id}`} className="text-[10px] px-2 py-1 bg-amber-500/20 text-amber-300 message-warning rounded-md font-bold">{m.name || m.id}</span>
                                       ))}
                                    </div>
                                 )}
                                 <button type="button" onClick={() => handleVersionClick(pendingVersion)} className="px-3 py-1.5 rounded bg-[#323232] hover:bg-[#404040] text-neutral-200 font-bold text-xs">
                                    Check again
                                 </button>
                              </div>
                           )}

                           {compatibility.incompatible.length > 0 && (
                              <div className="p-5 bg-red-500/10 border border-red-500/30 rounded-lg space-y-3 shadow-[0_0_20px_rgba(239,68,68,0.1)]">
                                 <div className="flex items-center gap-2 text-red-400 font-bold">
                                    <AlertCircle className="w-5 h-5" />
                                    <span>{compatibility.incompatible.length} Mods are INCOMPATIBLE!</span>
                                 </div>
                                 <p className="text-xs text-neutral-400 leading-relaxed">
                                    The following mods don't seem to have a version for <span className="font-bold text-white">{pendingVersion}</span> yet.
                                    If you proceed, they will be <span className="text-red-400 font-bold uppercase underline">automatically disabled</span> to prevent server crashes.
                                 </p>
                                 <div className="flex flex-wrap gap-2 pt-2">
                                    {compatibility.incompatible.map((m: any) => (
                                       <span key={`${m.provider}:${m.id}`} className="text-[10px] px-2 py-1 bg-red-500/20 text-red-300 rounded-md border border-red-500/20 font-bold">
                                          {m.name || m.id}
                                       </span>
                                    ))}
                                 </div>
                              </div>
                           )}

                           {compatibility.compatible.length > 0 && (
                              <div className="flex items-center gap-2 text-emerald-500 text-xs font-bold px-1">
                                 <Check className="w-4 h-4" />
                                 <span>{compatibility.compatible.length} Mods verified compatible.</span>
                              </div>
                           )}

                           {compatibility.incompatible.length === 0 && compatibility.compatible.length === 0 && !compatibilityUnknown && updateMods && (
                              <p className="text-xs text-neutral-500 italic text-center py-4">No mods detected to check compatibility for.</p>
                           )}
                        </div>
                     )}
                  </div>

                  <div className="shrink-0 p-6 bg-[#242424] border-t border-[#3A3A3A] flex gap-3">
                     <button
                        onClick={() => setIsVersionModalOpen(false)}
                        className="flex-1 px-4 py-3 bg-[#323232] hover:bg-[#404040] text-neutral-300 font-bold rounded-lg transition-all"
                     >
                        Cancel
                     </button>
                     <button
                        onClick={applyVersionChange}
                        disabled={isCheckingCompatibility}
                        className={`flex-[1.5] px-4 py-3 bg-[#3E8ED0] hover:bg-[#2B6A9E] text-white font-bold rounded-lg shadow-xl shadow-[#3E8ED0]/10 transition-all ${isCheckingCompatibility ? 'opacity-50 cursor-not-allowed' : ''}`}
                     >
                        {compatibilityUnknown && !isCheckingCompatibility ? "Continue anyway" : `Change to ${pendingVersion}`}
                     </button>
                  </div>
               </div>
            </div>
         )}

         {deleteTarget && (
            <DeleteServerDialog
               id={deleteTarget}
               name={instances.find(i => i.id === deleteTarget)?.name || deleteTarget}
               onCancel={() => setDeleteTarget(null)}
               onDelete={(permanent) => handleDelete(deleteTarget, permanent)}
            />
         )}

         {isSettingsModalOpen && (
            <div onMouseDown={onBackdrop(closeSettings)} className="absolute inset-0 z-[110] flex items-center justify-center bg-black/75 p-6">
               <div className="bg-[#242424] border border-[#3A3A3A] rounded-xl shadow-2xl w-full max-w-4xl h-[70vh] flex flex-col overflow-hidden animate-in fade-in zoom-in duration-200 text-[#E0E0E0]">
                  {/* Header */}
                  <div className="px-6 py-5 border-b border-[#323232] bg-[#2B2B2B] flex justify-between items-center">
                     <div className="flex items-center gap-3">
                        <div className="p-2 bg-[#3E8ED0]/10 rounded-lg text-[#3E8ED0]">
                           <Settings className="w-6 h-6" />
                        </div>
                        <div>
                           <h2 className="text-xl font-bold text-white">Application Settings</h2>
                           <p className="text-[10px] text-neutral-500 uppercase tracking-widest font-bold mt-0.5">Global Configuration & Defaults</p>
                        </div>
                     </div>
                     <div className="flex items-center gap-2">
                        <HelpButton topic={`settings-${settingsTab}`} className="p-1.5 hover:bg-[#3A3A3A] rounded-full text-neutral-400" iconClassName="w-5 h-5" />
                        <button
                           onClick={closeSettings}
                           title="Close"
                           className="p-1.5 hover:bg-[#3A3A3A] rounded-full text-neutral-400 hover:text-white transition"
                        >
                           <X className="w-6 h-6" />
                        </button>
                     </div>
                  </div>

                  <div className="flex-1 flex overflow-hidden">
                     {/* Sidebar */}
                     <div className="w-56 bg-[#1E1E1E] border-r border-[#323232] p-3 flex flex-col gap-1.5">
                        <h5 className="px-3 text-[10px] font-bold text-neutral-600 uppercase tracking-widest mb-1 mt-2">Preferences</h5>
                        {[
                           { id: "general", name: "General", icon: Monitor },
                           { id: "language", name: "Language", icon: Languages },
                           { id: "appearance", name: "Appearance", icon: Moon }
                        ].map((tab) => (
                           <button
                              key={tab.id}
                              onClick={() => setSettingsTab(tab.id)}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-all ${settingsTab === tab.id ? 'bg-[#3E8ED0] text-white shadow-lg' : 'text-neutral-400 hover:bg-[#323232] hover:text-neutral-200'}`}
                           >
                              <tab.icon className="w-4 h-4" />
                              {tab.name}
                           </button>
                        ))}

                        <h5 className="px-3 text-[10px] font-bold text-neutral-600 uppercase tracking-widest mb-1 mt-4">System</h5>
                        {[
                           { id: "defaults", name: "Server Defaults", icon: Database },
                           { id: "updates", name: "Updates", icon: RefreshCw },
                           { id: "curseforge", name: "CurseForge", icon: Flame },
                           { id: "account", name: "Account", icon: Users },
                           { id: "deleted", name: "Deleted Servers", icon: Trash2 },
                           { id: "advanced", name: "Advanced", icon: Shield }
                        ].map((tab) => (
                           <button
                              key={tab.id}
                              onClick={() => {
                                 setSettingsTab(tab.id);
                                 if (tab.id === "updates") checkSystemUpdates();
                              }}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-all ${settingsTab === tab.id ? 'bg-[#3E8ED0] text-white shadow-lg' : 'text-neutral-400 hover:bg-[#323232] hover:text-neutral-200'}`}
                           >
                              <tab.icon className="w-4 h-4" />
                              {tab.name}
                           </button>
                        ))}
                     </div>

                     {/* Content Area */}
                     <div className="flex-1 bg-[#1A1A1A] p-8 overflow-auto scrollbar-custom text-[#E0E0E0]">
                        {settingsTab === "general" && (
                           <div className="space-y-8 animate-in slide-in-from-bottom-2 duration-300">
                              <div>
                                 <h3 className="text-lg font-bold mb-1">General Settings</h3>
                                 <p className="text-sm text-neutral-500">Configure basic application behavior.</p>
                              </div>
                              <div className="space-y-4">
                                 <fieldset className="flex flex-col gap-3 p-4 bg-[#242424] rounded-lg border border-[#333]">
                                    <legend className="sr-only">Layout</legend>
                                    <div className="flex items-center gap-2">
                                       <span className="font-bold text-sm" aria-hidden="true">Layout</span>
                                       <HelpButton topic="layout" className="p-1 hover:bg-[#3A3A3A] rounded-full text-neutral-400" iconClassName="w-3.5 h-3.5" />
                                    </div>
                                    {([
                                       { value: "instance", label: "Instance view", help: "Works like Prism Launcher: open a server's console and settings from Edit." },
                                       { value: "console", label: "Console view", help: "Works like Pterodactyl or Crafty: selecting a server shows its live console, CPU/RAM and players on the main page, with Mods, Files, Server Settings and Backups as tabs." },
                                    ] as const).map(option => (
                                       <label key={option.value} className="flex items-start gap-3 cursor-pointer">
                                          <input
                                             type="radio"
                                             name="layout"
                                             value={option.value}
                                             checked={(globalSettings.layout || "instance") === option.value}
                                             onChange={() => setGlobalSettings({ ...globalSettings, layout: option.value })}
                                             className="mt-0.5 accent-[#3E8ED0]"
                                          />
                                          <span className="flex flex-col">
                                             <span className="text-sm font-medium">{option.label}</span>
                                             <span className="text-xs text-neutral-500">{option.help}</span>
                                          </span>
                                       </label>
                                    ))}
                                 </fieldset>
                                 <div className="flex items-center justify-between p-4 bg-[#242424] rounded-lg border border-[#333]">
                                    <div className="flex flex-col">
                                       <span className="font-bold text-sm">Automatic Refresh</span>
                                       <span className="text-xs text-neutral-500">Auto-update instance statuses every 5 seconds.</span>
                                    </div>
                                    <button
                                       onClick={() => setGlobalSettings({ ...globalSettings, autoRefresh: !globalSettings.autoRefresh })}
                                       className={`w-12 h-6 rounded-full transition-all relative ${globalSettings.autoRefresh ? 'bg-emerald-500' : 'bg-[#333]'}`}
                                    >
                                       <div className={`absolute top-1 w-4 h-4 bg-white rounded-full transition-all ${globalSettings.autoRefresh ? 'left-7' : 'left-1'}`} />
                                    </button>
                                 </div>
                                 <div className="flex items-center justify-between p-4 bg-[#242424] rounded-lg border border-[#333]">
                                    <div className="flex flex-col">
                                       <span className="font-bold text-sm">Show Snapshots</span>
                                       <span className="text-xs text-neutral-500">Show Minecraft snapshots in version selection by default.</span>
                                    </div>
                                    <button
                                       onClick={() => setGlobalSettings({ ...globalSettings, showSnapshots: !globalSettings.showSnapshots })}
                                       className={`w-12 h-6 rounded-full transition-all relative ${globalSettings.showSnapshots ? 'bg-[#3E8ED0]' : 'bg-[#333]'}`}
                                    >
                                       <div className={`absolute top-1 w-4 h-4 bg-white rounded-full transition-all ${globalSettings.showSnapshots ? 'left-7' : 'left-1'}`} />
                                    </button>
                                 </div>
                                 <div className="flex flex-col gap-2 p-4 bg-[#242424] rounded-lg border border-[#333]">
                                    <label htmlFor="backups-path" className="font-bold text-sm">Backup Folder</label>
                                    <span className="text-xs text-neutral-500">
                                       Where world backups are stored. Leave empty to keep them in each instance's <span className="font-mono">backups</span> folder.
                                       Otherwise each instance gets its own subfolder here. When running in Docker, the folder must be mounted into the Isopod container.
                                    </span>
                                    <input
                                       id="backups-path"
                                       type="text"
                                       placeholder="/servers/<instance>/backups"
                                       value={globalSettings.backupsPath || ""}
                                       onChange={(e) => setGlobalSettings({ ...globalSettings, backupsPath: e.target.value })}
                                       className="w-full bg-[#141414] border border-[#333] p-3 rounded-lg focus:outline-none focus:border-[#3E8ED0] text-xs font-mono text-neutral-300"
                                    />
                                 </div>
                                 <div className="flex flex-col gap-2 p-4 bg-[#242424] rounded-lg border border-[#333]">
                                    <label htmlFor="bedrock-address" className="font-bold text-sm">Bedrock Address</label>
                                    <span className="text-xs text-neutral-500">
                                       The IP address Bedrock players are told to connect to. Leave empty to use your public IP, which works for players outside your network once the port is forwarded. Enter your server's LAN IP (like 192.168.1.20) if only players on your network will join. Restart Bedrock servers after changing it.
                                    </span>
                                    <input
                                       id="bedrock-address"
                                       type="text"
                                       placeholder="Public IP (automatic)"
                                       value={globalSettings.bedrockAddress || ""}
                                       onChange={(e) => setGlobalSettings({ ...globalSettings, bedrockAddress: e.target.value })}
                                       className="w-full bg-[#141414] border border-[#333] p-3 rounded-lg focus:outline-none focus:border-[#3E8ED0] text-xs font-mono text-neutral-300"
                                    />
                                 </div>
                                 <div className="flex items-center justify-between gap-4 p-4 bg-[#242424] rounded-lg border border-[#333]">
                                    <div className="flex flex-col">
                                       <span className="font-bold text-sm">Dashboard Walkthrough</span>
                                       <span className="text-xs text-neutral-500">A short guided tour that points out where everything is on the dashboard.</span>
                                    </div>
                                    <button
                                       type="button"
                                       data-tour="replay-walkthrough"
                                       onClick={() => {
                                          closeSettings();
                                          tours.start(WELCOME_TOUR);
                                       }}
                                       className="flex-shrink-0 px-4 py-2 rounded-lg bg-[#3E8ED0] hover:bg-[#4B9BE0] text-white font-bold text-xs transition"
                                    >
                                       Replay Walkthrough
                                    </button>
                                 </div>
                              </div>
                           </div>
                        )}

                        {settingsTab === "language" && (
                           <div className="space-y-8 animate-in slide-in-from-bottom-2 duration-300">
                              <div>
                                 <h3 className="text-lg font-bold mb-1">Language</h3>
                                 <p className="text-sm text-neutral-500">Select your preferred interface language.</p>
                              </div>
                              <div className="grid grid-cols-2 gap-3">
                                 {['English', 'Spanish', 'French', 'German', 'Russian', 'Chinese', 'Japanese'].map((lang) => (
                                    <button
                                       key={lang}
                                       onClick={() => setGlobalSettings({ ...globalSettings, language: lang })}
                                       className={`flex items-center justify-between p-4 rounded-lg border transition-all ${globalSettings.language === lang ? 'border-[#3E8ED0] bg-[#3E8ED0]/10 text-white' : 'border-[#333] bg-[#242424] text-neutral-400 hover:border-[#444]'}`}
                                    >
                                       <span className="font-bold text-sm">{lang}</span>
                                       {globalSettings.language === lang && <Check className="w-4 h-4" />}
                                    </button>
                                 ))}
                              </div>
                           </div>
                        )}

                        {settingsTab === "appearance" && (
                           <div className="space-y-8 animate-in slide-in-from-bottom-2 duration-300">
                              <div>
                                 <h3 className="text-lg font-bold mb-1">Appearance</h3>
                                 <p className="text-sm text-neutral-500">Customize the look and feel of Isopod.</p>
                              </div>
                              <div className="grid grid-cols-2 gap-4">
                                 {[
                                    { id: 'Dark', name: 'Dark Mode', icon: Moon },
                                    { id: 'Light', name: 'Light Mode', icon: Sun }
                                 ].map((theme) => (
                                    <button
                                       key={theme.id}
                                       onClick={() => setGlobalSettings({ ...globalSettings, theme: theme.id })}
                                       className={`flex flex-col items-center gap-3 p-6 rounded-xl border transition-all ${globalSettings.theme === theme.id ? 'border-[#3E8ED0] bg-[#3E8ED0]/15' : 'border-[#333] bg-[#242424] grayscale opacity-60 hover:grayscale-0 hover:opacity-100 hover:border-[#444]'}`}
                                    >
                                       <theme.icon className={`w-8 h-8 ${globalSettings.theme === theme.id ? 'text-[#3E8ED0]' : 'text-neutral-500'}`} />
                                       <span className={`font-bold text-sm ${globalSettings.theme === theme.id ? 'text-white' : 'text-neutral-400'}`}>{theme.name}</span>
                                    </button>
                                 ))}
                              </div>
                           </div>
                        )}

                        {settingsTab === "defaults" && (
                           <div className="space-y-8 animate-in slide-in-from-bottom-2 duration-300">
                              <div>
                                 <h3 className="text-lg font-bold mb-1">Server Defaults</h3>
                                 <p className="text-sm text-neutral-500">Initial values for new server instances.</p>
                              </div>
                              <div className="space-y-6">
                                 <div className="flex flex-col gap-2">
                                    <label className="text-[10px] font-bold text-neutral-500 uppercase tracking-widest">Default Port Range Start</label>
                                    <input
                                       type="number"
                                       value={globalSettings.defaultPort}
                                       onChange={(e) => setGlobalSettings({ ...globalSettings, defaultPort: e.target.value })}
                                       className="w-full bg-[#141414] border border-[#333] p-3 rounded-lg focus:outline-none focus:border-[#3E8ED0] text-sm font-mono text-emerald-400"
                                    />
                                 </div>
                                 <div className="flex flex-col gap-2">
                                    <label className="text-[10px] font-bold text-neutral-500 uppercase tracking-widest">Default Mod Loader</label>
                                    <div className="grid grid-cols-5 gap-2">
                                       {['VANILLA', 'FABRIC', 'FORGE', 'QUILT', 'NEOFORGE'].map((loader) => (
                                          <button
                                             key={loader}
                                             onClick={() => setGlobalSettings({ ...globalSettings, defaultLoader: loader })}
                                             className={`py-2 rounded-md border text-[10px] font-bold transition-all ${globalSettings.defaultLoader === loader ? 'border-[#3E8ED0] bg-[#3E8ED0] text-white' : 'border-[#333] bg-[#242424] text-neutral-500 hover:border-[#444]'}`}
                                          >
                                             {loader}
                                          </button>
                                       ))}
                                    </div>
                                 </div>

                                 <div className="flex flex-col gap-3 pt-2 text-[#E0E0E0]">
                                    <label className="text-[10px] font-bold text-neutral-500 uppercase tracking-widest pl-1">Default RAM Allocation</label>
                                    <div className="flex gap-3">
                                       <input
                                          type="text"
                                          value={globalSettings.defaultMemory}
                                          onChange={(e) => setGlobalSettings({ ...globalSettings, defaultMemory: e.target.value })}
                                          placeholder="1G"
                                          className="flex-1 bg-[#141414] border border-[#333] p-3 rounded-lg focus:outline-none focus:border-[#3E8ED0] text-sm font-mono text-[#3E8ED0]"
                                       />
                                       <div className="flex bg-[#242424] rounded-lg p-1 border border-[#333] gap-1">
                                          {['1G', '2G', '4G', '6G', '8G'].map(m => (
                                             <button
                                                key={m}
                                                type="button"
                                                onClick={() => setGlobalSettings({ ...globalSettings, defaultMemory: m })}
                                                className={`px-4 py-1.5 rounded-md text-[10px] font-bold transition-all ${globalSettings.defaultMemory === m ? 'bg-[#3E8ED0] text-white' : 'text-neutral-500 hover:text-white'}`}
                                             >
                                                {m}
                                             </button>
                                          ))}
                                       </div>
                                    </div>
                                    <p className="text-[10px] text-neutral-600 px-1">Memory allocated to new Minecraft server instances by default.</p>
                                 </div>

                                 <div className="pt-4 border-t border-[#333] space-y-4">
                                    <div className="flex items-center justify-between">
                                       <div className="flex flex-col">
                                          <span className="font-bold text-sm text-neutral-200">Default Whitelist</span>
                                          <span className="text-xs text-neutral-500">Enable whitelist by default for new servers.</span>
                                       </div>
                                       <button
                                          onClick={() => setGlobalSettings({ ...globalSettings, defaultWhitelistEnabled: !globalSettings.defaultWhitelistEnabled })}
                                          className={`w-12 h-6 rounded-full transition-all relative ${globalSettings.defaultWhitelistEnabled ? 'bg-amber-500' : 'bg-[#333]'}`}
                                       >
                                          <div className={`absolute top-1 w-4 h-4 bg-white rounded-full transition-all ${globalSettings.defaultWhitelistEnabled ? 'left-7' : 'left-1'}`} />
                                       </button>
                                    </div>

                                    <div className="space-y-3 pt-2 border-t border-[#333]">
                                       <label className="text-[10px] font-bold text-neutral-500 uppercase tracking-widest block">Default Whitelisted Players ({globalSettings.defaultWhitelistUsers.length})</label>
                                          <div className="flex gap-2">
                                             <div className="relative flex-1">
                                                <div className="absolute left-3 top-1/2 -translate-y-1/2 w-5 h-5 rounded-sm bg-[#1A1A1A] border border-[#333] flex items-center justify-center overflow-hidden">
                                                   {whitelistPreview ? (
                                                      <img
                                                         src={playerAvatarUrl(whitelistPreview.uuid || whitelistPreview.name, 32)}
                                                         referrerPolicy="no-referrer"
                                                         alt=""
                                                         className="w-full h-full"
                                                         onError={(e) => {
                                                            showFallbackAvatar(e.currentTarget, newWhitelistUser, 32);
                                                         }}
                                                      />
                                                   ) : (
                                                      <Users className="w-3 h-3 text-neutral-500" />
                                                   )}
                                                </div>
                                                <input
                                                   type="text"
                                                   value={newWhitelistUser}
                                                   onChange={(e) => setNewWhitelistUser(e.target.value)}
                                                   onKeyDown={(e) => {
                                                      if (e.key === 'Enter' && newWhitelistUser) {
                                                         if (!globalSettings.defaultWhitelistUsers.includes(newWhitelistUser.trim())) {
                                                            setGlobalSettings({
                                                               ...globalSettings,
                                                               defaultWhitelistUsers: [...globalSettings.defaultWhitelistUsers, newWhitelistUser.trim()]
                                                            });
                                                         }
                                                         setNewWhitelistUser("");
                                                         setWhitelistPreview(null);
                                                      }
                                                   }}
                                                   placeholder="Add username..."
                                                   className="w-full bg-[#141414] border border-[#333] pl-10 pr-4 py-2.5 rounded-lg focus:outline-none focus:border-amber-500/50 text-sm placeholder:text-neutral-700"
                                                />
                                                {isVerifyingUser && (
                                                   <div className="absolute right-3 top-1/2 -translate-y-1/2">
                                                      <RefreshCw className="w-3 h-3 animate-spin text-neutral-600" />
                                                   </div>
                                                )}

                                                {/* Dropdown Suggestions */}
                                                {newWhitelistUser.length >= 1 && (
                                                   <div className="absolute top-full left-0 right-0 mt-1 bg-[#1E1E1E] border border-[#333] rounded-lg shadow-2xl z-50 overflow-hidden animate-in fade-in slide-in-from-top-1 duration-200">
                                                      {seenPlayers.filter(p => p.name.toLowerCase().includes(newWhitelistUser.toLowerCase())).slice(0, 5).map(p => (
                                                         <div
                                                            key={p.uuid}
                                                            onClick={() => {
                                                               setNewWhitelistUser(p.name);
                                                               setWhitelistPreview(p);
                                                            }}
                                                            className="flex items-center gap-3 px-4 py-2.5 hover:bg-[#333] cursor-pointer border-b border-[#282828] last:border-0 group"
                                                         >
                                                            <img src={playerAvatarUrl(p.uuid || p.name, 16)} alt="" className="w-4 h-4 rounded-sm" onError={(e) => { showFallbackAvatar(e.currentTarget, p.name, 16); }} />
                                                            <span className="text-sm font-medium text-neutral-300 group-hover:text-white truncate min-w-0" title={p.name}>{p.name}</span>
                                                            <span className="text-[10px] text-neutral-600 font-mono ml-auto shrink-0">RECENT</span>
                                                         </div>
                                                      ))}
                                                   </div>
                                                )}
                                             </div>
                                             <button
                                                onClick={() => {
                                                   if (newWhitelistUser.trim() && !globalSettings.defaultWhitelistUsers.includes(newWhitelistUser.trim())) {
                                                      setGlobalSettings({
                                                         ...globalSettings,
                                                         defaultWhitelistUsers: [...globalSettings.defaultWhitelistUsers, newWhitelistUser.trim()]
                                                      });
                                                      setNewWhitelistUser("");
                                                      setWhitelistPreview(null);
                                                   }
                                                }}
                                                className="px-4 py-2 bg-[#333] hover:bg-[#444] rounded-lg text-sm font-bold transition-all border border-[#444]"
                                             >
                                                Add
                                             </button>
                                          </div>
                                          {whitelistProblem && <p role="status" className="text-xs text-amber-400 message-warning">{lookupMessage(whitelistProblem)}</p>}

                                          <div className="flex flex-wrap gap-2 min-h-[40px] p-3 bg-[#141414] rounded-lg border border-[#333]">
                                             {globalSettings.defaultWhitelistUsers.length === 0 ? (
                                                <span className="text-xs text-neutral-600 italic text-center w-full py-2">No default users added.</span>
                                             ) : (
                                                globalSettings.defaultWhitelistUsers.map(user => (
                                                   <div key={user} className="flex items-center gap-2 px-2.5 py-1 bg-[#242424] border border-[#333] rounded-md text-xs group hover:border-amber-500/30 transition-colors max-w-full min-w-0">
                                                      <img src={playerAvatarUrl(user, 16)} alt="" className="w-3 h-3 rounded-sm shrink-0" onError={(e) => { showFallbackAvatar(e.currentTarget, user, 16); }} />
                                                      <span className="text-neutral-300 font-medium truncate min-w-0" title={user}>{user}</span>
                                                      <button
                                                         onClick={() => {
                                                            setGlobalSettings({
                                                               ...globalSettings,
                                                               defaultWhitelistUsers: globalSettings.defaultWhitelistUsers.filter(u => u !== user)
                                                            });
                                                         }}
                                                         className="text-neutral-600 hover:text-red-400 opacity-0 group-hover:opacity-100 transition-all"
                                                      >
                                                         <X className="w-3 h-3 text-red-400" />
                                                      </button>
                                                   </div>
                                                ))
                                             )}
                                          </div>
                                       </div>
                                    </div>
                              </div>
                           </div>
                        )}

                        {settingsTab === "account" && <AccountSettings />}
                        {settingsTab === "curseforge" && <CurseForgeSettings />}
                        {settingsTab === "deleted" && <DeletedServers confirm={showConfirm} onRestored={() => { fetchInstances(); fetchGroups(); }} />}

                        {settingsTab === "advanced" && (
                           <div className="space-y-8 animate-in slide-in-from-bottom-2 duration-300">
                              <div className="p-6 bg-amber-500/10 border border-amber-500/20 rounded-xl flex gap-4">
                                 <AlertCircle className="w-8 h-8 text-amber-500 flex-shrink-0" />
                                 <div className="space-y-2">
                                    <h3 className="text-amber-500 font-bold">Advanced Settings</h3>
                                    <p className="text-xs text-neutral-400 leading-relaxed">
                                       These settings can affect application stability and security.
                                       Only modify them if you know what you are doing.
                                    </p>
                                 </div>
                              </div>
                              <div className="space-y-4">
                                 <div className="flex flex-col gap-2">
                                    <label className="text-[10px] font-bold text-neutral-500 uppercase tracking-widest">Docker Socket Path</label>
                                    <input
                                       type="text"
                                       value={globalSettings.dockerSocket || "/var/run/docker.sock"}
                                       onChange={(e) => setGlobalSettings({ ...globalSettings, dockerSocket: e.target.value })}
                                       className="w-full bg-[#141414] border border-[#333] p-3 rounded-lg focus:outline-none focus:border-[#3E8ED0] text-xs font-mono text-neutral-300"
                                    />
                                 </div>
                                 <button
                                     onClick={handleExportSystemLogs}
                                     className="w-full py-3 bg-[#333] hover:bg-[#3E8ED0]/20 text-[#3E8ED0] hover:text-white font-bold rounded-lg border border-[#444] hover:border-[#3E8ED0]/50 transition-all text-xs flex items-center justify-center gap-2">
                                    <FileText className="w-4 h-4" />
                                     EXPORT ISOPOD'S APPLICATION LOG
                                 </button>
                                 <p className="text-xs text-neutral-500">
                                    Isopod's own log, for bug reports. It doesn't include your Minecraft servers' output; that's in each server's Console.
                                 </p>
                              </div>
                           </div>
                        )}

                        {settingsTab === "updates" && (
                           <div className="space-y-8 animate-in slide-in-from-bottom-2 duration-300">
                              <div className="flex justify-between items-start">
                                 <div>
                                    <h3 className="text-lg font-bold mb-1">Updates</h3>
                                    <p className="text-sm text-neutral-500">Manage Isopod application updates.</p>
                                 </div>
                                 <button
                                    onClick={() => checkSystemUpdates(true)}
                                    disabled={isCheckingUpdates}
                                    className="p-2 hover:bg-[#333] rounded-lg transition-colors text-[#3E8ED0] disabled:opacity-50"
                                 >
                                    <RefreshCw className={`w-5 h-5 ${isCheckingUpdates ? 'animate-spin' : ''}`} />
                                 </button>
                              </div>

                              {updateInfo && (
                                 <div className="space-y-6">
                                    <div className="bg-[#242424] border border-[#3A3A3A] rounded-xl overflow-hidden shadow-sm">
                                       <div className="p-6 flex items-center justify-between bg-gradient-to-r from-[#242424] to-[#2A2A2A]">
                                          <div className="flex items-center gap-6">
                                             <div className="flex flex-col items-center">
                                                <span className="text-[10px] font-bold text-neutral-500 uppercase tracking-widest mb-1">Current</span>
                                                <div className="bg-[#1A1A1A] border border-[#333] px-4 py-2 rounded-lg font-mono text-xs font-bold text-neutral-400">{updateInfo.current_version}</div>
                                             </div>
                                             <ChevronRight className="w-5 h-5 text-neutral-700 mt-4" />
                                             <div className="flex flex-col items-center">
                                                <span className={`text-[10px] font-bold uppercase tracking-widest mb-1 ${updateInfo.has_update ? 'text-emerald-500' : 'text-neutral-500'}`}>Latest</span>
                                                <div className={`px-4 py-2 rounded-lg font-mono text-xs font-bold border transition-all ${updateInfo.has_update ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-400 shadow-[0_0_15px_rgba(16,185,129,0.1)]' : 'bg-[#1A1A1A] border-[#333] text-neutral-400'}`}>
                                                   {updateInfo.latest_version}
                                                </div>
                                             </div>
                                          </div>

                                          {updateInfo.failed_version && (
                                             <div className="flex items-center gap-2 text-red-400 text-xs font-bold bg-red-500/10 px-4 py-2 rounded-lg border border-red-500/20">
                                                <AlertTriangle className="w-4 h-4" /> {updateInfo.failed_version} didn't start, so Isopod went back
                                             </div>
                                          )}
                                          {updateInfo.has_update && !updateInfo.can_self_update ? (
                                             <div className="flex items-center gap-2 text-amber-400 text-xs font-bold bg-amber-500/10 px-4 py-2 rounded-lg border border-amber-500/20">
                                                <AlertTriangle className="w-4 h-4" /> Update available
                                             </div>
                                          ) : updateInfo.has_update ? (
                                             <button
                                                onClick={performSystemUpdate}
                                                disabled={isUpdatingSystem}
                                                className="px-6 py-2.5 bg-emerald-500 hover:bg-emerald-600 text-white rounded-lg font-bold text-sm shadow-xl shadow-emerald-500/10 transition-all flex items-center gap-2"
                                             >
                                                {isUpdatingSystem ? <RefreshCw className="w-4 h-4 animate-spin" /> : <RefreshCw className="w-4 h-4" />}
                                                Update Now
                                             </button>
                                          ) : (
                                             <div className="flex items-center gap-2 text-emerald-500 text-xs font-bold bg-emerald-500/10 px-4 py-2 rounded-lg border border-emerald-500/20">
                                                <Check className="w-4 h-4" /> Up to date
                                             </div>
                                          )}
                                       </div>

                                       {updateInfo.has_update && !updateInfo.can_self_update && (
                                          <div className="p-6 border-t border-[#3A3A3A] bg-[#1E1E1E] text-sm text-neutral-300 space-y-3">
                                             <p>This update can't be installed from the dashboard. To install {updateInfo.latest_version}, run these in the folder you cloned Isopod into, on the machine hosting it:</p>
                                             <pre className="bg-[#111] border border-[#333] rounded-lg p-3 font-mono text-xs text-neutral-200 overflow-x-auto">{"git pull\ndocker compose up -d --build"}</pre>
                                             <p className="text-xs text-neutral-400">Use the Compose file from your install. If you use the original Docker-in-Docker setup, add <code>-f isopod-compose.yml</code>. On macOS, keep <code>COMPOSE_FILE</code> in <code>.env</code>.</p>
                                          </div>
                                       )}

                                       {updateInfo.has_update && (
                                          <div className="p-6 border-t border-[#3A3A3A] bg-[#1E1E1E]">
                                             <div className="flex items-center gap-2 mb-4">
                                                <FileText className="w-4 h-4 text-[#3E8ED0]" />
                                                <h4 className="text-xs font-bold text-neutral-300 uppercase tracking-wider">Release Notes</h4>
                                             </div>
                                             <div className="bg-[#141414] border border-[#333] p-4 rounded-lg text-xs text-neutral-400 font-sans leading-relaxed whitespace-pre-wrap max-h-[200px] overflow-auto scrollbar-custom">
                                                {updateInfo.release_notes}
                                             </div>
                                             <div className="mt-4 flex items-center gap-2 text-[10px] text-neutral-600">
                                                <Globe className="w-3 h-3" /> Published on {new Date(updateInfo.published_at).toLocaleDateString()}
                                             </div>
                                          </div>
                                       )}
                                    </div>

                                    <div className="bg-[#3E8ED0]/5 border border-[#3E8ED0]/20 p-4 rounded-lg flex gap-3 items-start">
                                       <AlertCircle className="w-5 h-5 text-[#3E8ED0] mt-0.5" />
                                       <p className="text-[11px] text-neutral-500 leading-relaxed">
                                          Updates will preserve all your instance data, world files, and configurations. The application will experience a brief downtime while it restarts with the new version.
                                       </p>
                                    </div>
                                 </div>
                              )}

                              {!updateInfo && isCheckingUpdates && (
                                 <div className="flex flex-col items-center justify-center p-12 gap-4">
                                    <RefreshCw className="w-8 h-8 text-[#3E8ED0] animate-spin" />
                                    <span className="text-sm font-medium text-neutral-500">Retrieving update information...</span>
                                 </div>
                              )}
                           </div>
                        )}
                     </div>
                  </div>

                  {/* Footer */}
                  <div className="p-6 bg-[#2D2D2D] border-t border-[#3A3A3A] flex justify-between items-center px-8 shadow-inner">
                     <div className="flex items-center gap-3">
                        {globalSettingsDirty && (
                           <div className="flex items-center gap-2 text-amber-500 text-xs font-bold">
                              <AlertCircle className="w-4 h-4" />
                              UNSAVED CHANGES
                           </div>
                        )}
                     </div>
                     <div className="flex gap-3">
                        <button
                           onClick={closeSettings}
                           className="px-6 py-2.5 rounded-lg text-neutral-400 hover:bg-[#3A3A3A] hover:text-white font-bold transition-all text-sm"
                        >
                           {globalSettingsDirty ? "Discard Changes" : "Close"}
                        </button>
                        <button
                           onClick={handleSaveGlobalSettings}
                           disabled={isSavingGlobal || !globalSettingsDirty}
                           className={`px-8 py-2.5 rounded-lg flex items-center gap-2 font-bold transition-all shadow-xl text-sm ${!globalSettingsDirty
                                 ? 'bg-neutral-800 text-neutral-500 cursor-not-allowed opacity-50 border border-neutral-700'
                                 : 'bg-[#3E8ED0] hover:bg-[#2B6A9E] text-white shadow-[#3E8ED0]/15'
                              }`}
                        >
                           {isSavingGlobal ? <RefreshCw className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
                           Save Settings
                        </button>
                     </div>
                  </div>
               </div>
            </div>
         )}
         {modContextMenu && editorOpen && editTab === "mods" && (
            <div
               role="menu"
               className="fixed z-[1000] w-[220px] max-h-[calc(100vh-16px)] overflow-y-auto bg-[#2A2A2A] border border-[#3A3A3A] rounded-lg shadow-2xl py-1 text-xs text-neutral-200 animate-in fade-in zoom-in duration-150"
               style={{
                  top: Math.min(modContextMenu.y, Math.max(8, window.innerHeight - 250)),
                  left: Math.min(modContextMenu.x, Math.max(8, window.innerWidth - 228))
               }}
               onClick={(e) => e.stopPropagation()}
            >
               <div className="px-3 py-1.5 text-[10px] font-bold text-neutral-500 uppercase tracking-widest border-b border-[#3A3A3A] mb-1">
                  {selectedMods.length} {selectedMods.length === 1 ? "mod" : "mods"} selected
               </div>
               <button
                  disabled={selectedDisabledMods.length === 0}
                  onClick={() => { setModContextMenu(null); toggleMods(selectedDisabledMods, true); }}
                  className={`w-full text-left px-3 py-1.5 flex items-center gap-2 transition-colors ${selectedDisabledMods.length > 0
                     ? 'hover:bg-[#3E8ED0] hover:text-white'
                     : 'text-neutral-600 cursor-not-allowed'}`}
               >
                  <Check className="w-3.5 h-3.5" /> {selectedMods.length > 1 ? `Enable (${selectedDisabledMods.length})` : "Enable"}
               </button>
               <button
                  disabled={selectedEnabledMods.length === 0}
                  onClick={() => { setModContextMenu(null); toggleMods(selectedEnabledMods, false); }}
                  className={`w-full text-left px-3 py-1.5 flex items-center gap-2 transition-colors ${selectedEnabledMods.length > 0
                     ? 'hover:bg-[#3E8ED0] hover:text-white'
                     : 'text-neutral-600 cursor-not-allowed'}`}
               >
                  <Check className="w-3.5 h-3.5" /> {selectedMods.length > 1 ? `Disable (${selectedEnabledMods.length})` : "Disable"}
               </button>
               <button
                  disabled={selectedMods.length === 0}
                  onClick={() => { setModContextMenu(null); deleteMods(selectedMods); }}
                  className={`w-full text-left px-3 py-1.5 flex items-center gap-2 transition-colors ${selectedMods.length > 0
                     ? 'text-red-400 hover:bg-red-600 hover:text-white'
                     : 'text-neutral-600 cursor-not-allowed'}`}
               >
                  <Trash2 className="w-3.5 h-3.5" /> {selectedMods.length > 1 ? `Remove (${selectedMods.length})` : "Remove"}
               </button>
               <div className="h-px bg-[#3A3A3A] my-1" />
               <button
                  disabled={!selectedModHomepage}
                  onClick={() => {
                     openModHomepage(selectedModHomepage);
                     setModContextMenu(null);
                  }}
                  title={selectedMod && !selectedModHomepage ? "No valid HTTP/HTTPS homepage URL for this mod" : undefined}
                  className={`w-full text-left px-3 py-1.5 flex items-center gap-2 transition-colors ${selectedModHomepage
                     ? 'hover:bg-[#3E8ED0] hover:text-white'
                     : 'text-neutral-600 cursor-not-allowed'}`}
               >
                  <ExternalLink className="w-3.5 h-3.5" /> View Homepage
               </button>
            </div>
         )}
         {contextMenu && (
            <div
               className="fixed z-[1000] w-[220px] bg-[#2A2A2A] border border-[#3A3A3A] rounded-lg shadow-2xl py-1 animate-in fade-in zoom-in duration-150"
               style={{
                  top: contextMenu.y + 400 > window.innerHeight ? contextMenu.y - 400 : contextMenu.y,
                  left: contextMenu.x + 220 > window.innerWidth ? contextMenu.x - 220 : contextMenu.x
               }}
               onClick={(e) => e.stopPropagation()}
            >
               <div className="px-3 py-1.5 text-[10px] font-bold text-neutral-500 uppercase tracking-widest border-b border-[#3A3A3A] mb-1 truncate">
                  {instances.find(i => i.id === contextMenu.instanceId)?.name || 'Instance'}
               </div>

               <button
                  onClick={() => { handleRename(contextMenu.instanceId); setContextMenu(null); }}
                  className="w-full flex items-center gap-3 px-3 py-2 text-sm text-neutral-300 hover:bg-[#3E8ED0] hover:text-white transition-colors text-left"
               >
                  <Pencil className="w-4 h-4" /> Rename
               </button>
               <button
                  onClick={(e) => {
                     e.stopPropagation();
                     setPendingIconId(contextMenu.instanceId);
                     iconInputRef.current?.click();
                     setContextMenu(null);
                  }}
                  className="w-full flex items-center gap-3 px-3 py-2 text-sm text-neutral-300 hover:bg-[#3E8ED0] hover:text-white transition-colors text-left"
               >
                  <Image className="w-4 h-4 text-sky-400" /> Change Icon
               </button>

               <div className="h-px bg-[#3A3A3A] my-1"></div>

               {(() => {
                  const isRunning = statuses[contextMenu.instanceId]?.is_running;
                  return (
                     <>
                        <button
                           disabled={isRunning}
                           onClick={(e) => { handleStart(contextMenu.instanceId, e as any); setContextMenu(null); }}
                           className={`w-full flex items-center justify-between px-3 py-2 text-sm transition-colors text-left ${isRunning
                                 ? 'text-neutral-600 cursor-not-allowed opacity-40'
                                 : 'text-neutral-300 hover:bg-[#3E8ED0] hover:text-white'
                              }`}
                        >
                           <div className="flex items-center gap-3">
                              <Play className="w-4 h-4" /> Start
                           </div>
                           <ChevronRight className="w-3.5 h-3.5 opacity-50" />
                        </button>
                        <button
                           disabled={!isRunning}
                           onClick={() => { handleRestart(contextMenu.instanceId); setContextMenu(null); }}
                           className={`w-full flex items-center gap-3 px-3 py-2 text-sm transition-colors text-left ${!isRunning
                                 ? 'text-neutral-600 cursor-not-allowed opacity-40'
                                 : 'text-neutral-300 hover:bg-[#3E8ED0] hover:text-white'
                              }`}
                           title={isRunning ? "Stops the server safely, then starts it again" : "Server is offline"}
                        >
                           <RotateCcw className="w-4 h-4" /> Restart
                        </button>
                        <button
                           disabled={!isRunning}
                           onClick={(e) => { handleStop(contextMenu.instanceId, e as any); setContextMenu(null); }}
                           className={`w-full flex items-center gap-3 px-3 py-2 text-sm transition-colors text-left ${!isRunning
                                 ? 'text-neutral-600 cursor-not-allowed opacity-40'
                                 : 'text-amber-500 hover:bg-amber-500 hover:text-white'
                              }`}
                           title={isRunning ? "Saves the world, then stops the server" : "Server is offline"}
                        >
                           <Square className="w-4 h-4" /> Stop
                        </button>
                        <button
                           disabled={!isRunning}
                           onClick={(e) => { handleKill(contextMenu.instanceId, e as any); setContextMenu(null); }}
                           className={`w-full flex items-center gap-3 px-3 py-2 text-sm transition-colors text-left ${!isRunning
                                 ? 'text-neutral-600 cursor-not-allowed opacity-40'
                                 : 'text-red-400 hover:bg-red-600 hover:text-white'
                              }`}
                           title={isRunning ? "Powers the server off at once without saving. Use only if it's stuck" : "Server is offline"}
                        >
                           <Skull className="w-4 h-4" /> Force Kill
                        </button>
                     </>
                  );
               })()}

               <div className="h-px bg-[#3A3A3A] my-1"></div>

               <button
                  onClick={() => { setSelectedId(contextMenu.instanceId); openEditModal(); setContextMenu(null); }}
                  className="w-full flex items-center gap-3 px-3 py-2 text-sm text-neutral-300 hover:bg-[#3E8ED0] hover:text-white transition-colors text-left"
               >
                  <List className="w-4 h-4" /> Edit...
               </button>
               <button
                  onClick={() => { handleChangeGroup(contextMenu.instanceId); setContextMenu(null); }}
                  className="w-full flex items-center gap-3 px-3 py-2 text-sm text-neutral-300 hover:bg-[#3E8ED0] hover:text-white transition-colors text-left"
               >
                  <Tag className="w-4 h-4 text-sky-400" /> Change Group...
               </button>
               <button
                  onClick={() => {
                     setIsGlobalBrowser(false);
                     setIsEditModalOpen(true);
                     setEditTab("files");
                     fetchFileList(contextMenu.instanceId);
                     setContextMenu(null);
                  }}
                  className="w-full flex items-center gap-3 px-3 py-2 text-sm text-neutral-300 hover:bg-[#3E8ED0] hover:text-white transition-colors text-left"
               >
                  <Folder className="w-4 h-4" /> Folder
               </button>
               <button
                  onClick={() => { handleExport(contextMenu.instanceId); setContextMenu(null); }}
                  className="w-full flex items-center justify-between px-3 py-2 text-sm text-neutral-300 hover:bg-[#3E8ED0] hover:text-white transition-colors text-left"
               >
                  <div className="flex items-center gap-3">
                     <Share className="w-4 h-4" /> Export...
                  </div>
                  <ChevronRight className="w-3.5 h-3.5 opacity-50" />
               </button>
               <button
                  onClick={() => { handleDuplicate(contextMenu.instanceId); setContextMenu(null); }}
                  className="w-full flex items-center gap-3 px-3 py-2 text-sm text-neutral-300 hover:bg-[#3E8ED0] hover:text-white transition-colors text-left"
               >
                  <Copy className="w-4 h-4" /> Duplicate
               </button>
               <button
                  onClick={() => { setDeleteTarget(contextMenu.instanceId); setContextMenu(null); }}
                  className="w-full flex items-center gap-3 px-3 py-2 text-sm text-red-400 hover:bg-red-500 hover:text-white transition-colors text-left"
               >
                  <Trash2 className="w-4 h-4" /> Delete
               </button>
            </div>
         )}
         {dialog && (
            <div onMouseDown={onBackdrop(() => dialog.onResult(null))} className="fixed inset-0 z-[2000] flex items-center justify-center bg-black/70 p-4 animate-in fade-in duration-200">
               <div className="bg-[#2A2A2A] border border-[#3A3A3A] rounded-lg shadow-2xl w-full max-w-lg max-h-[85vh] flex flex-col overflow-hidden animate-in zoom-in duration-200">
                  <div className="px-6 py-4 border-b border-[#323232] bg-[#242424] flex items-center gap-3 shrink-0">
                     {dialog.type === 'alert' && <AlertCircle className="w-5 h-5 text-amber-500" />}
                     {dialog.type === 'confirm' && <HelpCircle className="w-5 h-5 text-[#3E8ED0]" />}
                     {dialog.type === 'prompt' && <Edit className="w-5 h-5 text-[#3E8ED0]" />}
                     <h3 className="font-bold text-white tracking-wide uppercase text-[10px] truncate min-w-0" title={dialog.title}>{dialog.title}</h3>
                  </div>
                  <div className="p-6 overflow-y-auto max-h-[60vh] scrollbar-custom">
                     <p className="text-neutral-300 text-sm leading-relaxed mb-4 whitespace-pre-wrap break-words">{dialog.message}</p>
                     {dialog.type === 'prompt' && (
                        <input
                           autoFocus
                           id="dialog-input"
                           type="text"
                           defaultValue={dialog.defaultValue}
                           onKeyDown={(e) => {
                              if (e.key === 'Enter') dialog.onResult(e.currentTarget.value);
                           }}
                           className="w-full bg-[#1A1A1A] border border-[#3A3A3A] px-3 py-2 rounded text-white focus:outline-none focus:border-[#3E8ED0] text-sm"
                        />
                     )}
                     {dialog.type === 'select' && (
                        <select
                           autoFocus
                           id="dialog-select"
                           defaultValue={dialog.defaultValue || (dialog.options?.[0] || "")}
                           onKeyDown={(e) => {
                              if (e.key === 'Enter') dialog.onResult(e.currentTarget.value);
                           }}
                           className="w-full bg-[#1A1A1A] border border-[#3A3A3A] px-3 py-2 rounded text-white focus:outline-none focus:border-[#3E8ED0] text-sm"
                        >
                           {dialog.options?.map((opt) => (
                              <option key={opt} value={opt} className="bg-[#2A2A2A] text-white">
                                 {opt}
                              </option>
                           ))}
                        </select>
                     )}
                  </div>
                  <div className="px-6 py-4 bg-[#242424] border-t border-[#323232] flex justify-end gap-3">
                     {(dialog.type === 'confirm' || dialog.type === 'prompt' || dialog.type === 'select') && (
                        <button
                           onClick={() => dialog.onResult(null)}
                           className="px-4 py-2 text-[10px] font-bold text-neutral-400 hover:text-white transition-colors uppercase tracking-widest"
                        >
                           {dialog.cancelLabel || "Cancel"}
                        </button>
                     )}
                     <button
                        autoFocus={dialog.type !== 'prompt' && dialog.type !== 'select'}
                        onClick={() => {
                           if (dialog.type === 'prompt') {
                              const input = document.getElementById('dialog-input') as HTMLInputElement;
                              dialog.onResult(input?.value || "");
                           } else if (dialog.type === 'select') {
                              const select = document.getElementById('dialog-select') as HTMLSelectElement;
                              dialog.onResult(select?.value || "");
                           } else {
                              dialog.onResult(true);
                           }
                        }}
                        className="px-6 py-2 bg-[#3E8ED0] hover:bg-[#2B6A9E] text-white font-bold rounded text-[10px] transition-all shadow-lg shadow-[#3E8ED0]/15 uppercase tracking-widest"
                     >
                        {dialog.confirmLabel || "OK"}
                     </button>
                  </div>
               </div>
            </div>
         )}
         {isExportModalOpen && (
            <div onMouseDown={onBackdrop(() => { if (!isExporting) closeExport(); })} className="fixed inset-0 z-[1000] flex items-center justify-center bg-black/70 p-4 animate-in fade-in duration-200">
               <div className="bg-[#2A2A2A] border border-[#3A3A3A] rounded-lg shadow-2xl w-full max-w-md overflow-hidden animate-in zoom-in duration-200">
                  <div className="px-6 py-4 border-b border-[#323232] bg-[#242424] flex items-center justify-between">
                     <div className="flex items-center gap-2">
                        <Share className="w-5 h-5 text-sky-400" />
                        <h3 className="font-bold text-white tracking-wide uppercase text-[10px] tracking-widest">Export Instance</h3>
                     </div>
                     <button
                        onClick={closeExport}
                        aria-label="Close"
                        className="p-1 hover:bg-[#323232] rounded-full text-neutral-400 hover:text-white transition"
                     >
                        <X className="w-4 h-4" />
                     </button>
                  </div>
                  <div className="p-6 flex flex-col gap-4">
                     <p className="text-neutral-300 text-sm leading-relaxed">
                        Select the components you want to include in the backup zip for <strong className="text-white break-all">{instances.find(i => i.id === exportInstanceId)?.name}</strong>:
                     </p>

                     <div className="flex flex-col gap-3">
                        <label className="flex items-start gap-3 p-3 bg-[#202020] hover:bg-[#252525] rounded-lg border border-[#333] cursor-pointer transition select-none">
                           <input
                              type="checkbox"
                              checked={exportWorld}
                              disabled={isExporting}
                              onChange={(e) => setExportWorld(e.target.checked)}
                              className="mt-1 accent-sky-500 rounded border-neutral-600 focus:ring-sky-500"
                           />
                           <div className="ml-3">
                              <div className="text-sm font-semibold text-neutral-200">World Files</div>
                              <div className="text-xs text-neutral-400">Includes Overworld, Nether, and End dimensions.</div>
                           </div>
                        </label>

                        <label className="flex items-start gap-3 p-3 bg-[#202020] hover:bg-[#252525] rounded-lg border border-[#333] cursor-pointer transition select-none">
                           <input
                              type="checkbox"
                              checked={exportConfigs}
                              disabled={isExporting}
                              onChange={(e) => setExportConfigs(e.target.checked)}
                              className="mt-1 accent-sky-500 rounded border-neutral-600 focus:ring-sky-500"
                           />
                           <div className="ml-3">
                              <div className="text-sm font-semibold text-neutral-200">Configurations & Settings</div>
                              <div className="text-xs text-neutral-400">Includes server.properties, compose files, and mod configs.</div>
                           </div>
                        </label>

                        <label className="flex items-start gap-3 p-3 bg-[#202020] hover:bg-[#252525] rounded-lg border border-[#333] cursor-pointer transition select-none">
                           <input
                              type="checkbox"
                              checked={exportMods}
                              disabled={isExporting}
                              onChange={(e) => setExportMods(e.target.checked)}
                              className="mt-1 accent-sky-500 rounded border-neutral-600 focus:ring-sky-500"
                           />
                           <div className="ml-3">
                              <div className="text-sm font-semibold text-neutral-200">Mods</div>
                              <div className="text-xs text-neutral-400">Includes Fabric/Forge jar files from the mods folder.</div>
                           </div>
                        </label>

                        <label className="flex items-start gap-3 p-3 bg-[#202020] hover:bg-[#252525] rounded-lg border border-[#333] cursor-pointer transition select-none">
                           <input
                              type="checkbox"
                              checked={exportPlugins}
                              disabled={isExporting}
                              onChange={(e) => setExportPlugins(e.target.checked)}
                              className="mt-1 accent-sky-500 rounded border-neutral-600 focus:ring-sky-500"
                           />
                           <div className="ml-3">
                              <div className="text-sm font-semibold text-neutral-200">Plugins</div>
                              <div className="text-xs text-neutral-400">Includes Spigot/Paper server plugins.</div>
                           </div>
                        </label>

                        <label className="flex items-start gap-3 p-3 bg-[#202020] hover:bg-[#252525] rounded-lg border border-[#333] cursor-pointer transition select-none">
                           <input
                              type="checkbox"
                              checked={exportLogs}
                              disabled={isExporting}
                              onChange={(e) => setExportLogs(e.target.checked)}
                              className="mt-1 accent-sky-500 rounded border-neutral-600 focus:ring-sky-500"
                           />
                           <div className="ml-3">
                              <div className="text-sm font-semibold text-neutral-200">Server Logs</div>
                              <div className="text-xs text-neutral-400">Includes historical console logs (can be very large).</div>
                           </div>
                        </label>
                     </div>
                     {isExporting && (
                        <p role="status" className="text-xs text-neutral-400">
                           Preparing the export. A large world can take several minutes. The download starts when it's ready.
                        </p>
                     )}
                  </div>
                  <div className="px-6 py-4 bg-[#242424] border-t border-[#323232] flex justify-end gap-3">
                     <button
                        onClick={closeExport}
                        className="px-4 py-2 text-[10px] font-bold text-neutral-400 hover:text-white transition-colors uppercase tracking-widest"
                     >
                        Cancel
                     </button>
                     <button
                        onClick={handleExportSubmit}
                        disabled={isExporting}
                        className="px-6 py-2 bg-sky-500 hover:bg-sky-600 text-white disabled:opacity-60 disabled:cursor-wait font-bold rounded text-[10px] transition-all shadow-lg shadow-sky-500/15 uppercase tracking-widest flex items-center gap-2"
                     >
                        {isExporting ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <Share className="w-3.5 h-3.5" />} {isExporting ? "Preparing…" : "Export"}
                     </button>
                  </div>
               </div>
            </div>
         )}
         <input
            type="file"
            ref={iconInputRef}
            className="hidden"
            accept="image/png,image/jpeg,image/webp,image/gif,image/bmp,image/x-icon"
            onChange={handleIconUpload}
         />
         <input
            type="file"
            ref={newIconInputRef}
            className="hidden"
            accept="image/png,image/jpeg,image/webp,image/gif,image/bmp,image/x-icon"
            onChange={(e) => {
               if (e.target.files?.[0]) setNewIconFile(e.target.files[0]);
               e.target.value = "";
            }}
         />

         {/* System Update Progress Overlay Modal */}
         {updateProgressState && (
            <div className="fixed inset-0 z-[100] flex items-center justify-center bg-black/85 animate-in fade-in duration-200 select-none p-4">
               <div className="bg-[#1E1E1E] border border-[#383838] rounded-2xl p-8 max-w-lg w-full shadow-2xl space-y-6 text-center animate-in zoom-in-95 duration-200">
                  {/* Status Icon */}
                  <div className="flex justify-center">
                     {updateProgressState.stage === "success" ? (
                        <div className="w-16 h-16 rounded-full bg-emerald-500/20 border-2 border-emerald-500/40 flex items-center justify-center text-emerald-400 shadow-[0_0_25px_rgba(16,185,129,0.25)] animate-in zoom-in duration-300">
                           <Check className="w-8 h-8" />
                        </div>
                     ) : updateProgressState.stage === "error" ? (
                        <div className="w-16 h-16 rounded-full bg-amber-500/20 border-2 border-amber-500/40 flex items-center justify-center text-amber-400 shadow-[0_0_25px_rgba(245,158,11,0.25)]">
                           <AlertCircle className="w-8 h-8" />
                        </div>
                     ) : (
                        <div className="w-16 h-16 rounded-full bg-[#3E8ED0]/20 border-2 border-[#3E8ED0]/40 flex items-center justify-center text-[#3E8ED0] shadow-[0_0_25px_rgba(62,142,208,0.25)]">
                           <RefreshCw className="w-8 h-8 animate-spin" />
                        </div>
                     )}
                  </div>

                  {/* Title and Message */}
                  <div className="space-y-2">
                     <h3 className="text-xl font-bold text-white tracking-tight">
                        {updateProgressState.stage === "success"
                           ? "Update Completed!"
                           : updateProgressState.stage === "error"
                           ? "Update Notice"
                           : "Updating Isopod..."}
                     </h3>
                     <p className="text-xs text-neutral-300 leading-relaxed font-medium">
                        {updateProgressState.message}
                     </p>
                  </div>

                  {/* Animated Progress Bar */}
                  <div className="space-y-2 pt-2">
                     <div className="w-full h-3.5 bg-[#141414] border border-[#333] rounded-full overflow-hidden p-0.5 relative shadow-inner">
                        <div
                           className={`h-full rounded-full transition-all duration-500 ease-out ${
                              updateProgressState.stage === "success"
                                 ? "bg-emerald-500 shadow-[0_0_15px_rgba(16,185,129,0.5)]"
                                 : updateProgressState.stage === "error"
                                 ? "bg-amber-500 shadow-[0_0_15px_rgba(245,158,11,0.5)]"
                                 : "bg-gradient-to-r from-[#3E8ED0] to-emerald-400 shadow-[0_0_15px_rgba(62,142,208,0.5)]"
                           }`}
                           style={{ width: `${Math.max(5, Math.min(100, updateProgressState.progress))}%` }}
                        />
                     </div>
                     <div className="flex justify-between items-center text-[10px] text-neutral-400 px-1 font-mono">
                        <span className="capitalize text-neutral-400">
                           {updateProgressState.stage === "initiating" && "Step 1 of 3: Requesting update..."}
                           {updateProgressState.stage === "rebuilding" && "Step 2 of 3: Rebuilding container..."}
                           {updateProgressState.stage === "waiting_reconnect" && "Step 3 of 3: Restarting services..."}
                           {updateProgressState.stage === "success" && "Finalizing: Ready"}
                           {updateProgressState.stage === "error" && "Notice"}
                        </span>
                        <span className="font-bold text-neutral-200">
                           {Math.round(updateProgressState.progress)}%
                        </span>
                     </div>
                  </div>

                  {/* Error Details & Recovery Actions */}
                  {updateProgressState.stage === "error" && (
                     <div className="space-y-4 animate-in fade-in duration-200">
                        {updateProgressState.errorDetails && (
                           <div className="bg-[#161616] border border-[#333] p-3 rounded-lg text-left text-[11px] text-neutral-400 font-mono leading-relaxed max-h-28 overflow-auto scrollbar-custom">
                              {updateProgressState.errorDetails}
                           </div>
                        )}
                        <div className="flex justify-center gap-3 pt-2">
                           <button
                              onClick={() => setUpdateProgressState(null)}
                              className="px-4 py-2 bg-[#2D2D2D] hover:bg-[#383838] text-neutral-300 rounded-lg text-xs font-semibold transition"
                           >
                              Dismiss
                           </button>
                           <button
                              onClick={() => window.location.reload()}
                              className="px-5 py-2 bg-[#3E8ED0] hover:bg-[#347ab5] text-white rounded-lg text-xs font-bold transition shadow-lg shadow-[#3E8ED0]/20 flex items-center gap-2"
                           >
                              <RefreshCw className="w-3.5 h-3.5" /> Reload Page
                           </button>
                        </div>
                     </div>
                  )}

                  {/* Safety note */}
                  {updateProgressState.stage !== "error" && (
                     <p className="text-[10px] text-neutral-400 pt-2 border-t border-[#2A2A2A]">
                        Please keep this browser window open while Isopod updates. All server instances and data remain safe.
                     </p>
                  )}
               </div>
            </div>
         )}

         {/* Post-Update Success Toast */}
         {updateSuccessToast && (
            <div className="fixed bottom-6 right-6 z-[90] bg-emerald-950/95 border border-emerald-500/40 text-emerald-100 px-4 py-3 rounded-xl shadow-2xl flex items-center gap-3 animate-in slide-in-from-bottom-5 fade-in duration-300">
               <div className="w-7 h-7 rounded-full bg-emerald-500/20 border border-emerald-500/40 flex items-center justify-center text-emerald-400 shrink-0">
                  <Check className="w-4 h-4" />
               </div>
               <div className="flex flex-col pr-2">
                  <span className="text-xs font-bold text-white">System Updated</span>
                  <span className="text-[11px] text-emerald-300/80">{updateSuccessToast}</span>
               </div>
               <button
                  onClick={() => setUpdateSuccessToast(null)}
                  className="p-1 hover:bg-emerald-800/40 rounded text-emerald-400/60 hover:text-white transition"
               >
                  <X className="w-4 h-4" />
               </button>
            </div>
         )}

         {tours.offer && !tours.active && (
            <TourOfferCard offer={tours.offer} onStart={tours.acceptOffer} onDismiss={tours.dismissOffer} />
         )}
         {tours.active && (
            <SpotlightTour
               key={tours.active.id}
               tour={tours.active}
               context={{ serverCount: instances.length }}
               actions={tourActions}
               onFinish={tours.finish}
            />
         )}
      </div>

   );
}
