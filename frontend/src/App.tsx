import React, { useEffect, useLayoutEffect, useState, useRef, useMemo } from "react";
import { createPortal } from "react-dom";
import { AlertTriangle, Folder, Play, Square, Settings, Plus, RefreshCw, Layers, Gamepad2, AlertCircle, Edit, Trash2, Database, Cpu, Box, Terminal, X, Search, Check, CheckSquare, ExternalLink, Save, ChevronRight, FileText, ArrowLeft, Monitor, Shield, Sun, Moon, Languages, Users, Pencil, Tag, Copy, List, Share, HelpCircle, Info, Globe, Image, ArrowDown, RotateCcw, Skull, Download, Upload, FolderPlus, FilePlus, Scissors, Clipboard, Archive, Cat, History, Flame, Loader, Package, MoreVertical, Activity, Power, NotebookPen, Sprout, CalendarClock, BellRing, KeyRound, CircleUser } from "lucide-react";
import { FileEditor } from "./components/FileEditor";
import { ServerPropertiesForm, ServerPropertyErrorSummary } from "./components/ServerPropertiesForm";
import { serverPropertyErrors, useServerPropertyFields, type ServerPropertyField } from "./lib/serverProperties";
import { HelpButton } from "./components/HelpButton";
import { BatchBar, BatchMenu, type BatchAction } from "./components/BatchActions";
import { ServerGroup } from "./components/ServerGroup";
import { ServerTile } from "./components/ServerTile";
import { DialogPanel } from "./components/DialogPanel";
import { Menu } from "./components/Menu";
import { Switch } from "./components/Switch";
import { Choices } from "./components/Choices";
import { choice } from "./lib/choices";
import { escapeTaken, isOnTop } from "./lib/layers";
import { useMedia } from "./lib/media";
import { CoveringLayer } from "./components/CoveringLayer";
import { ServerAddresses } from "./components/ServerAddresses";
import { lanAddressFrom, type ServerAddressInfo } from "./lib/addresses";
import { remember, remembered } from "./lib/storage";
import { rememberTheme, savedTheme, setTheme } from "./lib/theme";
import { hasOwnVersion, isTechnicPack, serverTypeName } from "./lib/serverTypes";
import { hybridOf } from "./lib/hybrids";
import { HybridListSwitch, HybridNote, HybridPlugins, type HybridList } from "./components/Hybrids";
import type { AlertKind, DialogButtons, ShowAlert, ShowConfirm, ShowPrompt, ShowToast } from "./lib/dialogs";
import { Toast, useToast } from "./components/Toast";
import { SpotlightTour, TourOfferCard } from "./components/SpotlightTour";
import { useTours } from "./components/useTours";
import { WELCOME_TOUR, type TourActions } from "./lib/tours";
import { AccountSettings } from "./components/AuthGate";
import { LanguageSettings } from "./components/LanguageSettings";
import { UsersPanel } from "./components/UsersPanel";
import { modTextFor, type ModText } from "./lib/modText";
import { recheckAccess, useAuth, type Permission } from "./lib/auth";
import { CurseForgeSettings } from "./components/CurseForgeSettings";
import { DeleteServerDialog } from "./components/DeleteServerDialog";
import { DeletedServers } from "./components/DeletedServers";
import { DiagnosticsPanel } from "./components/DiagnosticsPanel";
import { isCurseForgeKeyError } from "./lib/curseforge";
import { SchedulesPanel } from "./components/SchedulesPanel";
import { DiscordSettings } from "./components/DiscordSettings";
import { movedPorts } from "./lib/ports";
import { HostnameSettings, ServerHostnameField } from "./components/HostnameSettings";
import { BackupFailedBadge, BackupsPanel, type BackupFailure } from "./components/BackupsPanel";
import { ConsoleLogo, IsopodLogo } from "./components/IsopodLogo";
import { BedrockAddonsPanel } from "./components/BedrockAddons";
import { CrashBadge, CrashReportPanel } from "./components/CrashReport";
import { NotesPanel } from "./components/NotesPanel";
import { WorldsPanel } from "./components/WorldsPanel";
import { moveNotes, notesOf, unsavedNotes } from "./lib/notes";
import { ModUpdatesDialog } from "./components/ModUpdatesDialog";
import { updateKey, useModUpdates, withModUpdates, type UpdateJob } from "./components/useModUpdates";
import { ModpackPanel, ModpackUpdateBadge, type ModpackUpdate, type ModpackUpdateResult } from "./components/ModpackPanel";
import { ServerProgressBar } from "./components/ServerProgressBar";
import JavaOptions from "./components/JavaOptions";
import { IconCropper } from "./components/IconCropper";
import { loadPicture, needsNoCrop } from "./lib/iconCrop";
import { hasHexColours, newServerMotd } from "./lib/motd";
import { InstalledPackSource, ServerPackNotice } from "./components/ServerPack";
import { useServerPack } from "./components/useServerPack";
import MemoryPicker, { asAdvice, isValidMemory, type MemoryAdvice } from "./components/MemoryPicker";
import { resourcePackEnv } from "./lib/resourcePackEnv";
import { runForEach, summarize, useServerSelection, type BatchResult } from "./lib/serverSelection";
import { useCollapsedGroups } from "./lib/collapsedGroups";
import { copyFailed, copyText } from "./lib/clipboard";
import { fromBackend, midSentence } from "./lib/backendTexts";
import { ApiTokens } from "./components/ApiTokens";
import { crashLabel, crashSummary, showsCrash, type CrashInfo } from "./lib/crash";
import { ResourceTotals, InstanceDisk, InstanceResources, type DiskSpace, type ResourceUsage } from "./components/ResourceUsage";
import { BannedBadge, BannedPlayers, OnlineBadge, OnlinePlayers, PlayerCount, PlayerRowActions, type PlayerList } from "./components/OnlinePlayers";
import { useBans } from "./components/usePlayerActions";
import { BedrockVersionOptions, CrossplayCard } from "./components/Bedrock";
import { PumpkinNote, PumpkinVersionOptions } from "./components/Pumpkin";
import { isPumpkinType, PUMPKIN_HIDDEN_TABS } from "./lib/pumpkin";
import { BEDROCK_GAMEMODES, BEDROCK_LEVEL_TYPES, BEDROCK_NO_BAN_NOTE, BEDROCK_OPS_NOTE, BEDROCK_SERVER_NOTE, BEDROCK_TEXTUREPACK_REQUIRED_ENV, CROSSPLAY_ENV, isBedrockType, supportsCrossplay } from "./lib/bedrock";
import { lookupMessage, lookupPlayer, type LookupProblem, type Player } from "./lib/playerLookup";
import { formatBytes, formatDuration, lastRan, playerAvatarUrl, showFallbackAvatar } from "./lib/utils";
import { openModHomepage, resolveModHomepageUrl } from "./lib/modHomepage";
import { appendConsole, commandsReadyIn, isScrolledToBottom } from "./lib/console";
import { decimal, locale, msg, type Msg, rich, t, tn, useLanguage } from "./lib/i18n";

// Console view shows these editor tabs on the main page; the rest stay in the Edit window (#210)
function VersionsError({ message, retry }: { message: string; retry: () => void }) {
   return (
      <div className="h-full flex flex-col items-center justify-center gap-3 p-6 text-center text-sm text-muted" role="alert">
         <p>{message}</p>
         <button type="button" onClick={retry} className="px-3 py-1.5 rounded bg-control hover:bg-hover-strong text-body text-xs font-bold">{t("Try again")}</button>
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

// The same as Tailwind's max-md
// The same as the phone: variant in index.css
const PHONE = "(width < 48rem), (height < 30rem)";

const EMBEDDED_TABS = ["logs", "mods", "files", "properties", "backups"];
// What the editor's tabs need (#64). Those that aren't here need "configure".
const TAB_PERMISSIONS: Record<string, Permission[]> = {
   logs: ["console"], users: ["console"], files: ["files"], backups: ["backups"], schedules: ["control", "console"],
};
// The one that opens instead of one the user can't use. Each permission but "control" opens one of these.
const FIRST_TABS = ["logs", "properties", "files", "backups"];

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
   // The loader of a Modrinth modpack
   modpack_loader?: string | null;
   port?: number;
   // Port (TCP and UDP) Bedrock players join on; set for Bedrock servers and Java servers with cross-play
   bedrock_port?: number | null;
   // Null if they couldn't be looked up, left out until they are
   bedrock_address?: string | null;
   public_ip?: string | null;
   // What Java players can enter instead, with the port only if it isn't the standard one
   hostname?: string;
   // When it last ran, null if never
   last_online?: number | null;
   // How long it has been running (null if it isn't) and in all, and the most players seen at once
   uptime?: { session_seconds: number | null; total_seconds: number; peak_players: number };
   containers: { state?: string }[];
   startup_status?: string;
   startup_percent?: number;
   // Snapshot taken before the last update, offered for rollback until the server starts fine
   pending_snapshot?: PendingSnapshot | null;
   crash?: CrashInfo | null;
   // Mods were changed since it started, so it runs without those changes
   mods_changed?: boolean;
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
   MOHIST: "MOHIST_BUILD",
   YOUER: "MOHIST_BUILD",
};

// Server types that run plugins (in plugins/) instead of mods
const PLUGIN_SERVER_TYPES = ["PAPER", "PURPUR", "SPIGOT", "FOLIA"];

// Edit window tabs that only apply to Java servers. Bedrock servers show the "mods" tab as Add-ons,
// and their "resource-pack" tab installs .mcpack files instead of bundling Modrinth packs.
const BEDROCK_HIDDEN_TABS = ["loader"];
// Matches DEFAULT_TIMEOUT_SECONDS in backend/autopause.py
const AUTO_PAUSE_DEFAULT_MINUTES = 10;

const VERSION_TYPES: Record<string, Msg> = { release: msg("Release"), snapshot: msg("Snapshot"), old_beta: msg("Beta"), old_alpha: msg("Alpha") };
const versionType = (type: string) => VERSION_TYPES[type] ? t(VERSION_TYPES[type]) : type;
const FOLIA_WARNING = msg("Folia runs each region of the world on its own thread and is meant for large servers on machines with many CPU cores. Most Paper plugins don't work on it: only install plugins marked as Folia-compatible. All Folia builds are experimental.");

/** missing: Spigot doesn't have this Minecraft version. */
function SpigotNote({ version, missing }: { version: string; missing: boolean }) {
   return (
      <>
         <p>{t("Spigot can't be downloaded, so the server builds it at its first start and after each version change. That takes a few minutes, longer on a slow computer, and about 3 GB of free memory. Paper runs the same plugins, is faster, and starts right away.")}</p>
         {missing && <p className="text-warn font-medium">{version === "latest" ? t("Isopod can't build Spigot for the newest Minecraft version yet. Pick another version. Those from 1.17 to 1.19.4 and snapshots don't work.")
            : t("Isopod can't build Spigot for Minecraft {version}. Pick another version. Those from 1.17 to 1.19.4 and snapshots don't work.", { version })}</p>}
      </>
   );
}

// The fields of a mod search result that adding a mod uses
interface ModSearchHit {
   id: string;
   name?: string;
   icon_url?: string | null;
   summary?: string | null;
   url?: string | null;
   // False for CurseForge mods whose author only allows downloads through the CurseForge app
   downloadable?: boolean;
}

type ModProvider = "modrinth" | "curseforge";
type PackProvider = ModProvider | "technic";
const PACK_PROVIDERS: Record<PackProvider, string> = { modrinth: "Modrinth", curseforge: "CurseForge", technic: "Technic" };
const isPackProvider = (tab: string): tab is PackProvider => tab in PACK_PROVIDERS;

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
const failedDownloads = (sync: { failed?: string[]; reasons?: Record<string, string> }, modText: ModText) => sync.failed?.length
   ? [t("Couldn't download:"), ...sync.failed.map(name => `${name}: ${sync.reasons?.[name] || t("no reason given")}`),
      modText("The server tries to download missing mods that are enabled itself when it starts.")].join("\n")
   : "";
const NOTHING_CHECKED = { compatible: [], incompatible: [], unchecked: [] };

function PortRangeWarning({ port, bedrock }: { port: number, bedrock: boolean }) {
   const first = bedrock ? 19132 : 25565;
   const last = first + 20;
   if (!port || (port >= first && port <= last)) return null;
   return <p role="status" className="text-xs text-warn mt-1">
      {t("Port {port} is outside {first}–{last}, the {kind} range published by the standard Docker-in-Docker install. Host Docker can publish this port directly.", { port, first, last, kind: bedrock ? "Bedrock" : "TCP" })}
   </p>;
}

/** What's kept for a server. Its ID can be "constructor", which every object already has. */
const own = <T,>(kept: Record<string, T>, id: string): T | undefined => Object.hasOwn(kept, id) ? kept[id] : undefined;

export default function App() {
   const { username, isAdmin, can } = useAuth();
   useLanguage();
   const tabOpen = (id: string | null | undefined, tab: string) =>
      !(id && PUMPKIN_HIDDEN_TABS.includes(tab) && isPumpkinType(own(statuses, id)?.type)) && can(id, ...(TAB_PERMISSIONS[tab] ?? ["configure"]));
   const firstTab = (id: string | null | undefined) => FIRST_TABS.find(tab => tabOpen(id, tab));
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
   const collapsedGroups = useCollapsedGroups();
   const picked = useServerSelection(groups.filter(g => !collapsedGroups.isCollapsed(g))
      .flatMap(g => instances.filter(i => (i.group || "No group") === g).map(i => i.id)));
   const [batchMenu, setBatchMenu] = useState<{ x: number; y: number } | null>(null);
   const [batchBusy, setBatchBusy] = useState<string | null>(null);
   const dashboardRef = useRef<HTMLElement>(null);
   const keepPicked = picked.keepOnly;
   useEffect(() => keepPicked(instances.map(i => i.id)), [instances, keepPicked]);
   // For a batch: the last servers in it can have changed by the time it's their turn
   const latest = useRef({ instances, statuses });
   latest.current = { instances, statuses };
   // A server that was just selected shouldn't be in a collapsed group. A new one isn't in the list yet then.
   const [serverToReveal, setServerToReveal] = useState<string | null>(null);
   const expandGroup = collapsedGroups.expand;
   useEffect(() => {
      const server = instances.find(inst => inst.id === serverToReveal);
      if (!server) return;
      expandGroup(server.group || "No group");
      setServerToReveal(null);
   }, [serverToReveal, instances, expandGroup]);
   const [simplifiedConsole, setSimplifiedConsole] = useState(true);
   const [catMode, setCatMode] = useState(false);
   const [pendingIconId, setPendingIconId] = useState<string | null>(null);
   const [iconToCrop, setIconToCrop] = useState<{ picture: HTMLImageElement; onDone: (file: File | null) => void } | null>(null);
   // The latest picture chosen per server (or "new"), so that one that took long to read doesn't replace it
   const iconChoices = useRef<Record<string, number>>({});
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
      // A blob: address has none of these. The check shows CodeQL that this can't be read as HTML.
      setNewIconPreview(/["&<>]/.test(url) ? null : url);
      return () => URL.revokeObjectURL(url);
   }, [newIconFile]);


   // Selected Instance for the right sidebar
   const [selectedId, setSelectedId] = useState<string | null>(null);

   // Context Menu state
   const [contextMenu, setContextMenu] = useState<{ x: number; y: number; instanceId: string } | null>(null);

   // Dialog state
   const { toast, showToast, closeToast } = useToast();
   const [dialog, setDialog] = useState<DialogButtons & {
      title: string;
      message: string;
      type: "alert" | "confirm" | "prompt" | "select";
      options?: string[];
      defaultValue?: string;
      kind?: AlertKind;
      onResult: (result: any) => void;
   } | null>(null);

   const showAlert: ShowAlert = (message, title = t("Alert"), kind = "error") => {
      return new Promise<void>((resolve) => {
         setDialog({ title, message, type: "alert", kind, onResult: () => { setDialog(null); setTimeout(resolve, 50); } });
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

   const showConfirm: ShowConfirm = (message, title = t("Confirm"), buttons = {}) => {
      return new Promise<boolean>((resolve) => {
         setDialog({ title, message, type: "confirm", ...buttons, onResult: (res) => { setDialog(null); setTimeout(() => resolve(!!res), 50); } });
      });
   };

   const showPrompt: ShowPrompt = (message, defaultValue = "", title = t("Prompt"), buttons = {}) => {
      return new Promise<string | null>((resolve) => {
         setDialog({ title, message, type: "prompt", defaultValue, ...buttons, onResult: (res) => { setDialog(null); setTimeout(() => resolve(res), 50); } });
      });
   };

   const showSelect = (message: string, options: string[], title = t("Select Option"), defaultValue = "") => {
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
   const [isVerbose, setIsVerbose] = useState(false);

   // Modal states
   const [isAddModalOpen, setIsAddModalOpen] = useState(false);
   // A picture chosen in the New Instance modal doesn't arrive after it closed
   useEffect(() => () => { if (isAddModalOpen) iconChoices.current.new = (iconChoices.current.new || 0) + 1; }, [isAddModalOpen]);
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
   const [addTab, setAddTab] = useState<"custom" | "import" | PackProvider | "world">("custom");
   // The tab whose modpacks are listed, or null on the others
   const packTab = isPackProvider(addTab) ? addTab : null;
   const [selectedAddVersion, setSelectedAddVersion] = useState("latest");
   const [selectedAddLoader, setSelectedAddLoader] = useState("VANILLA");
   const [searchModpacks, setSearchModpacks] = useState("");
   const [onlyServerSideModpacks, setOnlyServerSideModpacks] = useState(true);
   const [modpackResults, setModpackResults] = useState<any[]>([]);
   const [isModpackLoading, setIsModpackLoading] = useState(false);
   const [modpackSearchError, setModpackSearchError] = useState("");
   const [selectedModpack, setSelectedModpack] = useState<any>(null);
   const [modpackVersions, setModpackVersions] = useState<any[]>([]);
   const modpackVersionsRequest = useRef(0);
   const [selectedModpackVersion, setSelectedModpackVersion] = useState<string>("");
   const [modpackVersionsError, setModpackVersionsError] = useState("");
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
   const [isGlobalBrowser, setIsGlobalBrowser] = useState(false);
   const [chosenTab, setEditTab] = useState("logs");
   const editTab = isGlobalBrowser || !selectedId || tabOpen(selectedId, chosenTab) ? chosenTab : firstTab(selectedId) ?? "";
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
   // Settled once the last save of the settings is over. Until then the saved settings aren't known.
   const configSave = useRef<Promise<void>>(Promise.resolve());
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
   const [modUpdatesOpen, setModUpdatesOpen] = useState(false);
   const [hybridList, setHybridList] = useState<HybridList>("mods");
   const [installedModsMeta, setInstalledModsMeta] = useState<any[]>([]);
   // Modrinth's project IDs -> the shorter names withKnownIds put in the settings instead
   const shortNames = useRef<Record<string, string>>({});
   const latestModsMetaRef = useRef(0);
   const [modMetaCache, setModMetaCache] = useState<Record<string, { name?: string; icon_url?: string }>>({});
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
   const [viewingFile, setViewingFile] = useState<{ name: string, instanceId: string | null, path: string, content: string, original: string, saving: boolean } | null>(null);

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
   const tours = useTours(!loading && isAdmin);
   const [settingsTab, setSettingsTab] = useState("general");
   const [globalSettings, setGlobalSettings] = useState({
      theme: savedTheme(),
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
      lanAddress: '',
      layout: 'instance' as 'instance' | 'console'
   });
   const [originalGlobalSettings, setOriginalGlobalSettings] = useState("");
   const closedWhileSaving = useRef(false);
   const [isSavingGlobal, setIsSavingGlobal] = useState(false);
   const [seenPlayers, setSeenPlayers] = useState<{ name: string, uuid: string }[]>([]);
   const [newWhitelistUser, setNewWhitelistUser] = useState("");
   const [whitelistProblem, setWhitelistProblem] = useState<LookupProblem>("");
   const hasPendingWhitelistUser = Boolean(newWhitelistUser.trim() && !globalSettings.defaultWhitelistUsers.includes(newWhitelistUser.trim()));
   // What's saved, not what's being typed in Settings
   const [savedLanAddress, setSavedLanAddress] = useState("");
   // Nothing can have changed until the saved settings are here
   const globalSettingsDirty = originalGlobalSettings !== "" && JSON.stringify(globalSettings) !== originalGlobalSettings || hasPendingWhitelistUser;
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
      const handleClick = () => { setContextMenu(null); setBatchMenu(null); };
      window.addEventListener('click', handleClick);
      return () => window.removeEventListener('click', handleClick);
   }, []);

   // What the user may do with all of the picked servers
   const batchActions: BatchAction[] = [
      ...(picked.ids.every(id => can(id, "control")) ? ["start", "stop", "restart"] as const : []),
      ...(isAdmin ? ["move", "delete"] as const : []),
   ];
   const canPick = instances.length > 1 && instances.some(inst => can(inst.id, "control"));
   const hasMenu = (id: string) => can(id, "control") || !!firstTab(id);
   const openServerMenu = async (id: string, x: number, y: number) => {
      if (!hasMenu(id)) return;
      if (picked.ids.length > 1 && picked.ids.includes(id)) {
         setContextMenu(null);
         if (!batchBusy) setBatchMenu({ x, y });
         return;
      }
      setBatchMenu(null);
      // Selecting it on a phone would open the panel, over the servers
      if (window.matchMedia(PHONE).matches || await selectServerRef.current(id)) setContextMenu({ x, y, instanceId: id });
   };

   const handleContextMenu = (e: React.MouseEvent, id: string) => {
      e.preventDefault();
      openServerMenu(id, e.clientX, e.clientY);
   };

   // For the visible menu buttons, so nobody needs a right click
   const openServerMenuBelow = (e: React.MouseEvent, id: string) => {
      e.stopPropagation(); // A click anywhere else closes the menu
      const { left, bottom } = e.currentTarget.getBoundingClientRect();
      openServerMenu(id, left, bottom);
   };

   const handleRename = async (id: string) => {
      const inst = instances.find(i => i.id === id);
      if (statuses[id]?.is_running) {
         await showAlert(t("Stop the server before renaming it."), t("Rename Instance"), "info");
         return;
      }
      const newName = await showPrompt(t("Enter new name for instance:"), inst?.name, t("Rename Instance"));
      if (newName && newName !== inst?.name) {
         try {
            const res = await fetch(`/api/instances/${id}/rename`, {
               method: "POST",
               headers: { "Content-Type": "application/json" },
               body: JSON.stringify({ name: newName })
            });
            if (res.ok) {
               const data = await res.json();
               moveNotes(id, data.id);
               await fetchInstances();
               fetchGroups();
               // Not if another server was selected in the meantime
               if (selectedIdRef.current === id) {
                  reloadAfterRename(id, data.id);
                  setSelectedId(data.id);
               }
            } else {
               throw await responseError(res, t("Failed to rename instance"));
            }
         } catch (e) {
            await showAlert(errorMessage(e), t("Rename Failed"));
         }
      }
   };

   const fetchInstances = async () => {
      let shown: string[] | null = null;
      try {
         const res = await fetch("/api/instances");
         if (!res.ok) throw new Error(t("Backend error"));
         const data = await res.json();
         setInstances(data as Instance[]);
         shown = data.map((inst: Instance) => inst.id);

         // Auto select the first instance if none is selected
         // On a phone the panel covers the list, so that waits for a tap
         if (data.length > 0 && !selectedId && !window.matchMedia(PHONE).matches) setSelectedId(prev => prev ?? data[0].id);

         for (const inst of data) {
            if (inst.has_compose) {
               fetchStatus(inst.id);
            }
         }
         fetchResourceUsage();
         if (isAdmin) void fetchDiskSpace();
         setConnectionLost(false);
      } catch (e) {
         console.error(e);
         markConnectionLost();
      } finally {
         setLoading(false);
      }
      return shown;
   };

   // Last known statuses can't be trusted while the backend is unreachable
   const markConnectionLost = () => {
      setConnectionLost(true);
      setStatuses(prev => Object.fromEntries(Object.entries(prev).map(([id, s]) => (
         [id, { ...s, is_running: false, is_ready: false, startup_status: "Unknown", startup_percent: 0, uptime: undefined }]
      ))));
   };

   const fetchStatus = async (id: string) => {
      const deleted = deletionsOf(id);
      try {
         const res = await fetch(`/api/instances/${id}/status`);
         // Keep the last known status when Docker is too busy to answer
         if (!res.ok) return;
         const data = await res.json();
         if (deletionsOf(id) !== deleted) return;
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
            throw new Error(data.detail || t("Failed to start container"));
         }
         setTimeout(() => fetchStatus(id), 2000);
         const { warning } = await res.json().catch(() => ({}));
         if (warning) await showAlert(warning, t("Started with a Warning"), "warning");
      } catch (e) {
         console.error(e);
         await showAlert(t("Start Error: {error}", { error: errorMessage(e) }), t("Start Failed"));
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
            throw new Error(data.detail || t("Failed to stop container"));
         }
         setTimeout(() => fetchStatus(id), 2000);
      } catch (e) {
         console.error(e);
         await showAlert(t("Stop Error: {error}", { error: errorMessage(e) }), t("Stop Failed"));
         fetchStatus(id);
      }
   };

   const handleKill = async (id: string, e: React.MouseEvent) => {
      e.stopPropagation();
      const confirmed = await showConfirm(t("Stopping the server is better, only use if it's hung. Are you sure you want to forcefully kill this server?"), t("Force Kill Server"), { confirmLabel: t("Force kill"), destructive: true });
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
            throw new Error(data.detail || t("Failed to kill container"));
         }
         setTimeout(() => fetchStatus(id), 1000);
      } catch (e) {
         console.error(e);
         await showAlert(t("Force Kill Error: {error}", { error: errorMessage(e) }), t("Force Kill Failed"));
         fetchStatus(id);
      }
   };

   // Counts the lookups, so a slow answer for another type or version isn't shown for this one
   const loaderLookup = useRef(0);
   const fetchLoaderVersions = async (loader: string, mcVersion: string) => {
      const lookup = ++loaderLookup.current;
      if (!loader || loader === "VANILLA" || isBedrockType(loader) || isPumpkinType(loader)) {
         setLoaderVersions([]);
         setIsLoaderLoading(false);
         return;
      }
      setIsLoaderLoading(true);
      console.log(`DEBUG: Fetching loader versions for ${loader} ${mcVersion}`);
      try {
         // Use a stable latest version if mcVersion is still "latest"
         const finalMcVersion = mcVersion === "latest" ? "" : mcVersion;
         const res = await fetch(`/api/meta/loaders/${loader}?mc_version=${finalMcVersion}`);
         if (!res.ok) throw new Error(t("Loader fetch failed"));
         const data = await res.json();
         if (lookup !== loaderLookup.current) return;
         console.log(`DEBUG: Loader versions data:`, data);
         setLoaderVersions(Array.isArray(data) ? data : []);
         setSelectedAddLoaderVersion("latest");
      } catch (e) {
         if (lookup !== loaderLookup.current) return;
         console.error("Failed to fetch loader versions", e);
         setLoaderVersions([]);
      } finally {
         if (lookup === loaderLookup.current) setIsLoaderLoading(false);
      }
   };

   // Console view (#210): the selected server's console and tabs sit on the main page. The
   // Edit window still opens over it with every tab; while it's open, it owns the editor.
   // Not for a server where the user has none of those tabs: the side panel shows all there is
   const consoleLayout = globalSettings.layout === "console" && (!selectedId || !!firstTab(selectedId));
   const embeddedEditor = consoleLayout && !isEditModalOpen && !!selectedId && instances.some(i => i.id === selectedId);
   const EditorFrame = embeddedEditor ? "div" as unknown as typeof DialogPanel : DialogPanel;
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
      const source = packTab;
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

   const isCurseForgePack = isAddModalOpen && addTab === "curseforge" && selectedModpack && !isModpackVersionsLoading;
   const serverPack = useServerPack(isCurseForgePack ? String(selectedModpack.id) : null, isCurseForgePack ? String(selectedModpackVersion || "") : null);

   // Technic packs are always installed from it
   const technicVersion = isAddModalOpen && addTab === "technic" && modpackVersions.find((v: any) => v.id === selectedModpackVersion);
   const shownServerPack = technicVersion ? { source: "server" as const, reason: null, size: technicVersion.size ?? null } : serverPack;

   const clearSelectedModpack = () => {
      modpackVersionsRequest.current++;
      setSelectedModpack(null);
      setModpackVersions([]);
      setSelectedModpackVersion("");
      setModpackVersionsError("");
      setIsModpackVersionsLoading(false);
   };

   const fetchModpackVersions = async (packId: string, provider: string) => {
      const request = ++modpackVersionsRequest.current;
      setIsModpackVersionsLoading(true);
      // Another pack's version must never go along with this one
      setModpackVersions([]);
      setSelectedModpackVersion("");
      setModpackVersionsError("");
      try {
         const res = await fetch(`/api/mods/${provider}/${packId}/versions`);
         if (!res.ok) throw await responseError(res, t("Failed to load this pack's versions"));
         const data = await res.json();
         if (request !== modpackVersionsRequest.current) return;
         setModpackVersions(data);
         if (data && data.length > 0) {
            const latestRelease = data.find((v: any) => v.version_type === "release") || data[0];
            setSelectedModpackVersion(latestRelease.id);
         } else {
            setSelectedModpackVersion("");
         }
      } catch (e) {
         console.error("Failed to fetch modpack versions", e);
         if (request !== modpackVersionsRequest.current) return;
         setModpackVersions([]);
         setSelectedModpackVersion("");
         setModpackVersionsError(errorMessage(e));
      } finally {
         if (request === modpackVersionsRequest.current) setIsModpackVersionsLoading(false);
      }
   };

   // An import has a name already: the one in the export, or the file's
   const nameOptional = addTab === "import";
   const nameMissing = !nameOptional && !newName.trim();
   const addingBedrock = addTab === "custom" && isBedrockType(selectedAddLoader);
   const addingPumpkin = addTab === "custom" && isPumpkinType(selectedAddLoader);
   const newPropertyFields = useServerPropertyFields(addingBedrock || addingPumpkin ? selectedAddLoader : "", isAdmin);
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
      setPortHint(t("Checking available ports…"));
      fetch(`/api/game-ports?bedrock_server=${addingBedrock}`)
         .then(async res => {
            if (!res.ok) throw await responseError(res, t("Could not check available ports"));
            const data = await res.json();
            if (!active) return;
            setPortBounds({ min: data.min, max: data.max });
            setNewPort(data.port?.toString() || "");
            setPortHint(data.port === null ? t("No free ports remain.") :
               data.max < 65535 ? t("The dashboard publishes ports {min}–{max}.", { min: data.min, max: data.max }) : "");
         })
         .catch(() => { if (active) setPortHint(t("Could not check available ports. Enter a port manually.")); });
      return () => { active = false; };
   }, [isAddModalOpen, addingBedrock]);

   // Bedrock uses its own versions, port, and world options, so switching to or from it resets them. Pumpkin has its own versions too.
   const selectAddLoader = (loader: string) => {
      if (isPumpkinType(loader) !== isPumpkinType(selectedAddLoader)) setSelectedAddVersion("latest");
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
               await showAlert(t("Please select a ZIP file first."), t("Error"));
               setIsCreating(false);
               return;
            }
            // Checked before the upload, which can take long. The unpacked size is checked after it.
            const space = await fetchDiskSpace();
            if (space && importFile.size > space.max_upload) {
               await showAlert(t("This file is {size}, and Isopod has room to import up to {max_upload}. Free up some disk space and try again.", { size: formatBytes(importFile.size), max_upload: formatBytes(space.max_upload) }), t("Not Enough Disk Space"));
               setIsCreating(false);
               return;
            }
            const formData = new FormData();
            formData.append("file", importFile);
            if (newName.trim()) formData.append("name", newName);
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
            setImportStatus(t("Uploading ZIP file..."));

            const xhr = new XMLHttpRequest();

            const promise = new Promise<any>((resolve, reject) => {
               xhr.upload.addEventListener("progress", (event) => {
                  if (event.lengthComputable) {
                     const percentage = Math.round((event.loaded / event.total) * 100);
                     setImportProgress(percentage);
                     if (percentage === 100) {
                        setImportStatus(t("Extracting ZIP on server..."));
                     }
                  }
               });

               xhr.addEventListener("load", () => {
                  if (xhr.status >= 200 && xhr.status < 300) {
                     try {
                        resolve(JSON.parse(xhr.responseText));
                     } catch (e) {
                        resolve({ message: t("Import completed") });
                     }
                  } else {
                     try {
                        const err = JSON.parse(xhr.responseText);
                        reject(new Error(err.detail || t("Failed to import instance")));
                     } catch (e) {
                        reject(new Error(t("Failed to import instance")));
                     }
                  }
               });

               xhr.addEventListener("error", () => {
                  reject(new Error(t("Network upload error")));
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
               const baseMsg = [t("Instance imported."), data?.note, data?.warning].filter(Boolean).join(" ");
               await showAlert(`${baseMsg} ${t("However, the custom icon was rejected: {error}", { error: iconError })}`, t("Icon Upload Failed"), "warning");
            } else if (data?.warning) {
               await showAlert(t("Instance imported. {warning}", { warning: data.warning }), t("Imported with changes"), "warning");
            } else if (data?.note) {
               await showAlert(data.note, t("Instance Imported"), "info");
            } else {
               showToast(t("Instance imported."));
            }
            setIsCreating(false);
            return;
         }

         const body: any = {
            name: newName,
            // Modpacks and imports always run on Java
            template: ((isBedrockType(selectedAddLoader) && !addingBedrock) || (isPumpkinType(selectedAddLoader) && !addingPumpkin) ? "VANILLA" : selectedAddLoader).toLowerCase(),
            port: Number(newPort),
            version: selectedAddVersion === 'latest' ? '' : selectedAddVersion,
            loader_version: selectedAddLoaderVersion,
            modrinth_id: addTab === 'modrinth' && selectedModpack ? selectedModpack.id : null,
            cf_id: addTab === 'curseforge' && selectedModpack ? selectedModpack.id : null,
            technic_id: addTab === 'technic' && selectedModpack ? selectedModpack.id : null,
            modpack_version: packTab && selectedModpack ? selectedModpackVersion : null,
            icon_url: packTab && selectedModpack ? selectedModpack.icon_url : null,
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
         if (!res.ok) throw await responseError(res, t("Failed to create instance"));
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
            await showAlert(t("Instance created, but its custom icon was rejected: {error}", { error: iconError }), t("Icon Upload Failed"), "warning");
         }
      } catch (e) {
         console.error(e);
         await showCurseForgeError(t("Failed to create instance: {error}", { error: errorMessage(e) }), t("Creation Failed"));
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

   const chooseGroup = async (question: string) => {
      const current = groups.filter(g => g !== "No group");
      const newGroupOption = t("+ New Group...");
      const sel = await showSelect(question, ["No group", ...current, newGroupOption], t("Change Group"));
      return sel === newGroupOption ? await showPrompt(t("Enter a name for the new group:"), "", t("New Group")) : sel;
   };

   const moveToGroup = async (id: string, group: string) => {
      const res = await fetch(`/api/instances/${id}/group`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ group }) });
      if (!res.ok) throw await responseError(res, t("Failed to move server"));
   };

   // Everything the picked servers can do together. One that fails doesn't keep the others from it.
   const runBatch = async (action: BatchAction) => {
      const servers = instances.filter(i => picked.ids.includes(i.id));
      const each = async (doing: (servers: number) => string, did: (servers: number) => string, act: (server: Instance) => Promise<string | void>, skip?: (server: Instance) => string | false | Promise<string | false>) => {
         let left = servers.length;
         const progress = () => setBatchBusy(`${doing(servers.length)}, ${t("{left} to go...", { left })}`);
         progress();
         const results = await runForEach(servers, async (server): Promise<BatchResult> => {
            try {
               const reason = !latest.current.instances.some(i => i.id === server.id) ? t("deleted meanwhile") : await skip?.(server);
               if (reason) return { name: server.name, outcome: "skipped", reason };
               // Something to know about, though it worked
               const note = await act(server);
               return { name: server.name, outcome: "done", reason: note || undefined };
            } catch (e) {
               console.error(`${action} failed for ${server.id}`, e);
               return { name: server.name, outcome: "failed", reason: errorMessage(e) };
            } finally {
               left--;
               progress();
            }
         });
         setBatchBusy(null);
         const { message, failed, notes } = summarize(did, results);
         if (failed) await showAlert(message, t("It Didn't Work for Every Server"));
         else if (notes) await showAlert(message, t("Done with a Warning"), "warning");
         else showToast(message);
      };
      const power = (step: "start" | "stop" | "restart", startup_status: string) => async ({ id }: Instance) => {
         setStatuses((prev: Record<string, InstanceStatus>) => ({
            ...prev,
            [id]: { ...prev[id], is_running: step !== "stop", is_ready: false, mods_changed: false, startup_status, startup_percent: 0 }
         }));
         try {
            const res = await fetch(`/api/instances/${id}/${step}`, { method: "POST" });
            if (wasInterrupted(res)) throw new Error(t("It was called off by a newer request."));
            if (!res.ok) throw await responseError(res, step === "start" ? t("Failed to start the server") : step === "stop" ? t("Failed to stop the server") : t("Failed to restart the server"));
            const { warning } = await res.json().catch(() => ({}));
            return warning as string | undefined;
         } finally {
            fetchStatus(id);
         }
      };
      // Asked right before its turn: someone else can have stopped or started it since this page last looked
      const isRunning = async ({ id }: Instance) => {
         const res = await fetch(`/api/instances/${id}/status`).catch(() => null);
         const status = res?.ok ? await res.json().catch(() => null) : null;
         return !!(status ?? latest.current.statuses[id])?.is_running;
      };
      if (action === "start") return each(n => tn(n, "Starting {n} server", "Starting {n} servers"), n => n ? tn(n, "Started {n} server.", "Started {n} servers.") : t("Started no servers."), power("start", "Starting..."), async s => await isRunning(s) && t("already running"));
      if (action === "stop") return each(n => tn(n, "Stopping {n} server", "Stopping {n} servers"), n => n ? tn(n, "Stopped {n} server.", "Stopped {n} servers.") : t("Stopped no servers."), power("stop", "Stopping..."), async s => !(await isRunning(s)) && t("not running"));
      if (action === "restart") return each(n => tn(n, "Restarting {n} server", "Restarting {n} servers"), n => n ? tn(n, "Restarted {n} server.", "Restarted {n} servers.") : t("Restarted no servers."), power("restart", "Restarting..."), async s => !(await isRunning(s)) && t("not running"));
      if (action === "move") {
         const group = await chooseGroup(t("Select a group for these {n} servers:", { n: servers.length }));
         if (!group) return;
         await each(n => tn(n, "Moving {n} server", "Moving {n} servers"), n => n ? tn(n, "Moved {n} server.", "Moved {n} servers.") : t("Moved no servers."), ({ id }) => moveToGroup(id, group), s => (s.group || "No group") === group && t("already there"));
         fetchInstances(); fetchGroups();
         return;
      }
      const names = servers.map(s => `• ${s.name.length > 60 ? `${s.name.slice(0, 60)}…` : s.name}`);
      const confirmed = await showConfirm(
         t("This stops these servers and removes their worlds, files and backups. You can restore them for 7 days under Settings > Deleted Servers.\n\n{names}", { names: names.join("\n") }),
         t("Delete {n} Servers?", { n: servers.length }), { confirmLabel: t("Delete {n} servers", { n: servers.length }), destructive: true });
      if (!confirmed) return;
      await each(n => tn(n, "Deleting {n} server", "Deleting {n} servers"), n => n ? tn(n, "Deleted {n} server.", "Deleted {n} servers.") : t("Deleted no servers."), async ({ id }) => {
         const res = await fetch(`/api/instances/${id}`, { method: "DELETE" });
         const error = res.ok ? null : await responseError(res, t("Failed to delete the server"));
         // It can be gone with something to say about it
         if (!error || error.message.startsWith("The server is deleted")) {
            forgetDeleted(id);
            setSelectedId(prev => prev === id ? null : prev);
         }
         if (error) throw error;
      });
      picked.clear();
      fetchInstances(); fetchGroups();
   };

   const handleChangeGroup = async (id: string) => {
      const finalGroup = await chooseGroup(t("Select a group for this server:"));
      if (finalGroup) {
         try {
            await moveToGroup(id, finalGroup);
            fetchInstances(); fetchGroups();
         } catch (e) {
            await showAlert(t("Could not move server to \"{group}\": {error}", { group: finalGroup, error: errorMessage(e) }), t("Move Failed"));
         }
      }
   };

   const handleDuplicate = async (id: string) => {
      const originalInstance = instances.find(i => i.id === id);
      const originalName = originalInstance ? originalInstance.name : id;
      const defaultName = t("Copy of {name}", { name: originalName });
      const name = await showPrompt(t("Name for duplicate:"), defaultName, t("Duplicate Server"));
      if (name) {
         try {
            const res = await fetch(`/api/instances/${id}/duplicate`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) });
            if (!res.ok) throw await responseError(res, t("Failed to duplicate server"));
            fetchInstances();
         } catch (e) {
            await showAlert(t("Could not duplicate \"{name}\": {error}", { name: originalName, error: errorMessage(e) }), t("Duplicate Failed"));
         }
      }
   };

   /** The picture as a square icon, after asking which part if it isn't square. null if that's called off,
       or if another one was chosen for the same server (or "new") meanwhile. */
   const squareIcon = async (file: File, choiceFor: string): Promise<File | null> => {
      const choice = iconChoices.current[choiceFor] = (iconChoices.current[choiceFor] || 0) + 1;
      const picture = await loadPicture(file);
      const isLatest = () => iconChoices.current[choiceFor] === choice;
      if (!isLatest()) return null;
      // The backend says what's wrong with a file that isn't a picture
      if (!picture || needsNoCrop(picture)) return file;
      return new Promise(resolve => setIconToCrop({ picture, onDone: (cropped) => { setIconToCrop(null); resolve(isLatest() ? cropped : null); } }));
   };

   const handleRemoveIcon = async (id: string) => {
      if (!await showConfirm(t("Remove this server's icon? It goes back to Minecraft's default."), t("Remove Icon"), { confirmLabel: t("Remove"), destructive: true })) return;
      try {
         const res = await fetch(`/api/instances/${id}/icon`, { method: "DELETE" });
         if (!res.ok) throw await responseError(res, t("Failed to remove the icon"));
         await fetchInstances();
      } catch (e) {
         await showAlert(errorMessage(e), t("Remove Icon Failed"));
      }
   };

   const handleIconUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
      const chosen = e.target.files?.[0];
      e.target.value = "";
      const id = pendingIconId;
      setPendingIconId(null);
      if (!id || !chosen) return;
      const file = await squareIcon(chosen, id);
      if (!file) return;
      const formData = new FormData();
      formData.append("file", file);
      try {
         const res = await fetch(`/api/instances/${id}/icon`, { method: "POST", body: formData });
         if (res.ok) {
            setIconCacheBuster(Date.now());
            await fetchInstances();
         } else {
            const data = await res.json().catch(() => null);
            await showAlert(data?.detail || t("Failed to upload icon. Ensure it is a valid PNG, JPEG, WebP, GIF, BMP, or ICO image."), t("Upload Error"));
         }
      } catch (err) {
         console.error(err);
         await showAlert(t("Error uploading icon to server."), t("Network Error"));
      }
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
         return data?.detail || t("Failed to upload icon. Ensure it is a valid PNG, JPEG, WebP, GIF, BMP, or ICO image.");
      } catch (err) {
         console.error("Failed to upload instance icon", err);
         return t("Error uploading icon to server.");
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
         if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : t("Couldn't export the server."));
         const link = document.createElement("a");
         link.href = data.download;
         link.download = `${instances.find(i => i.id === exportInstanceId)?.name || exportInstanceId}.zip`;
         document.body.appendChild(link);
         link.click();
         link.remove();
         setIsExportModalOpen(false);
      } catch (e) {
         if (!request.signal.aborted) await showAlert(errorMessage(e), t("Export Failed"));
      } finally {
         if (exportRequest.current === request) {
            exportRequest.current = null;
            setIsExporting(false);
         }
      }
   };

   const handleRenameGroup = async (groupName: string) => {
      if (groupName === "No group") return;
      const newName = await showPrompt(t("Enter new name for group \"{group}\":", { group: groupName }), groupName, t("Rename Group"));
      if (newName && newName !== groupName) {
         try {
            const res = await fetch(`/api/groups/${encodeURIComponent(groupName)}/rename`, {
               method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ new_name: newName })
            });
            if (!res.ok) throw await responseError(res, t("Failed to rename group"));
            collapsedGroups.rename(groupName, newName);
            await fetchInstances(); await fetchGroups();
         } catch (e) {
            await showAlert(t("Could not rename group \"{group}\": {error}", { group: groupName, error: errorMessage(e) }), t("Rename Failed"));
         }
      }
   };

   const handleDeleteGroup = async (groupName: string) => {
      if (groupName === "No group") return;
      const confirmed = await showConfirm(t("Ungroup the servers in \"{group}\"? The group goes away, and its servers stay.", { group: groupName }), t("Ungroup"), { confirmLabel: t("Ungroup") });
      if (!confirmed) return;
      try {
         const res = await fetch(`/api/groups/${encodeURIComponent(groupName)}`, { method: "DELETE" });
         if (!res.ok) throw await responseError(res, t("Failed to ungroup"));
         collapsedGroups.expand(groupName);
         await fetchInstances(); await fetchGroups();
      } catch (e) {
         await showAlert(t("Could not ungroup \"{group}\": {error}", { group: groupName, error: errorMessage(e) }), t("Ungroup Failed"));
      }
   };

   const handleDelete = async (id: string, permanent: boolean) => {
      deletingServer.current = true;
      try {
         const res = await fetch(`/api/instances/${id}${permanent ? "?permanent=true" : ""}`, { method: "DELETE" });
         if (!res.ok) throw await responseError(res, t("Failed to delete instance"));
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
         await showAlert(gone ? reason : t("The instance was not deleted: {reason}", { reason }), t("Delete Error"));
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
      // A new server can get the same ID
      moveNotes(id, null);
      setStatuses(({ [id]: _, ...others }) => others);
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
      if (!can(id, "configure")) return null;
      try {
         const res = await fetch(`/api/instances/${id}/config`);
         if (!res.ok) throw await responseError(res, t("Failed to load the server's settings"));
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
      if (!sync) return t("Saved");
      if (sync.status === "pending_retry") return t("Saved — Live Sync Failed");
      if (sync.status === "restart_required") return t("Saved — Restart Required");
      if (sync.status === "applied") return t("Saved and Applied Live");
      return t("Saved");
   };

   // For what can take a while: says which server it's about if another one is open by then
   const toastFor = (id: string | null): ShowToast => {
      const name = instances.find(i => i.id === id)?.name;
      return (message) => showToast(!name || selectedIdRef.current === id ? message : `${name}: ${message}`);
   };

   // Saved users may still have to reach the running server
   const showSyncResult = async (id: string, message: string, sync: UserPermissionSync | null) => {
      if (sync?.status === "pending_retry" || sync?.status === "restart_required") await showAlert(message, permissionSyncAlertTitle(sync), "warning");
      else toastFor(id)(message);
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
            const message = fromBackend(sync?.summary || data.message) || (isBedrockType(config.environment?.["TYPE"])
               ? (data.restart_required ? t("Allowlist and operators saved. Restart the server to apply the allowlist on/off change.") : t("Allowlist and operators saved."))
               : t("Users and whitelist saved."));
            await showSyncResult(id, message, sync);
         } else {
            const data = await res.json().catch(() => null);
            throw new Error(data?.detail || t("Failed to save user configuration"));
         }
      } catch (e: any) {
         await showAlert(t("Error saving users: {error}", { error: e.message }), t("Save Failed"));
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
            throw new Error(data?.detail || t("Failed to retry live permission sync"));
         }
         const sync: UserPermissionSync | null = data.live_sync || null;
         if (selectedIdRef.current === id) setUserPermissionSync(sync);
         await showSyncResult(id, fromBackend(sync?.summary || data.message) || t("Permission sync updated."), sync);
      } catch (e: any) {
         await showAlert(t("Error retrying live permission sync: {error}", { error: e.message }), t("Sync Retry Failed"));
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
         if (!res.ok) throw await responseError(res, t("Couldn't load the list of Minecraft versions."));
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

   // Counts the searches, so the slow answer to an earlier one doesn't replace this one's
   const modpackSearch = useRef(0);
   const handleModpackSearch = async (query: string, provider: string) => {
      const search = ++modpackSearch.current;
      setIsModpackLoading(true);
      setModpackSearchError("");
      try {
         const url = provider === "modrinth"
            ? `/api/mods/search/${provider}?q=${encodeURIComponent(query)}&class_type=modpack&only_server_side=${onlyServerSideModpacks}`
            : `/api/mods/search/${provider}?q=${encodeURIComponent(query)}&class_type=modpack`;
         const res = await fetch(url);
         if (!res.ok) {
            const body = await res.json().catch(() => null);
            throw new Error(typeof body?.detail === "string" ? body.detail : t("{provider} search failed", { provider }));
         }
         const data = await res.json();
         if (search !== modpackSearch.current) return;
         setModpackResults(Array.isArray(data) ? data : []);
      } catch (e) {
         if (search !== modpackSearch.current) return;
         console.error("Search error:", e);
         setModpackSearchError(e instanceof Error ? e.message : t("{provider} search failed", { provider }));
         setModpackResults([]);
      } finally {
         if (search === modpackSearch.current) setIsModpackLoading(false);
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

      const finalEnv = resourcePackEnv(config.environment, editingBedrock || editingPumpkin);

      // Explicitly clear legacy problematic keys but KEEP internal tracking
      delete finalEnv["ISOPOD_PACK_ID"];

      // A Server Settings field left empty is left to server.properties (#89)
      for (const field of instanceProperties?.id === selectedId ? instanceProperties.fields : []) {
         if (finalEnv[field.env] !== undefined && !finalEnv[field.env].trim()) delete finalEnv[field.env];
      }

      const updatedConfig = { ...config, environment: finalEnv };

      if (JSON.stringify(updatedConfig) === originalConfig) {
         await showAlert(t("No changes to save."), t("Settings"), "info");
         return;
      }

      const status = statuses[selectedId];
      const isRunning = status && status.is_running;

      let proceed = false;
      let shouldRestartAfter = false;

      if (isRunning && !can(selectedId, "control")) {
         proceed = await showConfirm(t("Save the changes? They apply the next time the server starts. You don't have permission to restart it."), t("Save Configuration"), { confirmLabel: t("Save") });
      } else if (isRunning) {
         const confirmed = await showConfirm(t("Apply changes and restart the server now?"), t("Apply Configuration"), { confirmLabel: t("Save and restart") });
         if (confirmed) {
            proceed = true;
            shouldRestartAfter = true;
         }
      } else {
         const confirmed = await showConfirm(t("Save changes to instance configuration?"), t("Save Configuration"), { confirmLabel: t("Save") });
         if (confirmed) {
            proceed = true;
         }
      }

      if (!proceed) return;

      setIsSaving(true);
      let saveOver = () => {};
      configSave.current = new Promise(resolve => { saveOver = resolve; });
      try {
         const res = await fetch(`/api/instances/${selectedId}/config`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(updatedConfig)
         });
         setIsSaving(false);
         if (!res.ok) throw await responseError(res, t("Failed to save config"));
         const saved = await res.json().catch(() => ({}));
         if (configForRef.current === selectedId) {
            // The server type and version can decide the image
            const now = { ...updatedConfig, image: saved.image || updatedConfig.image, environment: { ...updatedConfig.environment } };
            for (const [key, value] of Object.entries<string | null>(saved.corrected || {})) {
               if (value === null) delete now.environment[key];
               else now.environment[key] = value;
            }
            setOriginalConfig(JSON.stringify(now));
            originalConfigRef.current = JSON.stringify(now);
            setConfig(now); // Also update live state
         }
         saveOver();
         await fetchInstanceMods(selectedId, true);
         void refreshFiles();

         const notDownloaded = failedDownloads(saved, modText);
         if (shouldRestartAfter) {
            setIsEditModalOpen(false); // Exit to main screen
            toastFor(selectedId)(t("Changes saved. Restarting the server."));
            // The restart can show a message too, and there's only room for one at a time
            await handleRestart(selectedId);
            if (notDownloaded) await showAlert(`${t("Changes saved.")}\n${notDownloaded}`, modText("Some Mods Weren't Downloaded"), "warning");
         } else if (notDownloaded) {
            await showAlert(`${t("Changes saved.")}\n${notDownloaded}`, modText("Some Mods Weren't Downloaded"), "warning");
            fetchStatus(selectedId);
         } else {
            toastFor(selectedId)(saved.snapshot
               ? t("Saved. Changes apply on next launch. A snapshot was taken first, so you can roll back from the sidebar or the Backups tab.")
               : t("Saved. Changes apply on next launch."));
            fetchStatus(selectedId);
         }

      } catch (e: any) {
         saveOver();
         await showAlert(t("Save Error: {error}", { error: e.message }), t("Save Failed"));
      } finally {
         setIsSaving(false);
      }
   };

   const handleRestoreSnapshot = async (id: string, snapshot: PendingSnapshot) => {
      const isRunning = statuses[id]?.is_running;
      const confirmed = await showConfirm(
         t("Roll back to {reason}? This puts the world, mods, config, and server settings back to how they were then. Everything since is lost.", { reason: midSentence(fromBackend(snapshot.reason)) }) +
            (isRunning ? ` ${t("The server will be stopped first.")}` : ""),
         t("Restore Previous State"),
         { confirmLabel: t("Restore"), destructive: true },
      );
      if (!confirmed) return;
      try {
         if (isRunning) {
            const stopRes = await fetch(`/api/instances/${id}/stop`, { method: "POST" });
            if (!stopRes.ok) throw await responseError(stopRes, t("Failed to stop the server"));
         }
         const res = await fetch(`/api/instances/${id}/backups/${encodeURIComponent(snapshot.name)}/restore`, { method: "POST" });
         if (!res.ok) throw await responseError(res, t("Restore failed"));
         toastFor(id)(`${t("Restored the previous state.")}${movedPorts((await res.json()).moved_ports)} ${t("Start the server when you're ready.")}`);
      } catch (e) {
         console.error("Snapshot restore failed", e);
         await showAlert(errorMessage(e), t("Restore Failed"));
      } finally {
         fetchStatus(id);
      }
   };

   const handleDismissSnapshot = async (id: string) => {
      try {
         const res = await fetch(`/api/instances/${id}/snapshots/pending`, { method: "DELETE" });
         if (!res.ok) throw await responseError(res, t("Failed to dismiss"));
      } catch (e) {
         console.error("Dismiss snapshot failed", e);
         await showAlert(errorMessage(e), t("Error"));
      } finally {
         fetchStatus(id);
      }
   };

   const handleRestart = async (id: string) => {
      try {
         setStatuses((prev: Record<string, InstanceStatus>) => ({
            ...prev,
            [id]: { ...prev[id], is_running: true, is_ready: false, mods_changed: false, startup_status: "Restarting...", startup_percent: 0 }
         }));
         const res = await fetch(`/api/instances/${id}/restart`, { method: "POST" });
         if (wasInterrupted(res)) return;
         if (!res.ok) throw await responseError(res, t("Failed to restart the server"));

         // Modal closure already handled by handleSaveConfig if coming from there

         setTimeout(() => {
            fetchStatus(id);
         }, 2000);
         const { warning } = await res.json().catch(() => ({}));
         if (warning) await showAlert(warning, t("Started with a Warning"), "warning");
      } catch (e) {
         console.error("Restart failed", e);
         fetchStatus(id);
         await showAlert(t("Restart Error: {error}", { error: errorMessage(e) }), t("Restart Failed"));
      }
   };

   // Everyone but admins only gets at a server's data folder
   const fetchFileList = async (id: string | null, path: string = isAdmin ? "." : "data") => {
      const request = ++latestFileListRef.current;
      openFolderRef.current = { id, path };
      setIsFilesLoading(true);
      setFilesError("");
      try {
         const url = id
            ? `/api/instances/${id}/files?path=${encodeURIComponent(path)}`
            : `/api/files?path=${encodeURIComponent(path)}`;
         const res = await fetch(url);
         if (!res.ok) throw await responseError(res, t("Failed to list files"));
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
         if (!res.ok) throw await responseError(res, t("The server answered {status}", { status: res.status }));
         const data = await res.json();
         if (!Array.isArray(data?.compatible) || !Array.isArray(data?.incompatible)) throw new Error(t("The answer couldn't be read"));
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
         if (!res.ok) throw new Error(t("Could not read file"));
         const data = await res.json();
         setViewingFile({ name, instanceId: id, path, content: data.content, original: data.content, saving: false });
      } catch (e: any) {
         await showAlert(e.message, t("File Error"));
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
         if (!res.ok) throw new Error(data.detail || t("Could not save file"));
         const notice = [
            data.restart_required ? t("Saved. Restart the server to apply this change.") : t("Saved."),
            data.synced_env?.length > 0 && t("Also updated in the server's settings: {settings}", { settings: data.synced_env.join(", ") }),
         ].filter(Boolean).join(" ");
         setViewingFile(current => current?.saving && current.path === file.path && current.instanceId === file.instanceId
            ? { ...current, original: file.content, saving: false }
            : current);
         // Else the next save in Edit would put the old values back
         if (data.environment) applySavedEnv(file.instanceId, env => ({ ...env, ...data.environment }));
         toastFor(file.instanceId)(notice);
      } catch (error) {
         setViewingFile(current => current?.path === file.path && current.instanceId === file.instanceId ? { ...current, saving: false } : current);
         await showAlert(error instanceof Error ? error.message : t("Could not save file"), t("File Error"));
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

   // Whose files are open, null for all of them
   const fileServer = isGlobalBrowser ? null : selectedId;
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
            const err = await res.json().catch(() => ({ detail: t("Failed to create") }));
            throw new Error(err.detail || t("Failed to create"));
         }
         setInlineEditing(null);
         toastFor(fileServer)(t("Created {name}.", { name: name.trim() }));
         await refreshFiles();
      } catch (err: any) {
         await showAlert(err.message, t("Create Error"));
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
            const err = await res.json().catch(() => ({ detail: t("Failed to rename") }));
            throw new Error(err.detail || t("Failed to rename"));
         }
         setInlineEditing(null);
         toastFor(fileServer)(t("Renamed {from} to {to}.", { from: oldName, to: newName.trim() }));
         await refreshFiles();
      } catch (err: any) {
         await showAlert(err.message, t("Rename Error"));
      }
   };

   // The backend leaves out what's gone, or a folder that would go into itself
   const showFileResult = async (action: "Deleted" | "Moved" | "Copied", done: unknown, names: string[]) => {
      if (Array.isArray(done) && done.length < names.length) {
         const vars = { done: done.length };
         const all = names.length;
         const [message, title] = action === "Deleted" ? [tn(all, "Deleted {done} of {n} item.", "Deleted {done} of {n} items.", vars), t("Not Everything Was Deleted")]
            : action === "Moved" ? [tn(all, "Moved {done} of {n} item.", "Moved {done} of {n} items.", vars), t("Not Everything Was Moved")]
               : [tn(all, "Copied {done} of {n} item.", "Copied {done} of {n} items.", vars), t("Not Everything Was Copied")];
         await showAlert(`${message} ${t("The rest is gone already, or is a folder that can't go into itself.")}`, title, "warning");
      } else {
         const what = { what: countFiles(names) };
         toastFor(fileServer)(action === "Deleted" ? t("Deleted {what}.", what) : action === "Moved" ? t("Moved {what}.", what) : t("Copied {what}.", what));
      }
   };

   const countFiles = (names: string[]) => names.length === 1 ? names[0].split("/").pop() : t("{count} items", { count: names.length });

   const handleDeleteFilesOrFolders = async (names: string[]) => {
      if (!names || names.length === 0) return;
      const msg = names.length === 1 
         ? t("Are you sure you want to delete \"{name}\"?", { name: names[0] })
         : t("Are you sure you want to delete {n} items?", { n: names.length });
      const confirmed = await showConfirm(msg, t("Delete"), { confirmLabel: t("Delete"), destructive: true });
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
            const err = await res.json().catch(() => ({ detail: t("Failed to delete") }));
            throw new Error(err.detail || t("Failed to delete"));
         }
         const { deleted } = await res.json();
         setSelectedFileNames([]);
         await refreshFiles();
         await showFileResult("Deleted", deleted, names);
      } catch (err: any) {
         await showAlert(err.message, t("Delete Error"));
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
         window.open(`${base}/download?${new URLSearchParams(paths.map(p => ["paths", p]))}`, "_blank");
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
            const data = await res.json().catch(() => ({ detail: t("Conflict detected") }));
            setFileConflictModal({
               title: t("File Conflict"),
               message: t("One or more files already exist in destination:\n{files}", { files: data.detail }),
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
            const err = await res.json().catch(() => ({ detail: t("Operation failed") }));
            throw new Error(err.detail || t("Operation failed"));
         }

         const { moved, copied } = await res.json();
         if (action === "cut" && moved?.length !== 0) {
            setFileClipboard(null);
         }
         setSelectedFileNames([]);
         await refreshFiles();
         await showFileResult(action === "cut" ? "Moved" : "Copied", action === "cut" ? moved : copied, sourceRelPaths);
      } catch (err: any) {
         await showAlert(err.message, action === "cut" ? t("Move Error") : t("Copy Error"));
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
            const err = await res.json().catch(() => ({ detail: t("Upload failed") }));
            throw new Error(err.detail || t("Upload failed"));
         }
         toastFor(fileServer)(t("Uploaded {what}.", { what: countFiles(Array.from(files, f => f.name)) }));
         await refreshFiles();
      } catch (err: any) {
         await showAlert(err.message, t("Upload Error"));
      } finally {
         // A list asked for since then is still loading, or has already said it's done
         if (latestFileListRef.current === listBefore) setIsFilesLoading(false);
      }
   };

   // On phones the tabs are in a row that scrolls sideways
   useEffect(() => {
      document.querySelectorAll('.modal-nav > [aria-current="page"], [role="tab"][aria-selected="true"]').forEach(tab => tab.scrollIntoView({ block: "nearest", inline: "center" }));
   }, [editTab, settingsTab, addTab, isEditModalOpen, isSettingsModalOpen, isAddModalOpen]);

   const openFileMenu = (file: any, x: number, y: number) => {
      if (!selectedFileNames.includes(file.name)) setSelectedFileNames([file.name]);
      setFileContextMenu({ x, y, target: file });
   };

   // Opening a folder from the keyboard replaces the row that had the focus
   const focusFileList = useRef(false);
   const fileListRef = useRef<HTMLDivElement>(null);
   useEffect(() => {
      if (!focusFileList.current || isFilesLoading) return;
      focusFileList.current = false;
      (document.querySelector<HTMLElement>("[data-file-row]") ?? fileListRef.current)?.focus();
   }, [fileList, isFilesLoading]);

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

         if (editTab !== "files" || !isOnTop(fileListRef.current)) return;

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
      env["TYPE"] === "MODRINTH" || isTechnicPack(env) ? (env["ISOPOD_MODPACK_LOADER"] || "") : (env["TYPE"] || "");

   // The Minecraft version to search for, or null while it's looked up
   const searchableVersionRef = useRef<string | null>("");
   const modSearchKey = JSON.stringify([selectedId, modSearchQuery, modSearchProvider, modSearchVersion, modSearchLoader]);
   const handleModSearch = async () => {
      window.clearTimeout(modSearchTimerRef.current);
      if (searchableVersionRef.current === null) return; // it searches by itself once that's known
      const searchId = ++latestModSearchRef.current;
      setIsModSearching(true);
      setModSearchFailed(false);
      try {
         const res = await fetch(`/api/mods/search/${modSearchProvider}?q=${encodeURIComponent(modSearchQuery)}&mc_version=${encodeURIComponent(modSearchVersion)}&loader=${encodeURIComponent(modSearchLoader)}`);
         if (!res.ok) throw await responseError(res, t("Server returned {status}", { status: res.status }));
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
                        icon_url: item.icon_url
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
         await showCurseForgeError(t("Search Error: {error}", { error: e.message }), t("Search Failed"));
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
         if (Array.isArray(data)) {
            for (const m of data) if (m.provider === "modrinth" && !m.unknown && m.requested_id) shortNames.current[m.requested_id.toLowerCase()] = m.id.toLowerCase();
            applySavedEnv(configFor, env => withKnownIds(env, "MODRINTH_PROJECTS", data));
         }
         if (request !== latestModsMetaRef.current) return;
         setInstalledModsMeta(data);
         if (Array.isArray(data)) {
            setModMetaCache(prev => {
               const updated = { ...prev };
               for (const item of data) {
                  if (item.id) {
                     updated[item.id.toLowerCase()] = {
                        name: item.name,
                        icon_url: item.icon_url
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
      if (!can(instId || selectedId, "configure")) return;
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

   const modUpdates = useModUpdates(selectedId, (id: string, job: UpdateJob) => {
      applySavedEnv(id, env => withModUpdates(env, job.settings));
      fetchStatus(id);
      fetchInstanceMods(id);
      if (job.error || job.failed.length > 0) setModUpdatesOpen(true);
      else {
         const count = job.updated.length;
         toastFor(id)(count === 1 ? t("Updated {name} to {version}.", { name: job.updated[0].name, version: job.updated[0].to }) : modText("Updated {count} mods.", { count }));
         setModUpdatesOpen(false);
      }
   });
   const { open: loadModUpdates } = modUpdates;
   const updatableCount = modUpdates.check?.updates.length ?? 0;

   /** Downloads the configured mods that are missing. Says if that fails, and whether it worked at all. */
   const syncMods = async (id: string) => {
      try {
         const res = await fetch(`/api/instances/${id}/mods/sync`, { method: "POST" });
         if (!res.ok) throw await responseError(res, modText("Failed to sync mods"));
         const data = await res.json();
         fetchStatus(id);
         await fetchInstanceMods(id);
         const downloaded: string[] = data.downloaded || [];
         const failed = failedDownloads(data, modText);
         const lines = [];
         if (downloaded.length) lines.push(downloaded.length === 1 ? modText("Downloaded 1 missing mod: {names}.", { names: downloaded[0] }) : modText("Downloaded {count} missing mods: {names}.", { count: downloaded.length, names: downloaded.join(", ") }));
         if (failed) lines.push(failed);
         if (failed) await showAlert(lines.join("\n"), modText("Mod Sync Incomplete"), "warning");
         else if (downloaded.length) toastFor(id)(downloaded.length > 3 ? modText("Downloaded {count} missing mods.", { count: downloaded.length }) : lines[0]);
         return true;
      } catch (e) {
         console.error("Error syncing mods", e);
         await showAlert(modText("Could not check mods: {error}", { error: errorMessage(e) }), modText("Mod Sync Failed"));
         return false;
      }
   };

   const handleCheckModUpdates = async () => {
      const id = selectedId;
      if (!id) return;
      if (modUpdates.job?.running) return setModUpdatesOpen(true);
      setIsInstanceModsLoading(true);
      try {
         if (!await syncMods(id)) return;
         const found = await modUpdates.runCheck(id);
         if (selectedIdRef.current !== id) return;
         if (found.updates.length > 0 || found.skipped.length > 0) setModUpdatesOpen(true);
         else toastFor(id)(found.checked > 0 ? modText("All mods are up to date.") : modText("There are no installed mods to check."));
      } catch (e) {
         console.error("Error checking for mod updates", e);
         await showAlert(errorMessage(e), modText("Couldn't Check for Updates"));
      } finally {
         if (selectedIdRef.current === id) setIsInstanceModsLoading(false);
      }
   };

   const loaderVersionKey = (type?: string) => LOADER_VERSION_ENV[(type || "").toUpperCase()] || "LOADER_VERSION";
   // As saved, because that's whose files the Mods tab changes. Until the settings are loaded, the status says it.
   const savedType = useMemo<string>(() => originalConfig ? JSON.parse(originalConfig).environment?.["TYPE"] || "" : "", [originalConfig]);
   const serverType = (configLoaded ? savedType : selectedId && statuses[selectedId]?.type) || "";
   const isPluginServer = PLUGIN_SERVER_TYPES.includes(serverType.toUpperCase());
   const modText = modTextFor(isPluginServer);
   // The Mods tab shows the plugins of a server that runs both
   const pluginsShown = !!hybridOf(serverType) && hybridList === "plugins";
   // Only jars on disk are installed; configured, modpack and in-flight mods download on start
   const installedModCount = instanceMods.filter(m => m.source === "file").length;
   const pendingModCount = instanceMods.length - installedModCount;
   // Bedrock servers have no mods, resource pack bundling, or Java player management, and name some world settings differently
   const editingBedrock = isBedrockType(serverType);
   const editingPumpkin = isPumpkinType(serverType);
   const autoPauseOn = (config.environment?.["ENABLE_AUTOPAUSE"] || "").toLowerCase() === "true";
   const autoPauseMinutes = Math.max(1, Math.round(Number(config.environment?.["AUTOPAUSE_TIMEOUT_EST"] || AUTO_PAUSE_DEFAULT_MINUTES * 60) / 60));
   const worldEnv = editingBedrock ? { seed: "LEVEL_SEED", name: "LEVEL_NAME" } : { seed: "SEED", name: "LEVEL" };

   const splitEnvList = (value?: string) => (value || "").split(',').map(s => s.trim()).filter(Boolean);

   const projectOf = (id: string) => {
      const project = envModId(id).toLowerCase();
      return shortNames.current[project] ?? project;
   };

   // Moves each mod's id between its provider's enabled and disabled lists (e.g. MODRINTH_PROJECTS and MODRINTH_DISABLED).
   // A mod not already listed is added only when it came from that provider.
   const moveModsInEnv = (env: Record<string, string>, mods: InstanceModItem[], targetEnabled: boolean) => {
      let next = env;
      for (const [provider, keys] of Object.entries(MOD_ENV_KEYS)) {
         let enList = splitEnvList(next[keys.enabled]);
         let disList = splitEnvList(next[keys.disabled]);
         let changed = false;
         for (const mod of mods) {
            const targetId = projectOf(mod.id);
            const matched = enList.find(x => projectOf(x) === targetId)
               || disList.find(x => projectOf(x) === targetId)
               || (mod.provider === provider ? mod.id : null);
            if (!matched) continue;
            enList = enList.filter(x => projectOf(x) !== targetId);
            disList = disList.filter(x => projectOf(x) !== targetId);
            (targetEnabled ? enList : disList).push(matched);
            changed = true;
         }
         if (changed) next = { ...next, [keys.enabled]: enList.join(','), [keys.disabled]: disList.join(',') };
      }
      return next;
   };

   const removeModsFromEnv = (env: Record<string, string>, mods: InstanceModItem[]) => {
      const targets = new Set(mods.flatMap(m => [projectOf(m.id), m.filename.toLowerCase()]));
      const next = { ...env };
      for (const keys of Object.values(MOD_ENV_KEYS)) {
         for (const key of [keys.enabled, keys.disabled]) {
            if (next[key]) {
               next[key] = splitEnvList(next[key]).filter(x => !targets.has(projectOf(x))).join(',');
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
      let packSettings: Record<string, string> = {};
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
            if (!res.ok) throw new Error(t("Failed to toggle mod"));
            packSettings = { ...packSettings, ...(await res.json().catch(() => ({}))).environment };
            toggled.push(mod);
         } catch (e) {
            console.error("Error toggling mod", e);
            failed.push(mod.name);
         }
      }

      if (toggled.length > 0) {
         applySavedEnv(selectedId, env => ({ ...moveModsInEnv(env, toggled, targetEnabled), ...packSettings }));
         fetchStatus(selectedId);
      }

      fetchInstanceMods(selectedId);
      if (failed.length > 0) {
         await showAlert(targetEnabled ? t("Failed to enable: {mods}", { mods: failed.join(", ") }) : t("Failed to disable: {mods}", { mods: failed.join(", ") }), t("Error"));
      }
   };

   const deleteMods = async (mods: InstanceModItem[]) => {
      if (!selectedId || mods.length === 0) return;
      const confirmed = mods.length === 1
         ? await showConfirm(modText("Are you sure you want to remove \"{name}\"? This will delete the mod file.", { name: mods[0].name }), modText("Remove Mod"), { confirmLabel: t("Remove"), destructive: true })
         : await showConfirm(modText("Are you sure you want to remove {count} mods? This will delete their mod files.", { count: mods.length }), modText("Remove Mods"), { confirmLabel: t("Remove"), destructive: true });
      if (!confirmed) return;

      const removed: InstanceModItem[] = [];
      let packSettings: Record<string, string> = {};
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
            if (!res.ok) throw new Error(t("Failed to delete mod"));
            packSettings = { ...packSettings, ...(await res.json().catch(() => ({}))).environment };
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
         applySavedEnv(selectedId, env => ({ ...removeModsFromEnv(env, removed), ...packSettings }));
         fetchStatus(selectedId);
         fetchInstanceMods(selectedId);
      }
      if (failed.length > 0) {
         await showAlert(t("Failed to remove: {mods}", { mods: failed.join(", ") }), t("Error"));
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
            throw new Error(errData.detail || t("Upload failed"));
         }
         fetchStatus(selectedId);
         await fetchInstanceMods(selectedId);
         toastFor(selectedId)(modText("Mod \"{name}\" uploaded.", { name: file.name }));
      } catch (e: any) {
         console.error("Upload error", e);
         await showAlert(modText("Failed to upload mod: {error}", { error: e.message }), t("Upload Error"));
      } finally {
         if (modFileInputRef.current) {
            modFileInputRef.current.value = "";
         }
      }
   };

   const exportModsList = async () => {
      if (instanceMods.length === 0) {
         showAlert(modText("No mods installed to export."), t("Export List"), "info");
         return;
      }
      const text = instanceMods
         .map(m => `${m.name} (${m.version || t("unknown")}) [${m.enabled ? t("Enabled") : t("Disabled")}]`)
         .join('\n');
      try {
         await copyText(text);
      } catch (err) {
         console.error("Failed to copy the mods list:", err);
         showAlert(copyFailed(), t("Couldn't Copy"));
         return;
      }
      showToast(instanceMods.length === 1 ? modText("Copied a list of 1 mod to the clipboard.") : modText("Copied a list of {count} mods to the clipboard.", { count: instanceMods.length }));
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

   const openModMenu = (mod: InstanceModItem, x: number, y: number) => {
      const key = modKey(mod);
      if (!selectedModKeys.includes(key)) {
         setSelectedModKeys([key]);
         setModSelectionAnchor(key);
      }
      setModContextMenu({ x, y });
   };

   useEffect(() => {
      clearModSelection();
   }, [selectedId]);

   const modListRef = useRef<HTMLDivElement>(null);
   useEffect(() => {
      if (!editorOpen || editTab !== "mods" || editingBedrock || pluginsShown || modListView !== "list" || dialog) return;
      const handleKeyDown = (e: KeyboardEvent) => {
         const tag = (e.target as HTMLElement)?.tagName?.toLowerCase();
         if (tag === 'input' || tag === 'textarea' || tag === 'select' || !isOnTop(modListRef.current)) return;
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
   }, [editorOpen, editTab, pluginsShown, modListView, dialog, filteredInstanceMods, selectedMods]);

   const handleResourcePackSearch = async (query: string, provider: string) => {
      const request = ++latestResourcePackSearchRef.current;
      setIsResourcePackSearching(true);
      setResourcePackSearchError("");
      const mc_version = searchableVersionRef.current;
      if (mc_version === null) return; // it searches by itself once that's known
      try {
         const res = await fetch(`/api/mods/search/${provider}?q=${encodeURIComponent(query)}&class_type=resourcepack&mc_version=${encodeURIComponent(mc_version)}`);
         if (!res.ok) throw await responseError(res, t("Server returned {status}", { status: res.status }));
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
      if (!isAdmin) {
         const { version } = await fetch("/api/system/info").then(res => res.json()).catch(() => ({}));
         if (version) setUpdateInfo({ current_version: version });
         return;
      }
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
         const lines = (own(serverLogs, id) || "").split('\n').filter(Boolean);
         const lastLine = lines[lines.length - 1] || "";
         setManualLogs(prev => ({
            ...prev,
            [id]: [...(own(prev, id) || []), { anchor: lastLine, content }]
         }));
      };

      try {
         const res = await fetch(`/api/instances/${id}/command`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ command: cmd })
         });
         if (!res.ok) throw await responseError(res, t("Failed to send command"));
         const data = await res.json();
         const output = (data.output || "").trim();

         if (data.success === false) {
            // Keep the command in the box so it can be retried
            appendToConsole(`\n> ${cmd}\n${output ? output + "\n" : ""}[Isopod] ${t("Command failed.")}`);
            return;
         }
         appendToConsole(`\n> ${cmd}\n${output}`);
         setConsoleCommand("");
      } catch (e) {
         console.error("Failed to send command", e);
         appendToConsole(`\n> ${cmd}\n[Isopod] ${t("Command failed: {error}", { error: errorMessage(e) })}`);
      } finally {
         setIsExecuting(false);
      }
   };

   const performSystemUpdate = async () => {
      const confirmed = await showConfirm(t("This downloads the latest release and restarts Isopod. Servers on host Docker stay online. With Docker-in-Docker, running servers save and stop first, and servers set to restart come back afterwards. Proceed?"), t("Update Isopod"), { confirmLabel: t("Update") });
      if (!confirmed) return;

      setIsSettingsModalOpen(false);
      setIsUpdatingSystem(true);
      setUpdateProgressState({
         stage: "initiating",
         progress: 15,
         message: t("Downloading and checking the update...")
      });

      try {
         const res = await fetch("/api/system/update", { method: "POST" });
         if (!res.ok) {
            const errData = await res.json().catch(() => ({ detail: t("Failed to trigger update") }));
            throw new Error(errData.detail || t("Failed to trigger update"));
         }

         setUpdateProgressState({
            stage: "rebuilding",
            progress: 35,
            message: t("Pulling latest changes and rebuilding container...")
         });

         // Record update flag in localStorage so when page reloads, it checks version & shows success toast
         remember("isopod_just_updated", "true");
         remember("isopod_target_version", updateInfo?.latest_version || "");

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
            message: t("Container restarting. Waiting for application to come back online...")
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
                        message: t("Update complete! Running {version}. Refreshing...", { version: info.version || t("the latest version") })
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
                  message: t("Rebuilding and starting updated container...")
               } : null);
            }

            if (attempts >= maxAttempts) {
               clearInterval(pollInterval);
               clearInterval(progressInterval);
               setUpdateProgressState(prev => prev ? {
                  ...prev,
                  stage: "error",
                  progress: 85,
                  message: t("Isopod didn't come back on {latest_version}.", { latest_version: updateInfo?.latest_version || t("the new version") }),
                  errorDetails: t("The container may still be compiling or starting. You can manually reload the page or check your docker logs.")
               } : null);
            }
         }, 1500);

      } catch (e: any) {
         setUpdateProgressState({
            stage: "error",
            progress: 0,
            message: t("Failed to initiate update"),
            errorDetails: e.message || t("Could not connect to the update service.")
         });
         setIsUpdatingSystem(false);
      }
   };

   const cacheModMeta = (res: ModSearchHit) => {
      const meta = {
         name: res.name || res.id,
         icon_url: res.icon_url || undefined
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
         version: "-",
         enabled: true,
         size: 0,
         modified: Date.now() / 1000,
         modified_str: t("Installing..."),
         icon_url: isMain ? (res.icon_url || null) : null,
         summary: isMain ? (res.summary || null) : null,
         url: isMain ? (res.url || (provider === 'modrinth' ? `https://modrinth.com/mod/${id}` : null)) : null,
         provider,
         source: "pending"
      };
   };

   // The server stops at every start if a mod in its settings has no file for it. Null if they fit, or nobody can tell.
   const modsThatDontFit = async (ids: string[], provider: ModProvider, env: Record<string, string>) => {
      const loader = getInstanceModLoader(env) || "VANILLA";
      const data = await fetch("/api/mods/check-compatibility", {
         method: "POST",
         headers: { "Content-Type": "application/json" },
         body: JSON.stringify({ mc_version: env["VERSION"] || "latest", loader, [`${provider}_ids`]: ids })
      }).then(res => res.ok ? res.json() : null).catch(() => null);
      if (!Array.isArray(data?.incompatible) || !data.incompatible.length) return null;
      return {
         ids: data.incompatible.map((m: { id: string }) => m.id) as string[],
         server: `${loader === "VANILLA" ? t("this server") : loader[0] + loader.slice(1).toLowerCase()}${data.mc_version ? ` ${data.mc_version}` : ""}`,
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
      const loadSaved = async () => {
         await configSave.current;
         if (configForRef.current === id) return JSON.parse(originalConfigRef.current);
         const res = await fetch(`/api/instances/${id}/config`);
         if (!res.ok) throw await responseError(res, t("Failed to load the server's settings"));
         return res.json();
      };
      const runs = (env: Record<string, string> = {}) => JSON.stringify([env["VERSION"], getInstanceModLoader(env)]);
      try {
         let saved = await loadSaved();
         let unfit;
         // Checked again if the server got another version or software meanwhile
         for (let checked = ""; checked !== runs(saved.environment); saved = await loadSaved()) {
            checked = runs(saved.environment);
            unfit = await modsThatDontFit(ids, provider, saved.environment || {});
         }
         if (unfit) {
            const names = unfit.ids.map(x => x === res.id ? res.name || x : modMetaCache[x.toLowerCase()]?.name || x);
            await showAlert(tn(names.length, "{names} has no file for {server}, and the server can't start without one. Nothing was added.", "{names} have no file for {server}, and the server can't start without one. Nothing was added.", { names: names.join(", "), server: unfit.server }), modText("Mod Doesn't Fit"), "warning");
            return;
         }
         if (deletionsOf(id) !== deleted) return;
         const putRes = await fetch(`/api/instances/${id}/config`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ...saved, environment: addIds(saved.environment || {}) })
         });
         if (!putRes.ok) throw await responseError(putRes, modText("Failed to install mod"));
         const data = await putRes.json().catch(() => ({}));
         applySavedEnv(id, addIds);
         fetchStatus(id);
         const failed = failedDownloads(data, modText);
         if (failed) await showAlert(`${t("Added to the server.")}\n${failed}`, modText("Mod Download Incomplete"), "warning");
      } catch (e) {
         console.error("Error installing mod", e);
         await showAlert(t("Could not install {name}: {error}", { name: res.name || res.id, error: errorMessage(e) }), t("Install Failed"));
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
         if (!depRes.ok) throw await responseError(depRes, t("Failed to fetch dependencies"));
         const depIds: string[] = await depRes.json();
         toAdd = [...new Set([res.id, ...depIds])];
      } catch (e) {
         console.error("Failed to fetch dependencies", e);
         const install = await showConfirm(t("Couldn't look up what {name} needs: {error}\n\nInstall it without its dependencies?", { name: res.name || res.id, error: errorMessage(e) }), t("Dependencies Unavailable"), { confirmLabel: t("Install") });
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
            tn(unsaved, "Discard {n} unsaved change?", "Discard {n} unsaved changes?"),
            t("Unsaved Changes"),
            { confirmLabel: t("Discard"), cancelLabel: t("Keep editing"), destructive: true },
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
         if (e.key.toLowerCase() === 'a' && (e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey) {
            const typing = (e.target as HTMLElement)?.closest?.('input, textarea, select, [contenteditable]');
            // Only when the dashboard is what the user is looking at
            if (typing || dialog || tours.active || batchBusy || isEditModalOpen || isSettingsModalOpen || isAddModalOpen || !isOnTop(dashboardRef.current)) return;
            e.preventDefault();
            picked.selectAll();
            return;
         }
         if (e.key !== 'Escape') return;
         if (tours.active) return; // The tour closes itself and leaves what's under it open
         if (dialog) { dialog.onResult(null); return; }
         if (escapeTaken(e)) return;
         if (fileConflictModal) { fileConflictModal.onResolve("cancel"); return; }
         if (updateProgressState) { if (updateProgressState.stage === "error") setUpdateProgressState(null); return; }
         if (deleteTarget) { if (!deletingServer.current) setDeleteTarget(null); return; }
         if (contextMenu) { setContextMenu(null); return; }
         if (batchMenu) { setBatchMenu(null); return; }
         if (modContextMenu) { setModContextMenu(null); return; }
         if (fileContextMenu) { setFileContextMenu(null); return; }
         if (isExportModalOpen) { if (!isExporting) closeExport(); return; }
         if (isSettingsModalOpen) { closeSettings(); return; }
         if (isVersionModalOpen) { setIsVersionModalOpen(false); return; }
         if (isEditModalOpen) {
            if (inlineEditing || (editTab === "mods" && selectedModKeys.length > 0)) return;
            closeEditModal();
            return;
         }
         if (isAddModalOpen) { setIsAddModalOpen(false); return; }
         if (!batchBusy) picked.clear();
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

   const openEditModal = (id = selectedId) => {
      if (!id) return;
      setIsGlobalBrowser(false);
      setIsEditModalOpen(true);
      setEditTab(firstTab(id) ?? "logs");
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
         if (!res.ok) throw await responseError(res, t("Failed to dismiss"));
      } catch (e) {
         console.error("Dismiss crash failed", e);
         await showAlert(errorMessage(e), t("Error"));
      } finally {
         fetchStatus(id);
      }
   };

   const handleDismissModsChanged = async (id: string) => {
      try {
         const res = await fetch(`/api/instances/${id}/mods/changed`, { method: "DELETE" });
         if (!res.ok) throw await responseError(res, t("Failed to dismiss"));
      } catch (e) {
         console.error("Dismiss mod changes failed", e);
         await showAlert(errorMessage(e), t("Error"));
      } finally {
         fetchStatus(id);
      }
   };

   const openSettings = (tab = isAdmin ? "general" : "account") => {
      setOriginalGlobalSettings(JSON.stringify(globalSettings));
      setIsSettingsModalOpen(true);
      setSettingsTab(tab);
   };

   // Opens Settings with the cursor in the LAN Address field
   const [focusLanAddress, setFocusLanAddress] = useState(false);
   const setLanAddress = () => {
      openSettings();
      setFocusLanAddress(true);
   };

   // A CurseForge error that a key in Settings would fix offers to open that tab (#178)
   const showCurseForgeError = async (message: string, title: string) => {
      if (!isCurseForgeKeyError(message)) {
         await showAlert(message, title);
         return;
      }
      if (await showConfirm(message, title, { confirmLabel: t("Open CurseForge settings"), cancelLabel: t("Close") })) openSettings("curseforge");
   };

   const fetchGlobalSettings = async () => {
      try {
         const res = await fetch("/api/settings");
         if (res.ok) {
            const data = await res.json();
            // Only admins get all of them
            setGlobalSettings(prev => ({ ...prev, ...data }));
            rememberTheme(data.theme);
            setSavedLanAddress(data.lanAddress || "");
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
      } else if (originalGlobalSettings && JSON.stringify(globalSettings) !== originalGlobalSettings) {
         setGlobalSettings(JSON.parse(originalGlobalSettings));
      }
      setNewWhitelistUser("");
      setFocusLanAddress(false);
      setIsSettingsModalOpen(false);
   };

   const handleSaveGlobalSettings = async () => {
      setIsSavingGlobal(true);
      const savedBefore = originalGlobalSettings;
      let updatedSettings = { ...globalSettings, lanAddress: (globalSettings.lanAddress || "").trim().replace(/^\[|\]$/g, "") };
      setGlobalSettings(updatedSettings);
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
            throw new Error(data.detail || t("Failed to save global settings"));
         }
         setOriginalGlobalSettings(JSON.stringify(updatedSettings));
         rememberTheme(updatedSettings.theme);
         setSavedLanAddress(updatedSettings.lanAddress);
         if (updatedSettings.showSnapshots !== undefined) {
            setVersionFilters(prev => ({ ...prev, Snapshots: !!updatedSettings.showSnapshots }));
         }
         if (updatedSettings.defaultMemory) setNewMemory(updatedSettings.defaultMemory);
         if (updatedSettings.defaultLoader) setSelectedAddLoader(updatedSettings.defaultLoader.toUpperCase());
         if (updatedSettings.defaultWhitelistEnabled !== undefined) setModalWhitelistEnabled(updatedSettings.defaultWhitelistEnabled);
         if (updatedSettings.defaultWhitelistUsers) setModalWhitelistUsers(updatedSettings.defaultWhitelistUsers);
         showToast(t("Settings saved."));
      } catch (e) {
         console.error(e);
         if (closedWhileSaving.current) {
            setGlobalSettings(JSON.parse(savedBefore));
            setOriginalGlobalSettings(savedBefore);
         }
         await showAlert((e as Error).message, t("Error"));
      } finally {
         closedWhileSaving.current = false;
         setIsSavingGlobal(false);
      }
   };

   useEffect(() => setTheme(globalSettings.theme), [globalSettings.theme]);
   // Back at the login page, a theme that was only being tried out is gone
   useEffect(() => () => setTheme(savedTheme()), []);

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

      const justUpdated = remembered("isopod_just_updated");
      if (justUpdated) {
         remember("isopod_just_updated", null);
         const targetVer = remembered("isopod_target_version") || "";
         remember("isopod_target_version", null);
         showToast(targetVer ? t("Isopod was updated to {version}.", { version: targetVer }) : t("Isopod was updated to the latest version."));
         checkSystemUpdates(true);
      } else {
         checkSystemUpdates();
      }
   }, []);

   // After logging in again: what closed the notes was the session ending, so nobody could say so then
   useEffect(() => {
      notesOf(username ?? "");
      const ids = unsavedNotes();
      if (ids.length) void showAlert(t("Your last changes to the notes of {servers} aren't saved. Open the Notes tab there to save them.", { servers: ids.join(", ") }), t("Notes Not Saved"));
      // eslint-disable-next-line react-hooks/exhaustive-deps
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
         if (isAdmin) void fetchDiskSpace();
      }, 5000);
      return () => clearInterval(interval);
   }, [instances, globalSettings.autoRefresh, isAdmin]);

   // An admin changed what this user may do (`can` is a new one then). What's gone mustn't stay on screen.
   const canBefore = useRef(can);
   useEffect(() => {
      if (canBefore.current === can) return;
      canBefore.current = can;
      if (!isAdmin) {
         setIsAddModalOpen(false);
         setSettingsTab("account");
         if (isGlobalBrowser) {
            setIsGlobalBrowser(false);
            setIsEditModalOpen(false);
         }
      }
      // The Edit window would have no tabs left
      if (selectedId && !firstTab(selectedId)) setIsEditModalOpen(false);
      setContextMenu(null);
      fetchGroups();
      void fetchInstances().then(shown => {
         if (!shown) return;
         setStatuses(prev => Object.fromEntries(Object.entries(prev).filter(([id]) => shown.includes(id))));
         const selected = selectedIdRef.current;
         if (!selected || shown.includes(selected)) return;
         setIsEditModalOpen(false);
         setSelectedId(window.matchMedia(PHONE).matches ? null : shown[0] ?? null);
      });
      // eslint-disable-next-line react-hooks/exhaustive-deps
   }, [can]);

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
         const { text, dropped } = appendConsole(own(consoleTextRef.current, id) || "", chunk);
         consoleTextRef.current[id] = text;
         setServerLogs(prev => ({ ...prev, [id]: text }));
         // Lines that fell off the top move Clear's cut-off point back with them
         if (dropped) setClearedLogsOffset(prev => ({ ...prev, [id]: Math.max(0, (own(prev, id) || 0) - dropped) }));
         if (commandsReadyIn(chunk)) setCommandsReady(prev => ({ ...prev, [id]: true }));
      };
      source.onerror = () => {
         setIsLogsLoading(false);
         // Refused for good. If that's because this login ended, any other call shows the login screen (#327).
         if (source.readyState === EventSource.CLOSED) fetch("/api/instances").catch(() => {});
         // Or because the user may not see the console anymore (#64)
         if (source.readyState === EventSource.CLOSED) recheckAccess();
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
   const searchableLoader = config.environment ? getInstanceModLoader(config.environment) : "";
   // What "latest" stands for depends on the server software: Paper can be behind Minecraft (#371)
   const [latestForLoader, setLatestForLoader] = useState<Record<string, string>>({});
   const onLatest = editorOpen && configLoaded && /^latest$/i.test(serverVersion);
   useEffect(() => {
      if (!onLatest) return;
      let current = true;
      fetch(`/api/meta/latest?loader=${encodeURIComponent(searchableLoader)}`)
         .then(res => res.ok ? res.json() : null).catch(() => null)
         .then(data => { if (current) setLatestForLoader(prev => ({ ...prev, [searchableLoader]: typeof data?.version === "string" ? data.version : latestRelease?.id || "" })); });
      return () => { current = false; };
   }, [onLatest, searchableLoader, selectedId]);
   // Modrinth and CurseForge don't know "latest", and hardly any mod lists snapshots. Null until it's known.
   const searchableVersion = /^latest$/i.test(serverVersion) ? latestForLoader[searchableLoader] ?? null : /^snapshot$/i.test(serverVersion) ? "" : serverVersion;
   searchableVersionRef.current = searchableVersion;
   useEffect(() => {
      if (!editorOpen || !configLoaded) return;
      if (searchableVersion === null) {
         setModSearchResults([]);
         modResultsForRef.current = "";
         return;
      }
      setModSearchVersion(searchableVersion);
      setModSearchLoader(searchableLoader);
      setModSearchResults([]);
      modResultsForRef.current = "";
      handleResourcePackSearch(resourcePackQuery, resourcePackProvider);
   }, [editorOpen, configLoaded, selectedId, searchableVersion, searchableLoader]);

   // Only while the mod search is open: a failed search shows a dialog, wherever the user is.
   // Leaving it or changing what to search for drops a search that's still waiting or running.
   const lastModQueryRef = useRef("");
   const modSearchOpen = editorOpen && configLoaded && editTab === "mods" && modListView === "search" && !editingBedrock && !pluginsShown && searchableVersion !== null;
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
         loadModUpdates(selectedId).catch(e => console.error("Couldn't load the mod updates", e));
      } else setModUpdatesOpen(false);
   }, [editorOpen, selectedId, editTab, editingBedrock, loadModUpdates]);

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
   const rollbackNeedsStop = !!selectedStatus?.is_running && !can(selectedId, "control");
   const savedLevel = useMemo<string>(() => originalConfig ? JSON.parse(originalConfig).environment?.[worldEnv.name] || "" : "", [originalConfig, worldEnv.name]);
   const savedVersion = useMemo<string>(() => originalConfig ? JSON.parse(originalConfig).environment?.["VERSION"] || "" : "", [originalConfig]) || selectedStatus?.version || "";
   const modsChangedNotice = selectedId && selectedStatus?.mods_changed && (
      <div role="status" className="mx-3 mt-3 px-3 py-2 bg-warn/10 border border-warn/30 rounded flex flex-wrap items-center gap-x-3 gap-y-2 text-xs text-warn" data-testid="mods-changed">
         <AlertCircle className="w-4 h-4 flex-shrink-0" />
         <span className="flex-1 min-w-48">
            {hybridOf(serverType)
               ? t("Restart to apply your changes. The server is still running with the mods and plugins it started with.")
               : modText("Restart to apply mod changes. The server is still running with the mods it started with.")}
         </span>
         {can(selectedId, "control") && <button
            onClick={() => handleRestart(selectedId)}
            className="px-2.5 py-1 rounded border border-warn/40 font-bold hover:bg-warn/10 transition-colors"
         >
            {t("Restart")}
         </button>}
         <button
            onClick={() => handleDismissModsChanged(selectedId)}
            className="px-2.5 py-1 rounded border border-line text-muted hover:text-strong hover:bg-hover transition-colors"
         >
            {t("Dismiss")}
         </button>
      </div>
   );
   // Commands go over RCON, so they work from the moment it's up; the status poll is the fallback
   const commandsAccepted = !!selectedStatus?.is_running && (!!selectedStatus?.is_ready || !!(selectedId && commandsReady[selectedId]));
   const serverStopping = selectedStatus?.startup_status === "Stopping...";
   const detectedLanAddress = lanAddressFrom(window.location.hostname);
   const addressInfo: ServerAddressInfo | null = selectedStatus && {
      port: selectedStatus.port,
      publicIp: selectedStatus.public_ip,
      hostname: selectedStatus.hostname,
      bedrockAddress: selectedStatus.bedrock_address,
      bedrockPort: selectedStatus.bedrock_port,
      isBedrock: isBedrockType(selectedStatus.type),
      lan: savedLanAddress || detectedLanAddress,
   };
   // Read when User Management opens; drives the Banned Players list and each row's Ban/Unban button
   const banList = useBans(selectedId ?? undefined);

   // Merge server logs with output from console commands. Each line is tagged
   // so Simplified mode can always keep what the user ran and its response.
   const getMergedLogLines = (id: string) => {
      const base = own(serverLogs, id) || "";
      const offset = own(clearedLogsOffset, id) || 0;
      const baseLogs = base.length >= offset ? base.slice(offset) : "";
      const merged = baseLogs.split('\n').map(text => ({ text, fromCommand: false }));
      (own(manualLogs, id) || []).forEach(entry => {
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
         // The same from Pumpkin, and what `say` writes (#88)
         /^[\d:]+ +INFO (Starting Pumpkin|Loading minecraft:|Server is now running|\[Server\])/, /\bpanicked at\b/,
         /\[Server thread\/INFO\]: \[(?!Rcon: Stopping)/,
         // Java refusing its launch options (#56)
         /^Error\b/, /^(Unrecognized|Improperly specified|Conflicting|Invalid|Unexpected|Missing)\b.*\b(option|heap|size|value)/
      ];
      // Java gives the reason on the next line
      const JAVA_FAILED = /^Error occurred during initialization/;
      return logLines
         .filter(({ text, fromCommand }, i) => {
            if (fromCommand || (i > 0 && JAVA_FAILED.test(logLines[i - 1].text))) return true;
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
   // Nobody clicked it open if it's instead of a tab this user can't use
   useEffect(() => {
      if (editsServer && selectedId && editTab === "files" && openFolderRef.current?.id !== selectedId) fetchFileList(selectedId);
      // eslint-disable-next-line react-hooks/exhaustive-deps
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
         tn(unsaved, "Discard {n} unsaved change?", "Discard {n} unsaved changes?"),
         t("Unsaved Changes"),
         { confirmLabel: t("Discard"), cancelLabel: t("Keep editing"), destructive: true },
      );
      // Or they'd be back when this server is opened again
      if (discard) discardChanges();
      return discard;
   };
   const selectServer = async (id: string | null) => {
      if (id !== selectedId) {
         if (!(await confirmLeaveEmbedded())) return false;
         setSelectedId(id);
         setServerToReveal(id);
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
         await copyText(textToCopy);
         setLogCopied(true);
         setTimeout(() => setLogCopied(false), 2000);
      } catch (err) {
         console.error("Failed to copy logs:", err);
         showAlert(copyFailed(), t("Couldn't Copy"));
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
      copyText(text).then(() => {
         if (id) {
            setCopiedId(id);
            setTimeout(() => setCopiedId(null), 1500);
         }
      }).catch(err => {
         console.error('Failed to copy: ', err);
         showAlert(copyFailed(), t("Couldn't Copy"));
      });
   };


   // On phones the side panel covers everything else, like a window
   const isPhone = useMedia(PHONE);
   const panelRef = useRef<HTMLElement>(null);
   const panelCovers = isPhone && !!selectedInstance && !consoleLayout;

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
            if (panelCovers) setSelectedId(null); // What the tour points at can be behind it
         },
         selectFirstServer: () => {
            if (instances.length > 0) setSelectedId(prev => prev ?? instances[0].id);
         },
         openSettings: (tab) => {
            if (isSettingsModalOpen) setSettingsTab(tab);
            else openSettings(tab);
         },
      };
   });

   const openAddInstance = () => {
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
   };

   return (
      <div
         className={`relative flex h-dvh bg-surface text-body font-sans selection:bg-accent-line/40 overflow-hidden${catMode ? " cat-mode" : ""}`}
         style={catMode ? { backgroundImage: MEOW_BACKGROUND } : undefined}
      >
         <div className="flex-1 min-w-0 flex flex-col">
            {/* It adapts to its own width, since the side panel takes some of the window's */}
            <header className={`@container ${catMode ? "bg-transparent" : "bg-bar"} border-b border-line-soft flex-shrink-0 shadow-sm z-10`}>
            <div className="min-h-[52px] flex flex-wrap items-center px-2 @min-[600px]:px-4 gap-x-1 @min-[960px]:gap-x-2 whitespace-nowrap">
               <div className="flex items-center gap-2 border-r border-line-strong pr-2 mr-1 @min-[600px]:pr-4 py-1">
                  <img src="/logo.png" className="w-8 h-8 rounded" alt={t("Isopod Logo")} />
                  <span className="hidden @min-[600px]:inline text-xl font-bold tracking-tight text-strong">{t("Isopod")}</span>
               </div>
               {isAdmin && <button
                  title={t("Add Instance")}
                  aria-label={t("Add Instance")}
                  onClick={openAddInstance}
                  data-tour="add-instance"
                  className="flex items-center gap-2 hover:bg-hover-strong px-2.5 @min-[960px]:px-3 py-2 @min-[960px]:py-1.5 rounded transition-colors text-sm font-medium"
               >
                  <Plus className="w-4 h-4 text-ok" />
                  <span className="hidden @min-[960px]:inline">{t("Add Instance")}</span>
               </button>}
               {isAdmin && <button
                  title={t("All Files")}
                  aria-label={t("All Files")}
                  onClick={() => {
                     setIsGlobalBrowser(true);
                     setEditTab("files");
                     setIsEditModalOpen(true);
                     fetchFileList(null);
                  }}
                  className="flex items-center gap-2 hover:bg-hover-strong px-2.5 @min-[960px]:px-3 py-2 @min-[960px]:py-1.5 rounded transition-colors text-sm font-medium"
               >
                  <Folder className="w-4 h-4 text-warn" />
                  <span className="hidden @min-[960px]:inline">{t("All Files")}</span>
               </button>}
               <button
                  title={t("Settings")}
                  aria-label={t("Settings")}
                  onClick={() => openSettings()}
                  data-tour="settings-button"
                  className="flex items-center gap-2 hover:bg-hover-strong px-2.5 @min-[960px]:px-3 py-2 @min-[960px]:py-1.5 rounded transition-colors text-sm font-medium relative"
               >
                  <Settings className="w-4 h-4 text-soft" />
                  <span className="hidden @min-[960px]:inline">{t("Settings")}</span>
                  {updateInfo?.has_update && (
                     <span className="absolute -top-1 -right-1 flex h-2 w-2">
                        <span className="anim-ping-once absolute inline-flex h-full w-full rounded-full bg-ok-mark"></span>
                        <span className="relative inline-flex rounded-full h-2 w-2 bg-ok-mark"></span>
                     </span>
                  )}
               </button>
               <HelpButton
                  topic="dashboard"
                  label={t("Help")}
                  compact
                  dataTour="help-button"
                  className="text-strong hover:bg-hover-strong px-2.5 @min-[960px]:px-3 py-2 @min-[960px]:py-1.5 rounded text-sm font-medium"
                  iconClassName="text-soft"
               />
               <div className="flex-1" />
               {/* A row of its own on phones */}
               <div className="order-last basis-full pb-2 empty:hidden @min-[480px]:order-none @min-[480px]:basis-auto @min-[480px]:pb-0 @min-[480px]:mr-2">
                  <ResourceTotals usage={resourceUsage} disk={diskSpace?.disks[0]} />
               </div>
               <div className="flex items-center gap-1 @min-[960px]:gap-3">
                  <div className="hidden @min-[640px]:flex flex-col items-end">
                     <span className="text-[11px] font-black text-faint uppercase tracking-tighter leading-none mb-0.5">{t("Version")}</span>
                     <span className="text-[11px] font-mono font-bold text-muted leading-none">{updateInfo?.current_version || "..."}</span>
                  </div>
                  <button
                     onClick={() => setCatMode(prev => !prev)}
                     title={t("Meow")}
                     aria-pressed={catMode}
                     className={`hover:bg-hover-strong p-1.5 rounded transition-colors ${catMode ? "bg-control-strong" : ""}`}
                  >
                     <Cat className="w-4 h-4 text-warn" />
                  </button>
                  <button
                     title={t("Refresh")}
                     aria-label={t("Refresh")}
                     onClick={fetchInstances}
                     className="flex items-center gap-2 hover:bg-hover-strong px-2.5 @min-[960px]:px-3 py-2 @min-[960px]:py-1.5 rounded transition-colors text-sm font-medium"
                  >
                     <RefreshCw className="w-4 h-4 text-info" />
                     <span className="hidden @min-[960px]:inline">{t("Refresh")}</span>
                  </button>
               </div>
            </div>
            </header>

            {consoleLayout && selectedInstance ? (
            /* Console view (#210): the selected server's console and tabs, with a server list to switch */
            <main className={`flex-1 min-h-0 flex max-lg:flex-col gap-3 p-3 phone:p-0 phone:gap-0 ${catMode ? "bg-transparent" : "bg-page"}`}>
               <nav aria-label={t("Servers")} data-tour="server-list" className="lg:w-48 shrink-0 flex lg:flex-col gap-1 max-lg:overflow-x-auto phone:p-2 lg:overflow-y-auto">
                  <button
                     onClick={() => selectServer(null)}
                     className="flex items-center gap-2 px-2 py-1.5 lg:mb-1 max-lg:shrink-0 rounded text-xs font-medium text-muted hover:text-strong hover:bg-hover-strong transition-colors"
                  >
                     <ArrowLeft className="w-3.5 h-3.5" /> {t("All servers")}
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
                           className={`flex items-center gap-2 px-2 py-1.5 max-lg:shrink-0 max-lg:max-w-40 rounded text-left text-sm transition-colors ${inst.id === selectedId ? 'bg-accent-line/20 text-strong outline outline-1 outline-accent-line' : 'text-soft hover:bg-hover-strong'}`}
                        >
                           <span className={`shrink-0 w-2 h-2 rounded-full ${st?.is_running ? (st.is_paused ? 'bg-info-mark' : st.is_ready ? 'bg-ok-mark' : 'bg-warn-mark anim-pulse-stepped') : 'bg-faint'}`} />
                           <span className="truncate min-w-0">{inst.name}</span>
                        </button>
                     );
                  })}
                  {/* The side panel has it on wider screens */}
                  {hasMenu(selectedInstance.id) && <button
                     type="button"
                     onClick={(e) => openServerMenuBelow(e, selectedInstance.id)}
                     title={t("Actions")}
                     aria-label={t("Actions for {name}", { name: selectedInstance.name })}
                     aria-haspopup="menu"
                     className="not-phone:hidden sticky right-0 ml-auto shrink-0 p-2 rounded bg-control text-body"
                  >
                     <MoreVertical className="w-4 h-4" />
                  </button>}
               </nav>
               <div ref={setEditorSlot} className="flex-1 min-w-0 min-h-0" />
            </main>
            ) : (
            <main
               ref={dashboardRef}
               onClick={(e) => { if (!batchBusy && !(e.target as Element).closest("button, a, [role=toolbar]")) picked.clear(); }}
               className={`flex-1 overflow-auto p-3 md:p-6 ${catMode ? "bg-transparent" : "bg-page"}`}>
               {resourceUsage?.memory_check?.overcommitted && (
                  <div role="status" className="mb-4 rounded-lg bg-warn/10 p-3 text-sm text-warn text-warn">{fromBackend(resourceUsage.memory_check.message)}</div>
               )}
               {diskSpace?.disks.filter(d => d.low).map(d => (
                  <div key={d.name} role="status" className="mb-4 rounded-lg bg-warn/10 p-3 text-sm text-warn text-warn">{fromBackend(d.message)}</div>
               ))}
               {connectionLost && instances.length > 0 && (
                  <div role="alert" className="mb-6 flex items-center gap-3 px-4 py-3 rounded-lg border border-warn/40 bg-warn/10 text-warn text-warn text-sm">
                     <AlertCircle className="w-4 h-4 flex-shrink-0" />
                     <span className="flex-1">{t("Lost connection to Isopod. Server statuses are unknown until it's back. Retrying automatically…")}</span>
                     <button onClick={() => reconnectRef.current()} className="px-3 py-1 rounded bg-warn/10 hover:bg-warn/20 font-bold text-xs">{t("Retry")}</button>
                  </div>
               )}
               {loading ? (
                  <div className="text-muted flex items-center gap-2">
                     <RefreshCw className="w-5 h-5 animate-spin" /> {t("Loading Instances...")}
                  </div>
               ) : instances.length === 0 && connectionLost ? (
                  <div role="alert" className="flex flex-col items-center justify-center h-full text-muted gap-3">
                     <AlertCircle className="w-12 h-12 opacity-50" />
                     <p className="font-bold text-body">{t("Can't reach Isopod")}</p>
                     <p className="text-sm">{t("The dashboard can't connect to the Isopod backend. Check that it's running. This page retries automatically.")}</p>
                     <button onClick={() => reconnectRef.current()} className="px-4 py-1.5 rounded bg-accent hover:bg-accent-hover text-on-solid font-bold text-sm">{t("Retry")}</button>
                  </div>
               ) : instances.length === 0 ? (
                  <div data-tour="server-list" className="flex flex-col items-center justify-center h-full text-faint">
                     <div className="mb-4"><IsopodLogo /></div>
                     <p className="font-bold text-body">{t("No servers yet")}</p>
                     <p className="text-sm text-muted mt-1 mb-4">{isAdmin ? t("Create a server or import a world to get started.") : t("An admin of this Isopod hasn't given you access to a server yet.")}</p>
                     {isAdmin && <button onClick={openAddInstance} className="px-4 py-1.5 rounded bg-accent hover:bg-accent-hover text-on-solid font-bold text-sm">{t("Add Instance")}</button>}
                  </div>
               ) : (
                  <div data-tour="server-list" className="space-y-8">
                     {groups.map((groupName) => {
                        const ungrouped = groupName === "No group";
                        const members = instances.filter(inst => (inst.group || "No group") === groupName);
                        if (members.length === 0) return null;
                        return (
                           <ServerGroup
                              key={groupName}
                              name={ungrouped ? t("Servers") : groupName}
                              plain={ungrouped}
                              count={members.length}
                              running={connectionLost ? 0 : members.filter(inst => statuses[inst.id]?.is_running).length}
                              crashed={connectionLost ? 0 : members.filter(inst => { const crash = statuses[inst.id]?.crash; return showsCrash(crash) && crash.state !== "isopod"; }).length}
                              collapsed={collapsedGroups.isCollapsed(groupName)}
                              onToggle={() => collapsedGroups.toggle(groupName)}
                              actions={isAdmin && !ungrouped && (
                                 <>
                                    <button
                                       onClick={() => handleRenameGroup(groupName)}
                                       className="p-1 hover:bg-accent-line/20 rounded text-muted hover:text-info text-xs font-semibold flex items-center gap-1 transition-colors cursor-pointer"
                                       title={t("Rename Group")}
                                    >
                                       <Edit className="w-3.5 h-3.5" /> {t("Rename")}
                                    </button>
                                    <button
                                       onClick={() => handleDeleteGroup(groupName)}
                                       className="p-1 hover:bg-danger/20 rounded text-muted hover:text-danger text-xs font-semibold flex items-center gap-1 transition-colors cursor-pointer"
                                       title={t("Ungroup")}
                                    >
                                       <Trash2 className="w-3.5 h-3.5" /> {t("Ungroup")}
                                    </button>
                                 </>
                              )}
                           >
                              {members.map((inst) => (
                                 <ServerTile
                                    key={inst.id}
                                    name={inst.name}
                                    iconUrl={inst.icon_url ? `${inst.icon_url}?v=${iconCacheBuster}` : undefined}
                                    selected={selectedId === inst.id}
                                    picked={picked.ids.includes(inst.id)}
                                    status={statuses[inst.id]}
                                    connectionLost={connectionLost}
                                    memoryUsed={resourceUsage?.instances[inst.id]?.memory_used}
                                    players={playerLists[inst.id]}
                                    onSelect={(e) => { if (!batchBusy && picked.click(e, inst.id)) return; setSelectedId(inst.id); }}
                                    onContextMenu={(e) => handleContextMenu(e, inst.id)}
                                    onOpenMenu={hasMenu(inst.id) ? (e) => openServerMenuBelow(e, inst.id) : undefined}
                                    menuOpen={contextMenu?.instanceId === inst.id}
                                 />
                              ))}
                           </ServerGroup>
                        );
                     })}
                     {(picked.ids.length > 1 || batchBusy) && batchActions.length > 0 && (
                        <BatchBar allowed={batchActions} count={picked.ids.length} busy={batchBusy} onAction={runBatch} onClear={picked.clear} />
                     )}
                  </div>
               )}
            </main>
            )}
         </div>

         <aside ref={panelRef} tabIndex={-1} className={`outline-none w-60 lg:w-[280px] flex-shrink-0 overflow-y-auto phone:absolute phone:inset-0 phone:w-full phone:z-40 ${!selectedInstance ? "max-lg:hidden phone:hidden" : consoleLayout ? "phone:hidden" : ""} ${catMode ? "bg-transparent phone:bg-surface" : "bg-surface"} border-l border-line-soft flex flex-col shadow-[rgba(0,0,0,0.1)_-4px_0px_15px_-3px] z-20 not-phone:relative animate-in slide-in-from-right duration-300`}>
            {panelCovers && <CoveringLayer of={panelRef} onEscape={() => selectServer(null)} />}
            {selectedInstance ? (
               <>
                  <div className="p-6 flex flex-col items-center border-b border-line relative group">
                     {hasMenu(selectedInstance.id) && <button
                        type="button"
                        onClick={(e) => openServerMenuBelow(e, selectedInstance.id)}
                        title={t("More actions")}
                        aria-label={t("More actions for {name}", { name: selectedInstance.name })}
                        aria-haspopup="menu"
                        aria-expanded={contextMenu?.instanceId === selectedInstance.id}
                        className="absolute top-4 left-4 p-1 rounded-full bg-panel border border-line text-muted hover:text-strong hover:bg-hover transition phone:p-2.5 shadow-lg"
                     >
                        <MoreVertical className="w-3.5 h-3.5" />
                     </button>}
                     <button
                        onClick={() => selectServer(null)}
                        title={t("Close")}
                        className="absolute top-4 right-4 p-1 rounded-full bg-panel border border-line text-faint hover:text-strong hover:bg-hover transition opacity-0 group-hover:opacity-100 focus-visible:opacity-100 pointer-coarse:opacity-100 phone:opacity-100 phone:p-2.5 shadow-lg"
                     >
                        <X className="w-3.5 h-3.5" />
                     </button>
                     <button
                        type="button"
                        aria-label={t("Change icon")}
                        disabled={!can(selectedInstance.id, "configure")}
                        onClick={() => {
                           setPendingIconId(selectedInstance.id);
                           iconInputRef.current?.click();
                        }}
                        className="w-24 h-24 bg-bar rounded-lg shadow-inner flex flex-col items-center justify-center mb-4 relative cursor-pointer disabled:cursor-default group/icon overflow-hidden border border-line-strong enabled:hover:border-info transition-all duration-300"
                        title={can(selectedInstance.id, "configure") ? t("Click to change icon") : undefined}
                     >
                        {selectedInstance.icon_url ? (
                           <img
                              src={`${selectedInstance.icon_url}?v=${iconCacheBuster}`}
                              alt={selectedInstance.name}
                              className="w-16 h-16 object-contain rounded transition-transform duration-300 group-hover/icon:scale-105"
                           />
                        ) : (
                           <Gamepad2 className="w-12 h-12 text-faint transition-transform duration-300 group-hover/icon:scale-105" />
                        )}

                        {/* Premium hover overlay */}
                        {can(selectedInstance.id, "configure") && <div className="absolute inset-0 bg-black/60 opacity-0 group-hover/icon:opacity-100 group-focus-visible/icon:opacity-100 flex items-center justify-center transition-opacity duration-300">
                           <Pencil className="w-6 h-6 text-on-solid drop-shadow-md animate-in zoom-in-50 duration-200" />
                        </div>}

                        {selectedStatus?.is_running && (
                           <span className="absolute top-2 right-2 flex h-3 w-3 z-10">
                              {selectedStatus.is_ready && !selectedStatus.is_paused && (
                                 <span key={selectedInstance.id} className="anim-ping-once absolute inline-flex h-full w-full rounded-full bg-ok-mark"></span>
                              )}
                              <span className={`relative inline-flex rounded-full h-3 w-3 ${selectedStatus.is_paused ? 'bg-info-mark' : selectedStatus?.is_ready ? 'bg-ok-mark' : 'bg-warn-mark anim-pulse-stepped'}`}></span>
                           </span>
                        )}
                     </button>
                     <h2 className="w-full min-w-0 text-lg font-bold text-center leading-tight mb-1 [overflow-wrap:anywhere]" title={selectedInstance.name}>{selectedInstance.name}</h2>
                     <p className="text-xs text-muted text-center">
                        {connectionLost ? t("Unknown") : !selectedStatus?.is_running
                           ? (selectedStatus?.startup_status === "Stopping..." ? t("Stopping...")
                              : (showsCrash(selectedStatus?.crash) ? crashLabel(selectedStatus.crash) : t("Offline")))
                           : (selectedStatus?.is_paused ? t("Sleeping") : selectedStatus?.is_ready ? t("Online") : fromBackend(selectedStatus?.startup_status || "Starting..."))}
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
                                 <div className="w-full bg-inset border border-line p-2 rounded flex flex-col gap-1.5 shadow-inner">
                                    <div className="flex justify-between text-[11px] text-muted font-mono">
                                       <span className="truncate max-w-[150px]">{fromBackend(selectedStatus.startup_status || "Starting...")}</span>
                                       {!!pct && <span>{pct}%</span>}
                                    </div>
                                    <ServerProgressBar
                                       percent={pct}
                                       trackClassName="bg-track h-1.5"
                                       fillClassName={isStopping ? 'bg-warn-mark' : 'bg-info-mark'}
                                    />
                                 </div>
                              </div>
                           );
                        })()
                     )}

                     {!connectionLost && selectedStatus?.crash && (
                        <div role="region" aria-label={t("Crash")} className="w-full mt-3 px-4">
                           <div className={`w-full p-3 rounded flex flex-col gap-2 border ${["recovered", "isopod"].includes(selectedStatus.crash.state) ? "bg-warn/5 border-warn/30" : "bg-danger/5 border-danger/30"}`}>
                              <div className={`flex items-start gap-2 text-xs ${["recovered", "isopod"].includes(selectedStatus.crash.state) ? "text-warn" : "text-danger"}`}>
                                 {selectedStatus.crash.state === "isopod" ? <Power className="w-4 h-4 shrink-0 mt-px" /> : <Skull className="w-4 h-4 shrink-0 mt-px" />}
                                 <span className="flex-1">{crashSummary(selectedStatus.crash)}</span>
                                 <HelpButton topic="crash" iconClassName="w-3.5 h-3.5" />
                              </div>
                              <div className="flex gap-1.5">
                                 {can(selectedInstance.id, "console") && selectedStatus.crash.state !== "isopod" && <button
                                    type="button"
                                    onClick={openCrashReport}
                                    className="flex-1 flex items-center justify-center gap-1.5 px-2 py-1.5 rounded bg-danger/10 hover:bg-danger/20 border border-danger/30 text-danger transition-all font-bold text-xs"
                                 >
                                    <FileText className="w-3.5 h-3.5" />
                                    {t("View Crash Report")}
                                 </button>}
                                 {can(selectedInstance.id, "console") && <button
                                    type="button"
                                    onClick={() => handleDismissCrash(selectedInstance.id)}
                                    className="px-2 py-1.5 rounded border border-line text-muted hover:text-strong hover:bg-hover transition-all text-xs"
                                 >
                                    {t("Dismiss")}
                                 </button>}
                              </div>
                           </div>
                        </div>
                     )}

                     {!connectionLost && can(selectedInstance.id, "backups") && selectedStatus?.pending_snapshot && (
                        <div role="region" aria-label={t("Previous state")} className="w-full mt-3 px-4">
                           <div className="w-full bg-info/5 border border-info/30 p-3 rounded flex flex-col gap-2">
                              <div className="flex items-start gap-2 text-xs text-info">
                                 <History className="w-4 h-4 shrink-0 mt-px" />
                                 <span className="flex-1">
                                    {t("A snapshot was taken {reason}. If the change causes problems, you can roll back.", { reason: midSentence(fromBackend(selectedStatus.pending_snapshot.reason)) })}
                                 </span>
                                 <HelpButton topic="snapshot" iconClassName="w-3.5 h-3.5" />
                              </div>
                              {rollbackNeedsStop && <p id="rollback-needs-stop" className="text-xs text-muted">{t("The server has to be stopped first, and you don't have permission to do that.")}</p>}
                              <div className="flex gap-1.5">
                                 <button
                                    type="button"
                                    onClick={() => handleRestoreSnapshot(selectedInstance.id, selectedStatus.pending_snapshot!)}
                                    disabled={rollbackNeedsStop}
                                    aria-describedby={rollbackNeedsStop ? "rollback-needs-stop" : undefined}
                                    className="flex-1 flex items-center justify-center gap-1.5 px-2 py-1.5 rounded bg-info/10 hover:bg-info/20 border border-info/30 text-info transition-all font-bold text-xs disabled:opacity-50 disabled:pointer-events-none"
                                 >
                                    <RotateCcw className="w-3.5 h-3.5" />
                                    {t("Restore previous state")}
                                 </button>
                                 <button
                                    type="button"
                                    onClick={() => handleDismissSnapshot(selectedInstance.id)}
                                    className="px-2 py-1.5 rounded border border-line text-muted hover:text-strong hover:bg-hover transition-all text-xs"
                                    title={t("Hide this. The snapshot stays in the Backups tab.")}
                                 >
                                    {t("Dismiss")}
                                 </button>
                              </div>
                           </div>
                        </div>
                     )}

                     {!connectionLost && can(selectedInstance.id, "configure") && selectedStatus?.modpack_update && (
                        <div role="region" aria-label={t("Modpack update")} className="w-full mt-3 px-4">
                           <div className="w-full bg-ok/5 border border-ok/30 p-3 rounded flex flex-col gap-2">
                              <div className="flex items-start gap-2 text-xs text-ok">
                                 <Package className="w-4 h-4 shrink-0 mt-px" />
                                 <span className="flex-1 break-words min-w-0">
                                    {t("Update available: modpack version {latest}. This server is on {current}.", { latest: selectedStatus.modpack_update.latest, current: selectedStatus.modpack_update.current })}
                                 </span>
                                 <HelpButton topic="modpack" iconClassName="w-3.5 h-3.5" />
                              </div>
                              <button
                                 type="button"
                                 onClick={openModpackTab}
                                 className="flex items-center justify-center gap-1.5 px-2 py-1.5 rounded bg-ok/10 hover:bg-ok/20 border border-ok/30 text-ok transition-all font-bold text-xs"
                              >
                                 <Package className="w-3.5 h-3.5" />
                                 {t("View Update")}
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
                           readOnly={isBedrockType(selectedStatus.type) || !can(selectedInstance.id, "console")}
                           showOperators={can(selectedInstance.id, "console")}
                           showAlert={showAlert}
                           showConfirm={showConfirm}
                           showPrompt={showPrompt}
                           showSelect={showSelect}
                        />
                     )}
                  </div>

                  {hasMenu(selectedInstance.id) && <div className="p-4 flex flex-col gap-1.5 flex-1 shrink-0">
                     {!can(selectedInstance.id, "control") ? null : selectedStatus?.is_running ? (
                        <div data-tour="server-power" className="flex flex-col gap-1.5">
                           <div className="flex gap-1.5">
                              <button
                                 onClick={() => handleRestart(selectedInstance.id)}
                                 className="flex-1 flex items-center justify-center gap-2 px-3 py-2.5 rounded bg-raised hover:bg-hover border border-line text-body transition-all font-bold text-sm"
                                 title={t("Stops the server safely, then starts it again")}
                              >
                                 <RotateCcw className="w-3.5 h-3.5" />
                                 {t("Restart")}
                              </button>
                              <button
                                 onClick={(e: React.MouseEvent) => handleStop(selectedInstance.id, e)}
                                 className="flex-1 flex items-center justify-center gap-2 px-3 py-2.5 rounded bg-warn/10 hover:bg-warn/20 border border-warn/30 text-warn transition-all font-bold text-sm"
                                 title={t("Saves the world, then stops the server")}
                              >
                                 <Square className="w-3.5 h-3.5 fill-current" />
                                 {t("Stop")}
                              </button>
                           </div>
                           <button
                              onClick={(e: React.MouseEvent) => handleKill(selectedInstance.id, e)}
                              className="flex items-center justify-center gap-2 px-3 py-2 phone:py-2.5 rounded bg-danger/10 hover:bg-danger/20 border border-danger/30 text-danger transition-all font-bold text-sm"
                              title={t("Powers the server off at once without saving. Use only if it's stuck")}
                           >
                              <Skull className="w-3.5 h-3.5" />
                              {t("Force Kill")}
                           </button>
                        </div>
                     ) : (
                        <button
                           onClick={(e: React.MouseEvent) => handleStart(selectedInstance.id, e)}
                           data-tour="server-power"
                           disabled={connectionLost}
                           className="flex items-center gap-3 px-3 py-2.5 rounded bg-ok-solid hover:bg-ok-solid-hover border border-ok-solid text-on-solid transition-colors disabled:opacity-40 disabled:pointer-events-none"
                        >
                           <Play className="w-4 h-4 fill-current" />
                           <span className="font-semibold">{t("Start")}</span>
                        </button>
                     )}

                     {firstTab(selectedInstance.id) && <div className="h-px bg-control my-2"></div>}

                     {firstTab(selectedInstance.id) && <button
                        onClick={() => openEditModal()}
                        data-tour="server-edit"
                        className="flex items-center gap-3 px-3 py-1.5 phone:py-3 rounded hover:bg-hover text-soft transition-colors"
                     >
                        <Edit className="w-4 h-4" /> {t("Edit")}
                     </button>}
                     {can(selectedInstance.id, "files") && <button
                        onClick={() => {
                           setIsGlobalBrowser(false);
                           setIsEditModalOpen(true);
                           setEditTab("files");
                           fetchFileList(selectedInstance.id);
                        }}
                        className="flex items-center gap-3 px-3 py-1.5 phone:py-3 rounded hover:bg-hover text-soft transition-colors"
                     >
                        <Folder className="w-4 h-4" /> {t("Files")}
                     </button>}
                     {isAdmin && <button
                        onClick={() => handleExport(selectedInstance.id)}
                        className="flex items-center gap-3 px-3 py-1.5 phone:py-3 rounded hover:bg-hover text-soft transition-colors"
                     >
                        <Share className="w-4 h-4 text-info" /> {t("Export")}
                     </button>}
                     {isAdmin && <div className="h-px bg-control my-2"></div>}
                     {isAdmin && <button
                        onClick={() => setDeleteTarget(selectedInstance.id)}
                        className="flex items-center gap-3 px-3 py-1.5 phone:py-3 rounded hover:bg-danger/15 text-danger transition-colors"
                     >
                        <Trash2 className="w-4 h-4" /> {t("Delete")}
                     </button>}
                  </div>}

                  <div className={`p-4 bg-raised border-line space-y-3 ${hasMenu(selectedInstance.id) ? "mt-auto border-t" : "border-b"}`}>
                     {addressInfo && <ServerAddresses variant="lines" info={addressInfo} copiedId={copiedId} onCopy={copyToClipboard} onSetLan={isAdmin ? setLanAddress : undefined} />}
                     <div className="flex items-center justify-between text-[11px]">
                        <span className="text-faint uppercase font-bold tracking-wider">{t("Version")}</span>
                        <span className="text-accent-text font-mono font-bold bg-accent-line/10 px-2 py-0.5 rounded border border-accent-line/20">
                           {selectedStatus?.version || t("Unknown")}
                        </span>
                     </div>
                     {can(selectedInstance.id, "configure") && isOutdatedRelease(selectedStatus?.version) && latestRelease && !hybridOf(selectedStatus?.type) && !isPumpkinType(selectedStatus?.type) && !hasOwnVersion(selectedStatus?.type) && (
                        <button
                           onClick={openVersionUpdate}
                           className="w-full flex items-center justify-center gap-2 px-3 py-1.5 text-[11px] font-bold rounded bg-ok/10 text-ok border border-ok/20 hover:bg-ok/20 transition-colors"
                           title={t("Update this world to Minecraft {id}", { id: latestRelease.id })}
                        >
                           <RefreshCw className="w-3 h-3" /> {t("Update to {id}", { id: latestRelease.id })}
                        </button>
                     )}
                     <div className="flex items-center justify-between text-[11px]">
                        <span className="text-faint uppercase font-bold tracking-wider">{t("Last Activity")}</span>
                        <span className="text-muted">
                           {!selectedStatus || connectionLost ? t("Unknown") : selectedStatus.containers?.some(c => c.state === "running") ? t("Now") : selectedStatus.last_online ? lastRan(selectedStatus.last_online) : t("Never")}
                        </span>
                     </div>
                     {selectedStatus?.uptime && (() => {
                        const { session_seconds, total_seconds, peak_players } = selectedStatus.uptime;
                        return [
                           [t("Running For"), session_seconds !== null && formatDuration(session_seconds), t("Since the server's last start")],
                           [t("Total Uptime"), total_seconds > 0 && formatDuration(total_seconds), t("All the time this server has run, as far as Isopod has counted it")],
                           [t("Most Players"), peak_players > 0 && peak_players.toLocaleString(locale()), t("The most players seen online at once")],
                        ].map(([name, value, title]) => value && (
                           <div key={name as string} title={title as string} className="flex items-center justify-between text-[11px]">
                              <span className="text-faint uppercase font-bold tracking-wider">{name}</span>
                              <span className="text-muted">{value}</span>
                           </div>
                        ));
                     })()}
                  </div>
               </>
            ) : (
               <div className="flex flex-col items-center justify-center p-4 md:p-8 h-full text-center text-faint">
                  <Layers className="w-12 h-12 mb-4 opacity-30" />
                  <p className="text-sm">{t("Select an instance to view actions and details.")}</p>
               </div>
            )}
         </aside>

         {isAddModalOpen && (
            <div className="absolute inset-0 z-[100] flex items-center justify-center bg-overlay p-6 phone:p-0">
               <DialogPanel label={t("Add Instance")} className="bg-surface border border-line rounded-lg shadow-2xl w-full max-w-5xl h-[80vh] phone:h-full phone:max-h-none phone:max-w-none phone:rounded-none phone:border-0 flex flex-col overflow-hidden animate-in fade-in zoom-in duration-200">

                  {/* Top Bar: Name, Icon, Group, Port */}
                  <div className="px-6 phone:px-3 py-5 phone:py-3 border-b border-line bg-raised flex items-center phone:items-start gap-6 phone:gap-3">
                     <button
                        type="button"
                        aria-label={t("Choose an icon")}
                        onClick={() => newIconInputRef.current?.click()}
                        title={t("Click to choose an icon")}
                        className="w-16 h-16 bg-bar rounded flex items-center justify-center shadow-inner relative group border border-line-strong cursor-pointer"
                     >
                        {(newIconPreview || selectedModpack?.icon_url) ? <img src={newIconPreview || selectedModpack.icon_url} className="w-full h-full object-cover rounded" /> : <Gamepad2 className="w-8 h-8 text-faint" />}
                        <div className="absolute inset-0 bg-black/60 opacity-0 group-hover:opacity-100 group-focus-visible:opacity-100 flex items-center justify-center transition-opacity cursor-pointer rounded">
                           <Edit className="w-4 h-4 text-on-solid" />
                        </div>
                     </button>
                     <div className="flex-1 min-w-0 space-y-3">
                        <div className="flex phone:flex-wrap items-center gap-4 phone:gap-2">
                           <div className="flex-1 phone:min-w-48">
                              <label className="block text-[11px] font-bold text-faint uppercase tracking-widest mb-1">{t("Instance Name")}</label>
                              <input aria-label={t("Instance Name")}
                                 autoFocus
                                 required={!nameOptional}
                                 maxLength={100}
                                 type="text"
                                 value={newName}
                                 onChange={(e) => setNewName(e.target.value)}
                                 className="w-full bg-inset border border-line px-3 py-1.5 rounded text-lg font-bold text-strong focus:outline-none focus:border-accent-line"
                                 placeholder={nameOptional ? t("Leave empty to keep the name it has") : t("e.g. My Modded World")}
                              />
                           </div>
                           <div className="w-32">
                              <label className="block text-[11px] font-bold text-faint uppercase tracking-widest mb-1">{t("Server Port")}</label>
                              <input
                                 required
                                 type="number"
                                 value={newPort}
                                 min={portBounds.min}
                                 max={portBounds.max}
                                 onChange={(e) => setNewPort(e.target.value)}
                                 className="w-full bg-inset border border-line px-3 py-1.5 rounded text-lg font-mono text-ok focus:outline-none focus:border-accent-line"
                                 placeholder={t("Port")}
                              />
                              <p className="text-xs text-muted">{portHint}</p>
                              <PortRangeWarning port={Number(newPort)} bedrock={addingBedrock} />
                           </div>
                        </div>
                        <div className="flex phone:flex-wrap items-start gap-4 phone:gap-2">
                        <div className="flex-1 phone:min-w-32">
                           <label className="block text-[11px] font-bold text-faint uppercase tracking-widest mb-1">{t("Group")}</label>
                           <select
                              aria-label={t("Group")}
                              value={newGroup}
                              onChange={async (e) => {
                                 const sel = e.target.value;
                                 if (sel) { setNewGroup(sel); return; }
                                 const name = (await showPrompt(t("Enter a name for the new group:"), "", t("New Group")))?.trim();
                                 if (name) setNewGroup(name);
                              }}
                              className="w-full bg-inset border border-line px-3 py-1 text-xs text-muted rounded focus:outline-none focus:border-accent-line"
                           >
                              {Array.from(new Set(["No group", ...groups, newGroup])).map(g => <option key={g} value={g}>{g === "No group" ? t("No group") : g}</option>)}
                              <option value="">{t("+ New Group...")}</option>
                           </select>
                        </div>
                        {!addingBedrock && addTab !== "import" && (
                           <div className="max-w-sm">
                              <label className="block text-[11px] font-bold text-faint uppercase tracking-widest mb-1">{t("RAM")}</label>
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

                  <div className="flex-1 flex phone:flex-col overflow-hidden">
                     {/* Sidebar - Only show in Step 1 */}
                     {addStep === 1 && (
                        <div className="modal-nav w-48 max-lg:w-40 bg-panel border-r border-line p-2 flex flex-col gap-1">
                           <div className="px-3 py-2 text-[11px] font-bold text-faint uppercase tracking-widest mb-1">{t("Server Type")}</div>
                           {[
                              { id: "custom", name: t("Custom"), icon: Gamepad2 },
                              { id: "import", name: t("Import"), icon: Database },
                              { id: "modrinth", name: "Modrinth", icon: RefreshCw },
                              { id: "curseforge", name: "CurseForge", icon: Flame },
                              { id: "technic", name: t("Technic"), icon: Package }
                           ].map((tab) => (
                              <button
                                 key={tab.id}
                                 aria-current={addTab === tab.id ? "page" : undefined}
                                 onClick={() => {
                                    setAddTab(tab.id as any);
                                    // The import would be called what the modpack is called
                                    if (tab.id === "import" && newName === selectedModpack?.name) setNewName("");
                                    if (isPackProvider(tab.id)) {
                                       if (selectedModpack && selectedModpack.provider !== tab.id) {
                                          // Another service's pack can't be installed from this one
                                          if (newName === selectedModpack.name) setNewName("");
                                          clearSelectedModpack();
                                       }
                                       handleModpackSearch("", tab.id);
                                    }
                                 }}
                                 className={`flex items-center gap-3 px-3 py-2 rounded text-sm font-medium transition-all ${addTab === tab.id ? 'bg-accent text-on-solid shadow-lg' : 'text-muted hover:bg-hover hover:text-body'}`}
                              >
                                 <tab.icon className="w-4 h-4" />
                                 {tab.name}
                              </button>
                           ))}
                        </div>
                     )}

                     {/* Step Indicator Sidebar for Step 2 */}
                     {addStep === 2 && (
                        <div className="modal-nav w-48 max-lg:w-40 bg-panel border-r border-line p-2 flex flex-col gap-1">
                           <div className="px-3 py-2 text-[11px] font-bold text-faint uppercase tracking-widest mb-1">{t("Configuration")}</div>
                           <div className="flex items-center gap-3 px-3 py-2 rounded text-sm font-medium text-faint">
                              <Check className="w-4 h-4 text-ok" />
                              {t("Server Type")}
                           </div>
                           <div className="flex items-center gap-3 px-3 py-2 rounded text-sm font-medium bg-accent text-on-solid shadow-lg">
                              <Globe className="w-4 h-4" />
                              {t("World Settings")}
                           </div>
                        </div>
                     )}

                     {/* Content Area */}
                     <div className="flex-1 bg-inset flex flex-col overflow-hidden">
                        {addStep === 1 ? (
                           <>
                              {addTab === "custom" && (
                                 <div className="flex flex-col h-full overflow-y-auto">
                                    {/* Top Half: Minecraft Version Selection */}
                                    {isBedrockType(selectedAddLoader) ? (
                                    <div className="flex-1 min-h-60 flex flex-col p-4 overflow-auto border-b border-line">
                                       <h4 className="text-sm font-bold text-soft flex items-center gap-2 mb-3">
                                          <Layers className="w-4 h-4 text-accent-text" />
                                          {t("Bedrock Version")}
                                       </h4>
                                       <BedrockVersionOptions
                                          value={selectedAddVersion === "latest" ? "LATEST" : selectedAddVersion}
                                          onChange={(v) => setSelectedAddVersion(v === "LATEST" ? "latest" : v)}
                                       />
                                    </div>
                                    ) : addingPumpkin ? (
                                    <div className="flex-1 min-h-60 flex flex-col p-4 overflow-auto border-b border-line">
                                       <h4 className="text-sm font-bold text-soft flex items-center gap-2 mb-3">
                                          <Layers className="w-4 h-4 text-accent-text" />
                                          {t("Pumpkin Version")}
                                       </h4>
                                       <PumpkinVersionOptions value={selectedAddVersion} onChange={setSelectedAddVersion} />
                                    </div>
                                    ) : (
                                    <div className="flex-1 min-h-60 flex flex-col p-4 overflow-hidden border-b border-line">
                                       <div className="flex items-center justify-between mb-3">
                                          <h4 className="text-sm font-bold text-soft flex items-center gap-2">
                                             <Layers className="w-4 h-4 text-accent-text" />
                                             {t("Minecraft Version")}
                                          </h4>
                                          <div className="flex flex-wrap items-center gap-2">
                                             <div className="flex flex-wrap items-center gap-3">
                                                {(['Releases', 'Snapshots', 'Betas', 'Alphas'] as const).map(f => (
                                                   <label key={f} className="flex items-center gap-2 text-xs text-muted hover:text-strong cursor-pointer">
                                                      <input
                                                         type="checkbox"
                                                         checked={versionFilters[f]}
                                                         onChange={(e) => setVersionFilters(prev => ({ ...prev, [f]: e.target.checked }))}
                                                         className="rounded bg-sunken border-line accent-accent-line"
                                                      />
                                                      {{ Releases: t("Releases"), Snapshots: t("Snapshots"), Betas: t("Betas"), Alphas: t("Alphas") }[f]}
                                                   </label>
                                                ))}
                                             </div>
                                             <div className="relative w-48">
                                                <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-faint" />
                                                <input
                                                   type="text"
                                                   placeholder={t("Search...")}
                                                   className="w-full bg-sunken border border-line pl-9 pr-4 py-1.5 rounded text-xs focus:outline-none focus:border-accent-line"
                                                   value={versionSearch}
                                                   onChange={(e) => setVersionSearch(e.target.value)}
                                                />
                                             </div>
                                             <button onClick={fetchMcVersions} aria-label={t("Refresh versions")} className="p-1.5 bg-control hover:bg-hover-strong rounded text-muted transition-colors">
                                                <RefreshCw className={`w-3.5 h-3.5 ${isVersionsLoading ? 'animate-spin' : ''}`} />
                                             </button>
                                          </div>
                                       </div>

                                       <div className="flex-1 border border-line bg-sunken rounded overflow-hidden flex flex-col shadow-inner">
                                          <div className="grid grid-cols-3 px-4 py-2 border-b border-line bg-surface text-[11px] font-bold text-faint uppercase tracking-widest">
                                             <div>{t("Version")}</div>
                                             <div className="text-right">{t("Released")}</div>
                                             <div className="text-right">{t("Type")}</div>
                                          </div>
                                          <Choices label={t("Minecraft version")} className="flex-1 overflow-auto relative">
                                             {isVersionsLoading ? (
                                                <div className="absolute inset-0 flex items-center justify-center bg-sunken/50">
                                                   <div className="flex flex-col items-center gap-3">
                                                      <RefreshCw className="w-8 h-8 text-accent-text animate-spin" />
                                                      <span className="text-xs font-medium text-faint tracking-wide">{t("Fetching versions...")}</span>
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
                                                <div className="flex flex-col items-center justify-center h-full gap-2 text-faint">
                                                   <Search className="w-6 h-6" />
                                                   <p className="text-xs">{t("No versions match your filters")}</p>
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
                                                         {...choice(selectedAddVersion === v.id, () => setSelectedAddVersion(v.id))}
                                                         className={`grid grid-cols-3 px-4 py-2 text-sm font-mono cursor-pointer border-b border-line-soft last:border-0 transition-all ${selectedAddVersion === v.id ? 'bg-accent-line/20 text-accent-text border-l-2 border-l-accent-line' : 'text-muted hover:bg-hover-soft'}`}
                                                      >
                                                         <div className="flex items-center gap-2">
                                                            {v.type === 'release' && <Check className={`w-3 h-3 ${selectedAddVersion === v.id ? 'text-accent-text' : 'text-ok'}`} />}
                                                            <span>{v.id}</span>
                                                         </div>
                                                         <div className="text-right">{new Date(v.releaseTime).toLocaleDateString(locale())}</div>
                                                         <div className="text-right capitalize text-[11px] font-bold">{versionType(v.type)}</div>
                                                      </div>
                                                   ))
                                             )}
                                          </Choices>
                                       </div>
                                    </div>
                                    )}

                                    {/* Bottom Half: Mod Loader selection */}
                                    <div className={`flex-1 ${hybridOf(selectedAddLoader) || selectedAddLoader === "FOLIA" ? "min-h-100" : "min-h-60"} flex flex-col p-4 bg-sunken overflow-hidden`}>
                                       <div className="flex items-center justify-between mb-3">
                                          <h4 className="text-sm font-bold text-soft flex items-center gap-2">
                                             <Cpu className="w-4 h-4 text-accent-text" />
                                             {t("Mod Loader")}
                                          </h4>
                                          <div className="flex flex-wrap bg-panel rounded p-1 border border-line max-w-full">
                                             {['VANILLA', 'FABRIC', 'FORGE', 'NEOFORGE', 'QUILT', 'PAPER', 'PURPUR', 'SPIGOT', 'FOLIA', 'MOHIST', 'YOUER', 'KETTING', 'BEDROCK', 'PUMPKIN'].map(l => (
                                                <button
                                                   key={l}
                                                   onClick={() => selectAddLoader(l)}
                                                   aria-pressed={(selectedAddLoader || '').toUpperCase() === l}
                                                   className={`px-3 py-1 rounded text-[11px] font-bold transition-all flex-shrink-0 ${(selectedAddLoader || '').toUpperCase() === l ? 'bg-accent text-on-solid shadow-md' : 'text-faint hover:text-strong'}`}
                                                >
                                                   {l === 'PUMPKIN' ? t("PUMPKIN (EXPERIMENTAL)") : l}
                                                </button>
                                             ))}
                                          </div>
                                       </div>

                                       {selectedAddLoader === 'FOLIA' && (
                                          <div role="note" className="mb-3 bg-warn/10 border border-warn/30 p-2.5 rounded flex items-start gap-2 text-[11px] text-warn">
                                             <AlertCircle className="w-3.5 h-3.5 mt-px flex-shrink-0" />
                                             <span>
                                                {t(FOLIA_WARNING)}
                                                {!isLoaderLoading && loaderVersions.length === 0 && ` ${t("Folia has no builds for Minecraft {version}; pick a version it supports (1.19.4 or newer).", { version: selectedAddVersion })}`}
                                             </span>
                                          </div>
                                       )}
                                       {hybridOf(selectedAddLoader) && (
                                          <div role="note" className="mb-3 bg-warn/10 border border-warn/30 p-2.5 rounded flex items-start gap-2 text-[11px] text-warn">
                                             <AlertCircle className="w-3.5 h-3.5 mt-px flex-shrink-0" />
                                             <div className="space-y-1">
                                                <HybridNote type={selectedAddLoader} version={selectedAddVersion} missing={!isLoaderLoading && loaderVersions.length === 0} onVersion={setSelectedAddVersion} />
                                             </div>
                                          </div>
                                       )}
                                       <div className="flex-1 border border-line bg-sunken rounded overflow-hidden flex flex-col shadow-inner">
                                          {selectedAddLoader === 'VANILLA' ? (
                                             <div className="flex flex-col items-center justify-center h-full text-faint italic text-xs gap-3 p-4 md:p-8 text-center">
                                                <div className="w-12 h-12 rounded-full border border-line-strong flex items-center justify-center">
                                                   <Box className="w-6 h-6" />
                                                </div>
                                                <p>{t("Vanilla does not require a mod loader.")}</p>
                                             </div>
                                          ) : selectedAddLoader === "SPIGOT" ? (
                                             <div role="note" className="flex flex-col items-center justify-center h-full text-muted text-xs gap-3 p-4 md:p-8 text-center overflow-auto">
                                                <SpigotNote version={selectedAddVersion} missing={!isLoaderLoading && loaderVersions.length === 0} />
                                             </div>
                                          ) : isBedrockType(selectedAddLoader) ? (
                                             <div role="note" className="flex flex-col items-center justify-center h-full text-muted text-xs gap-3 p-4 md:p-8 text-center">
                                                <Gamepad2 className="w-6 h-6 text-accent-text" />
                                                {t(BEDROCK_SERVER_NOTE)}
                                             </div>
                                          ) : addingPumpkin ? (
                                             <div className="h-full p-4 overflow-auto"><PumpkinNote /></div>
                                          ) : (
                                             <>
                                                <div className="grid grid-cols-2 px-4 py-2 border-b border-line bg-surface text-[11px] font-bold text-faint uppercase tracking-widest">
                                                   <div>{t("Loader Version")}</div>
                                                   <div className="text-right">{t("Status")}</div>
                                                </div>
                                                <div className="flex-1 overflow-auto relative">
                                                   {isLoaderLoading ? (
                                                      <div className="absolute inset-0 flex items-center justify-center bg-sunken/50">
                                                         <div className="flex flex-col items-center gap-3">
                                                            <RefreshCw className="w-6 h-6 text-accent-text animate-spin" />
                                                            <span className="text-[11px] text-faint">{t("Scanning versions...")}</span>
                                                         </div>
                                                      </div>
                                                   ) : (
                                                      <Choices label={t("Loader version")} className="divide-y divide-line-soft">
                                                         <div
                                                            {...choice(selectedAddLoaderVersion === 'latest', () => setSelectedAddLoaderVersion("latest"))}
                                                            className={`grid grid-cols-2 px-4 py-2 text-sm cursor-pointer transition-all ${selectedAddLoaderVersion === 'latest' ? 'bg-accent-line/20 text-accent-text border-l-2 border-l-accent-line' : 'text-muted hover:bg-hover-soft'}`}
                                                         >
                                                            <div className="font-bold italic">{t("Latest Recommended")}</div>
                                                            <div className="text-right text-[11px]">{t("AUTO")}</div>
                                                         </div>
                                                         {loaderVersions.filter(lv => lv.id !== "latest").map((lv) => (
                                                            <div
                                                               key={lv.id}
                                                               {...choice(selectedAddLoaderVersion === lv.id, () => setSelectedAddLoaderVersion(lv.id))}
                                                               className={`grid grid-cols-2 px-4 py-2 text-sm font-mono cursor-pointer transition-all ${selectedAddLoaderVersion === lv.id ? 'bg-accent-line/20 text-accent-text border-l-2 border-l-accent-line' : 'text-muted hover:bg-hover-soft'}`}
                                                            >
                                                               <div>{lv.id}</div>
                                                               <div className="text-right">
                                                                  <span className={`text-[11px] px-1.5 py-0.5 rounded ${lv.stable ? 'bg-ok/10 text-ok border border-ok/20' : 'bg-warn/10 text-warn border border-warn/20'}`}>
                                                                     {lv.stable ? t("STABLE") : t("UNSTABLE")}
                                                                  </span>
                                                               </div>
                                                            </div>
                                                         ))}
                                                      </Choices>
                                                   )}
                                                </div>
                                             </>
                                          )}
                                       </div>
                                    </div>
                                 </div>
                              )}

                              {addTab === "import" && (
                                 <div className="flex flex-col items-center justify-center h-full text-faint p-20 text-center space-y-6">
                                    <div className="w-20 h-20 bg-accent-line/10 rounded-full flex items-center justify-center border border-accent-line/20">
                                       <Database className="w-10 h-10 text-accent-text" />
                                    </div>
                                    <div className="space-y-2">
                                       <h3 className="text-xl font-bold text-strong">
                                          {importFile ? t("File Selected") : t("Import Server / World")}
                                       </h3>
                                       <p className="text-sm text-muted max-w-sm">
                                          {importFile ? (
                                             <span className="font-mono text-ok bg-ok/10 px-2 py-1 rounded border border-ok/20 block truncate max-w-xs mx-auto">
                                                {importFile.name}
                                             </span>
                                          ) : (
                                             t("Choose the .zip of an Isopod server export, a Prism Launcher or MultiMC instance, or a singleplayer world.")
                                          )}
                                       </p>
                                    </div>
                                    <div className="flex gap-2">
                                       <label className="px-6 py-2.5 bg-accent hover:bg-accent-hover rounded-lg font-bold text-on-solid transition-all cursor-pointer shadow-lg shadow-accent-line/15 text-sm">
                                          {importFile ? t("Change Zip File") : t("Browse Zip File")}
                                          <input type="file" className="hidden" accept=".zip" onChange={handleImport} />
                                       </label>
                                       {importFile && (
                                          <button
                                             onClick={() => {
                                                setImportFile(null);
                                                setNewName("");
                                             }}
                                             className="px-6 py-2.5 bg-danger/10 hover:bg-danger/20 border border-danger/30 text-danger rounded-lg font-bold transition-all text-sm"
                                          >
                                             {t("Clear")}
                                          </button>
                                       )}
                                    </div>
                                 </div>
                              )}

                              {packTab && (
                                 <div className="flex flex-col h-full bg-panel/50">
                                    <div className="p-4 bg-surface border-b border-line flex flex-col gap-3">
                                       <div className="flex gap-3 w-full">
                                          <div className="flex-1 relative">
                                             <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-faint" />
                                             <input aria-label={t("Search modpacks")}
                                                type="text"
                                                placeholder={t("Search {provider} modpacks...", { provider: PACK_PROVIDERS[packTab] })}
                                                value={searchModpacks}
                                                onChange={(e) => setSearchModpacks(e.target.value)}
                                                onKeyDown={(e) => e.key === 'Enter' && handleModpackSearch(searchModpacks, addTab)}
                                                className="w-full bg-sunken border border-line pl-10 pr-4 py-2 rounded focus:outline-none focus:border-accent-line text-sm"
                                             />
                                          </div>
                                          <button
                                             onClick={() => handleModpackSearch(searchModpacks, addTab)}
                                             className="px-6 py-2 bg-accent hover:bg-accent-hover text-on-solid font-bold rounded text-sm transition-all shadow-lg shadow-accent-line/15"
                                          >
                                             {t("Search")}
                                          </button>
                                       </div>
                                       {addTab === "technic" && (
                                          <p className="text-xs text-muted">{t("Only packs with a server pack are listed. Technic has just the newest version of each.")}</p>
                                       )}
                                       {addTab === "modrinth" && (
                                          <label className="flex items-center gap-2 cursor-pointer self-start">
                                             <input
                                                type="checkbox"
                                                checked={onlyServerSideModpacks}
                                                onChange={(e) => setOnlyServerSideModpacks(e.target.checked)}
                                                className="rounded border-line bg-sunken text-accent-text focus:ring-accent-line"
                                             />
                                             <span className="text-xs text-muted select-none">{t("Show only server-side compatible modpacks")}</span>
                                          </label>
                                       )}
                                    </div>
                                    <div className="flex-1 overflow-auto p-4 grid grid-cols-1 gap-2">
                                       {isModpackLoading ? (
                                          <div className="flex flex-col items-center justify-center h-64 text-faint gap-3">
                                             <RefreshCw className="w-8 h-8 animate-spin" />
                                             <span className="text-sm font-medium">{t("Fetching modpacks...")}</span>
                                          </div>
                                       ) : modpackSearchError ? (
                                          <div role="alert" className="flex flex-col items-center justify-center h-64 text-danger gap-2 px-6 text-center">
                                             <AlertCircle className="w-10 h-10" />
                                             <p className="text-sm font-medium">{t("Couldn't load modpacks")}</p>
                                             <p className="text-xs text-danger break-words max-w-md">{modpackSearchError}</p>
                                             {isCurseForgeKeyError(modpackSearchError) && (
                                                <button
                                                   type="button"
                                                   onClick={() => openSettings("curseforge")}
                                                   className="mt-2 px-3 py-1.5 rounded-lg bg-accent hover:bg-accent-hover text-on-solid font-bold text-xs"
                                                >
                                                   {t("Open CurseForge settings")}
                                                </button>
                                             )}
                                          </div>
                                       ) : modpackResults.length === 0 ? (
                                          <div className="flex flex-col items-center justify-center h-64 text-faint">
                                             <Box className="w-12 h-12 mb-3" />
                                             <p className="text-sm">{t("Enter keywords to find modpacks")}</p>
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
                                                className={`flex items-center gap-4 p-3 rounded-lg border cursor-pointer transition-all ${selectedModpack?.id === pack.id ? 'bg-accent-line/20 border-accent-line shadow-lg shadow-accent-line/5' : 'bg-surface border-line hover:bg-hover-soft hover:border-line-strong'}`}
                                             >
                                                <div className="w-12 h-12 bg-control rounded overflow-hidden flex-shrink-0 shadow-inner">
                                                   {pack.icon_url ? <img src={pack.icon_url} className="w-full h-full object-cover" /> : <Box className="w-full h-full p-2 text-faint" />}
                                                </div>
                                                <div className="flex-1 min-w-0">
                                                   <div className="flex items-center justify-between mb-0.5">
                                                      <h5 className="min-w-0 text-sm">
                                                               {/* The click goes on to the card */}
                                                               <button type="button" aria-pressed={selectedModpack?.id === pack.id} className="block max-w-full font-bold text-body truncate text-left">{pack.name || t("Unknown")}</button>
                                                            </h5>
                                                      <span className="text-[11px] font-mono text-faint bg-sunken px-1.5 py-0.5 rounded italic">{rich("By {author}", [], { author: pack.author || t("Unknown") })}</span>
                                                   </div>
                                                   <p className="text-[11px] text-muted line-clamp-1 leading-relaxed">{pack.summary || t("No description provided.")}</p>
                                                   <div className="flex items-center gap-4 mt-1">
                                                      <span className="text-[11px] font-bold text-faint uppercase flex items-center gap-1"><RefreshCw className="w-2.5 h-2.5" /> {rich("<0/> DL", [(pack.downloads || 0).toLocaleString(locale())])}</span>
                                                   </div>
                                                   {selectedModpack?.id === pack.id && (
                                                      <div className="mt-3 pt-3 border-t border-accent-line/20 flex flex-col gap-2" onClick={(e) => e.stopPropagation()}>
                                                         <label className="text-[11px] font-bold text-muted uppercase tracking-wider">{t("Select Version")}</label>
                                                         {isModpackVersionsLoading ? (
                                                            <div className="flex items-center gap-2 text-xs text-faint">
                                                               <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                                                               <span>{t("Loading versions...")}</span>
                                                            </div>
                                                         ) : modpackVersionsError ? (
                                                            <p role="alert" className="flex items-start gap-1.5 text-xs text-danger">
                                                               <AlertCircle className="w-3.5 h-3.5 mt-px flex-shrink-0" /> {modpackVersionsError}
                                                            </p>
                                                         ) : (
                                                            <div className="flex flex-col gap-1.5">
                                                               <select aria-label={t("Modpack version")}
                                                                  value={selectedModpackVersion}
                                                                  onChange={(e) => setSelectedModpackVersion(e.target.value)}
                                                                  className="w-full bg-sunken border border-accent-line/40 rounded p-1.5 text-xs text-body focus:outline-none focus:border-accent-line font-medium"
                                                               >
                                                                  {modpackVersions.map((v: any) => (
                                                                     <option key={v.id} value={v.id}>
                                                                        {v.name} ({v.game_versions?.join(', ') || t("unknown MC")})
                                                                     </option>
                                                                  ))}
                                                               </select>
                                                               {(() => {
                                                                  const activeVer = modpackVersions.find((v: any) => v.id === selectedModpackVersion);
                                                                  if (!activeVer) return null;
                                                                  return (
                                                                     <div className="flex flex-wrap gap-x-3 gap-y-1 mt-0.5 text-[11px] text-faint">
                                                                        <span className="flex items-center gap-1">
                                                                           <span className="font-semibold text-muted">{t("Minecraft:")}</span> {activeVer.game_versions?.join(', ') || 'N/A'}
                                                                        </span>
                                                                        <span className="flex items-center gap-1">
                                                                           <span className="font-semibold text-muted">{t("Loader:")}</span> {activeVer.loaders?.join(', ') || 'N/A'}
                                                                        </span>
                                                                        <span className="flex items-center gap-1">
                                                                           <span className="font-semibold text-muted">{t("Type:")}</span>
                                                                           <span className={`px-1 rounded text-[11px] uppercase font-bold ${activeVer.version_type === 'release' ? 'bg-ok/10 text-ok' : 'bg-warn/10 text-warn'}`}>
                                                                              {activeVer.version_type || 'N/A'}
                                                                           </span>
                                                                        </span>
                                                                     </div>
                                                                  );
                                                               })()}
                                                               <ServerPackNotice pack={shownServerPack} />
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
                           <div className="flex flex-col h-full p-4 md:p-8 overflow-auto animate-in fade-in slide-in-from-right-4 duration-300">
                              <div className="max-w-xl mx-auto w-full space-y-8">
                                 <div className="flex items-center gap-4 mb-2">
                                    <div className="p-3 bg-accent-line/10 rounded-xl border border-accent-line/20 text-accent-text">
                                       <Globe className="w-8 h-8" />
                                    </div>
                                    <div>
                                       <h3 className="text-2xl font-bold text-strong">{t("World configuration")}</h3>
                                       <p className="text-faint text-sm">{t("Fine-tune your world generation and gameplay rules.")}</p>
                                    </div>
                                 </div>

                                 <div className="space-y-6">
                                    <div className="space-y-3">
                                       <label className="text-[11px] font-bold text-faint uppercase tracking-widest pl-1">{t("World Seed")}</label>
                                       <input
                                          type="text"
                                          value={newSeed}
                                          onChange={(e) => setNewSeed(e.target.value)}
                                          placeholder={t("Leave empty for random seed...")}
                                          className="w-full bg-sunken border border-line p-4 rounded-xl focus:outline-none focus:border-accent-line text-sm font-mono text-strong transition-all hover:border-line-strong"
                                       />
                                       <p className="text-[11px] text-faint italic px-1">{t("Supports text and numbers. Minecraft will hash text seeds.")}</p>
                                    </div>

                                    <div className="grid sm:grid-cols-2 gap-8">
                                       {!addingPumpkin && <div className="space-y-3">
                                          <label className="text-[11px] font-bold text-faint uppercase tracking-widest pl-1">{t("Level Type")}</label>
                                          <select aria-label={t("Level Type")}
                                             value={newLevelType}
                                             onChange={(e) => setNewLevelType(e.target.value)}
                                             className="w-full bg-sunken border border-line p-4 rounded-xl focus:outline-none focus:border-accent-line text-sm text-soft appearance-none transition-all hover:border-line-strong"
                                          >
                                             {addingBedrock ? (
                                                BEDROCK_LEVEL_TYPES.map(type => <option key={type.id} value={type.id}>{t(type.name)}</option>)
                                             ) : (
                                                <>
                                                   <option value="DEFAULT">{t("Default")}</option>
                                                   <option value="FLAT">{t("Flat")}</option>
                                                   <option value="LARGEBIOMES">{t("Large Biomes")}</option>
                                                   <option value="AMPLIFIED">{t("Amplified")}</option>
                                                   <option value="BUFFET">{t("Buffet")}</option>
                                                </>
                                             )}
                                          </select>
                                       </div>}
                                       <div className="space-y-3">
                                          <label className="text-[11px] font-bold text-faint uppercase tracking-widest pl-1">{t("Difficulty")}</label>
                                          <select aria-label={t("Difficulty")}
                                             value={newDifficulty}
                                             onChange={(e) => setNewDifficulty(e.target.value)}
                                             className="w-full bg-sunken border border-line p-4 rounded-xl focus:outline-none focus:border-accent-line text-sm text-soft appearance-none transition-all hover:border-line-strong"
                                          >
                                             <option value="peaceful">{t("Peaceful")}</option>
                                             <option value="easy">{t("Easy")}</option>
                                             <option value="normal">{t("Normal")}</option>
                                             <option value="hard">{t("Hard")}</option>
                                          </select>
                                       </div>
                                    </div>

                                    <div className="grid sm:grid-cols-2 gap-8">
                                       <div className="space-y-3">
                                          <label className="text-[11px] font-bold text-faint uppercase tracking-widest pl-1">{t("Game Mode")}</label>
                                          <select aria-label={t("Game Mode")}
                                             value={newGamemode}
                                             onChange={(e) => setNewGamemode(e.target.value)}
                                             className="w-full bg-sunken border border-line p-4 rounded-xl focus:outline-none focus:border-accent-line text-sm text-soft appearance-none transition-all hover:border-line-strong"
                                          >
                                             <option value="survival">{t("Survival")}</option>
                                             <option value="creative">{t("Creative")}</option>
                                             <option value="adventure">{t("Adventure")}</option>
                                             {!addingBedrock && <option value="spectator">{t("Spectator")}</option>}
                                          </select>
                                       </div>
                                       {!addingBedrock && !addingPumpkin && (
                                       <div className="space-y-3">
                                          <label className="text-[11px] font-bold text-faint uppercase tracking-widest pl-1">{t("Structures")}</label>
                                          <button
                                             type="button"
                                 role="switch"
                                 aria-checked={newGenerateStructures}
                                 aria-label={t("Generate Structures")}
                                 onClick={() => setNewGenerateStructures(!newGenerateStructures)}
                                             className={`w-full flex items-center justify-between p-4 rounded-xl border transition-all ${newGenerateStructures ? 'bg-ok/5 border-ok/20 text-ok' : 'bg-danger/5 border-danger/20 text-danger'}`}
                                          >
                                             <span className="text-sm font-bold uppercase tracking-wider">{newGenerateStructures ? t("Enabled") : t("Disabled")}</span>
                                             {newGenerateStructures ? <Check className="w-5 h-5" /> : <X className="w-5 h-5" />}
                                          </button>
                                       </div>
                                       )}
                                    </div>
                                 </div>

                                 {/* server.properties settings for the first start (#89) */}
                                 <div className="bg-surface border border-line rounded-2xl shadow-xl">
                                    <button
                                       type="button"
                                       onClick={() => setShowNewProperties(!showNewProperties)}
                                       aria-expanded={showNewProperties}
                                       className="w-full flex items-center justify-between p-5 text-left"
                                    >
                                       <div>
                                          <h4 className="font-bold text-strong text-base">{t("Advanced: server settings")}</h4>
                                          <p className="text-xs text-muted">{addingBedrock ? t("Max players, view distance, server name and more. Blank fields use Minecraft's defaults.") : t("Max players, view distance, PvP, MOTD and more. Blank fields use Minecraft's defaults.")}</p>
                                       </div>
                                       <ChevronRight className={`w-5 h-5 text-muted transition-transform ${showNewProperties ? "rotate-90" : ""}`} />
                                    </button>
                                    {showNewProperties && (
                                       <div className="px-5 pb-5 pt-4 border-t border-line">
                                          <ServerPropertiesForm
                                             fields={newPropertyFields}
                                             values={newProperties}
                                             errors={newPropertyErrors}
                                             allowBlank
                                             exclude={["DIFFICULTY", "MODE", "GAMEMODE"]}
                                             motd={{
                                                name: newName.trim() || t("Minecraft Server"),
                                                iconUrl: newIconPreview || selectedModpack?.icon_url || undefined,
                                                defaultText: newServerMotd(newName.trim() || "Minecraft Server"),
                                                placeholder: addTab === "import" ? t("Default: what the import has, or the server's name") : undefined,
                                                hex: addTab === "custom" && hasHexColours(selectedAddLoader, selectedAddVersion),
                                             }}
                                             onChange={(env, value) => setNewProperties(prev => ({ ...prev, [env]: value }))}
                                          />
                                       </div>
                                    )}
                                 </div>

                                 {/* Server Whitelist & Player Access */}
                                 <div className="bg-surface border border-line p-6 rounded-2xl space-y-4 shadow-xl">
                                    <div className="flex items-center justify-between">
                                       <div className="flex items-center gap-3">
                                          <div className="p-2 bg-warn/10 rounded-lg text-warn">
                                             <Shield className="w-5 h-5" />
                                          </div>
                                          <div>
                                             <h4 className="font-bold text-strong text-base">{t("Server Whitelist")}</h4>
                                             <p className="text-xs text-muted">{addingBedrock ? t("Restrict access to specified Xbox gamertags.") : t("Restrict access to specified Minecraft usernames.")}</p>
                                          </div>
                                       </div>
                                       <Switch label={addingBedrock ? t("Allowlist") : t("Server Whitelist")} checked={modalWhitelistEnabled} onChange={setModalWhitelistEnabled} color="bg-warn-solid" />
                                    </div>

                                    <div className="space-y-3 pt-2 border-t border-line">
                                       <div className="flex items-center justify-between">
                                          <label className="text-[11px] font-bold text-muted uppercase tracking-widest block">
                                             {t("Allowed Players ({n})", { n: modalWhitelistUsers.length })}
                                          </label>
                                          <span className="text-[11px] text-faint font-medium">
                                             {modalWhitelistEnabled ? t("Whitelist active") : t("Whitelist inactive (players saved to server roster)")}
                                          </span>
                                       </div>
                                          <div className="flex gap-2">
                                             <input aria-label={t("Player to add")}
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
                                                placeholder={addingBedrock ? t("Enter Xbox gamertag...") : t("Enter Minecraft username...")}
                                                className="flex-1 bg-sunken border border-line px-3 py-2 rounded-lg text-sm text-strong focus:outline-none focus:border-warn/50"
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
                                                className="px-4 py-2 bg-warn/10 hover:bg-warn/20 text-warn font-bold text-xs rounded-lg border border-warn/30 transition-colors"
                                             >
                                                {t("Add Player")}
                                             </button>
                                          </div>

                                          {modalWhitelistUsers.length > 0 ? (
                                             <div className="flex flex-wrap gap-2 pt-1">
                                                {modalWhitelistUsers.map((u) => (
                                                   <span
                                                      key={u}
                                                      className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-sunken border border-line text-xs font-mono text-body"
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
                                                         aria-label={t("Remove {name}", { name: u })}
                                                         onClick={() => setModalWhitelistUsers(modalWhitelistUsers.filter(x => x !== u))}
                                                         className="text-faint hover:text-danger ml-0.5"
                                                      >
                                                         <X className="w-3 h-3" />
                                                      </button>
                                                   </span>
                                                ))}
                                             </div>
                                          ) : (
                                             <p className="text-xs text-faint italic">
                                                {modalWhitelistEnabled
                                                   ? t("No players added yet. Everyone will be blocked until added to the whitelist.")
                                                   : t("No players added yet. The whitelist is off, so anyone can join.")}
                                             </p>
                                          )}
                                       </div>
                                 </div>

                                 <div className="bg-raised border border-line p-6 rounded-2xl flex gap-5 items-start shadow-xl">
                                    <div className="p-2 bg-warn/10 rounded-lg text-warn">
                                       <AlertCircle className="w-6 h-6" />
                                    </div>
                                    <div className="space-y-2">
                                       <h4 className="font-bold text-body">{t("World Management Info")}</h4>
                                       <p className="text-xs text-faint leading-relaxed">
                                          {t("These settings apply to the world created when the server first starts. If you change them later, they may only affect newly generated chunks or require a world reset.")}
                                       </p>
                                    </div>
                                 </div>
                              </div>
                           </div>
                        )}

                     </div>
                  </div>

                  {addStep === 2 && (
                     <div className="px-6 py-3 bg-raised border-t border-line space-y-2">
                        <ServerPackNotice pack={shownServerPack} />
                        <label className="flex items-start gap-2 cursor-pointer">
                           <input
                              type="checkbox"
                              checked={eulaAccepted}
                              onChange={(e) => setEulaAccepted(e.target.checked)}
                              className="mt-0.5 rounded border-line bg-sunken text-ok focus:ring-ok"
                           />
                           {addingBedrock ? (
                              <span className="text-xs text-soft select-none">
                                 {rich("I accept the <0>Minecraft EULA</0> and the <1>Microsoft Privacy Policy</1>, which the Bedrock Dedicated Server is licensed under.", [<a href="https://aka.ms/MinecraftEULA" target="_blank" rel="noopener noreferrer" className="text-accent-text hover:underline" />, <a href="https://go.microsoft.com/fwlink/?LinkId=521839" target="_blank" rel="noopener noreferrer" className="text-accent-text hover:underline" />])}
                              </span>
                           ) : (
                              <span className="text-xs text-soft select-none">
                                 {rich("I accept the <0>Minecraft EULA</0>. Running a Minecraft server requires it.", [<a href="https://aka.ms/MinecraftEULA" target="_blank" rel="noopener noreferrer" className="text-accent-text hover:underline" />])}
                              </span>
                           )}
                        </label>
                     </div>
                  )}

                  {/* Bottom Actions */}
                  <div className="p-4 phone:px-3 bg-raised border-t border-line flex phone:flex-wrap justify-between items-center gap-2 px-6 [&_button]:whitespace-nowrap phone:[&_button]:px-3">
                     <div className="flex items-center gap-4">
                        <HelpButton topic={`new-${addTab}`} label={t("Help")} className="text-xs font-medium phone:[&>span]:hidden" />
                        {addStep === 2 && <ServerPropertyErrorSummary errors={newPropertyErrors} />}
                        {isCreating && addTab === 'import' && (
                           <div className="flex flex-col gap-1.5 w-64 md:w-80">
                              <div className="flex justify-between text-xs font-semibold text-soft">
                                 <span className="text-warn anim-pulse-stepped">{importStatus || t("Uploading & extracting...")}</span>
                                 {importProgress !== null && <span>{importProgress}%</span>}
                              </div>
                              <div className="w-full h-2 bg-track rounded-full overflow-hidden border border-line">
                                 <div
                                    className="h-full bg-ok-mark rounded-full transition-all duration-300 ease-out"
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
                              className="px-6 py-2 rounded bg-transparent hover:bg-hover-strong text-muted hover:text-strong font-bold transition-all text-sm border border-line-strong"
                           >
                              {t("Back")}
                           </button>
                        )}
                        <button
                           onClick={() => setIsAddModalOpen(false)}
                           className="px-6 py-2 rounded bg-transparent hover:bg-hover-strong text-muted hover:text-strong font-bold transition-all text-sm"
                        >
                           {t("Cancel")}
                        </button>
                        {addStep === 1 ? (
                           <button
                              onClick={() => setAddStep(2)}
                              disabled={nameMissing || !portValid || (!addingBedrock && addTab !== 'import' && !isValidMemory(newMemory)) || (addTab === 'import' && !importFile) || (addTab !== 'custom' && addTab !== 'import' && (!selectedModpack || !selectedModpackVersion))}
                              className={`flex items-center gap-2 px-8 py-2 rounded font-bold text-sm shadow-xl transition-all ${nameMissing || !portValid || (!addingBedrock && addTab !== 'import' && !isValidMemory(newMemory)) || (addTab === 'import' && !importFile) || (addTab !== 'custom' && addTab !== 'import' && (!selectedModpack || !selectedModpackVersion)) ? 'bg-control text-faint cursor-not-allowed border border-line' : 'bg-accent hover:bg-accent-hover text-on-solid shadow-accent-line/10'
                                 }`}
                           >
                              {t("Next")} <ChevronRight className="w-4 h-4" />
                           </button>
                        ) : (
                           <button
                              onClick={handleAddInstance}
                              disabled={isCreating || nameMissing || !eulaAccepted || newPropertiesInvalid || serverPack === "loading"}
                              title={eulaAccepted ? undefined : t("Accept the Minecraft EULA to create the server")}
                              className={`px-8 py-2 rounded font-bold text-sm shadow-xl transition-all ${isCreating || nameMissing || !eulaAccepted || newPropertiesInvalid || serverPack === "loading" ? 'bg-control text-faint cursor-not-allowed border border-line' : 'bg-ok-solid hover:bg-ok-solid-hover text-on-solid shadow-ok/10'
                                 }`}
                           >
                              {isCreating ? t("Creating...") : t("Create Instance")}
                           </button>
                        )}
                     </div>
                  </div>

               </DialogPanel>
            </div>
         )}

         {((isEditModalOpen && (selectedInstance || isGlobalBrowser)) || (embeddedEditor && editorSlot && selectedInstance)) && placeEditor(
            <div
               onMouseDown={embeddedEditor ? undefined : onBackdrop(closeEditModal)}
               className={embeddedEditor ? "h-full flex flex-col min-h-0" : "absolute inset-0 z-50 flex items-center justify-center bg-overlay p-6 phone:p-0"}
               data-testid={embeddedEditor ? "console-view" : undefined}
            >
               <EditorFrame {...(embeddedEditor ? {} : { label: isGlobalBrowser ? t("All Files") : t("Editing: {name}", { name: selectedInstance?.name }) })} className={embeddedEditor
                  ? "bg-surface border border-line rounded-lg w-full h-full flex flex-col overflow-hidden"
                  : "bg-surface border border-line rounded-lg shadow-2xl w-full max-w-6xl h-[85vh] phone:h-full phone:max-h-none phone:max-w-none phone:rounded-none phone:border-0 flex flex-col overflow-hidden animate-in fade-in zoom-in duration-200"}>
                  {embeddedEditor ? (
                     /* Console view: the tabs that live on the main page */
                     <div role="tablist" aria-label={t("Server")} className="flex items-center gap-1 px-3 pt-2 border-b border-line bg-raised overflow-x-auto overflow-y-hidden">
                        {[
                           { tab: "logs", label: t("Console"), Icon: Terminal },
                           { tab: "mods", label: editingBedrock ? t("Add-ons") : modText("Mods"), Icon: Box },
                           { tab: "files", label: t("Files"), Icon: Folder },
                           { tab: "properties", label: t("Server Settings"), Icon: Settings },
                           { tab: "backups", label: t("Backups"), Icon: Archive },
                        ].filter(({ tab }) => tabOpen(selectedId, tab)).map(({ tab, label, Icon }) => (
                           <button
                              key={tab}
                              role="tab"
                              aria-selected={editTab === tab}
                              onClick={() => {
                                 setEditTab(tab);
                                 if (tab === "files") fetchFileList(selectedInstance?.id || null);
                                 if (tab === "logs") setLogView("console");
                              }}
                              className={`flex items-center gap-2 px-3 py-2 rounded-t text-sm font-medium whitespace-nowrap border-b-2 -mb-px transition-colors ${editTab === tab ? 'border-accent-line text-strong bg-surface' : 'border-transparent text-muted hover:text-body'}`}
                           >
                              <Icon className="w-4 h-4" />
                              {label}
                           </button>
                        ))}
                        <div className="ml-auto pb-1 flex items-center gap-2 shrink-0">
                           {configChanged && (
                              <>
                                 <ServerPropertyErrorSummary errors={editPropertyErrors} />
                                 <span className="text-[11px] text-warn font-bold flex items-center gap-1"><AlertCircle className="w-3 h-3" /> {t("Unsaved Changes")}</span>
                                 <button
                                    onClick={handleSaveConfig}
                                    disabled={isSaving || editPropertiesInvalid}
                                    className="flex items-center gap-1.5 px-3 py-1.5 rounded bg-accent hover:bg-accent-hover disabled:opacity-50 disabled:cursor-not-allowed text-on-solid text-xs font-bold"
                                 >
                                    {isSaving ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
                                    {t("Save Changes")}
                                 </button>
                              </>
                           )}
                           <HelpButton topic={editingBedrock ? `bedrock-${editTab}` : editingPumpkin && editTab === "version" ? "pumpkin" : editTab} className="p-1.5 hover:bg-hover-strong rounded-full text-muted" iconClassName="w-4 h-4" />
                        </div>
                     </div>
                  ) : (
                  /* Header */
                  <div className="px-6 phone:px-3 py-4 phone:py-2 border-b border-line flex justify-between items-center gap-4 bg-raised">
                     <div className="flex items-center gap-3 min-w-0">
                        <div className="p-1.5 bg-accent-line/10 rounded border border-accent-line/30 shrink-0">
                           <Edit className="w-5 h-5 text-accent-text" />
                        </div>
                        <div className="flex flex-col gap-1 min-w-0">
                           <div className="flex items-center gap-3 min-w-0">
                              <h2 className="text-xl font-bold text-body truncate min-w-0" title={isGlobalBrowser ? t("All Files") : (selectedInstance ? t("Editing: {name}", { name: selectedInstance.name }) : t("Editing"))}>
                                 {isGlobalBrowser ? t("All Files") : (selectedInstance ? t("Editing: {name}", { name: selectedInstance.name }) : t("Editing"))}
                              </h2>
                              {!isGlobalBrowser && selectedInstance && (
                                 <div className="flex phone:hidden items-center gap-2 bg-inset border border-line px-2.5 py-0.5 rounded-full shrink-0">
                                    <span className="relative flex h-2 w-2">
                                       {statuses[selectedInstance.id]?.is_ready && !statuses[selectedInstance.id]?.is_paused && (
                                          <span className="anim-ping-once absolute inline-flex h-full w-full rounded-full bg-ok-mark"></span>
                                       )}
                                       <span className={`relative inline-flex rounded-full h-2 w-2 ${statuses[selectedInstance.id]?.is_running ? (statuses[selectedInstance.id]?.is_paused ? 'bg-info-mark' : statuses[selectedInstance.id]?.is_ready ? 'bg-ok-mark' : 'bg-warn-mark anim-pulse-stepped') : 'bg-faint'}`}></span>
                                    </span>
                                    <span className="text-[11px] font-medium text-soft">
                                       {connectionLost ? t("Unknown") : !statuses[selectedInstance.id]?.is_running
                                          ? (statuses[selectedInstance.id]?.startup_status === "Stopping..." ? t("Stopping") : t("Offline"))
                                          : (statuses[selectedInstance.id]?.is_paused ? t("Sleeping") : statuses[selectedInstance.id]?.is_ready ? t("Online") : fromBackend(statuses[selectedInstance.id]?.startup_status || "Starting..."))}
                                    </span>
                                    {statuses[selectedInstance.id]?.is_ready && playerLists[selectedInstance.id]?.available && (
                                       <span className="text-[11px] font-mono text-faint border-l border-line pl-2 flex items-center gap-1" title={playerLists[selectedInstance.id].players.join(", ") || t("No players online")} data-testid="edit-player-count">
                                          <Users className="w-3 h-3" /> {playerLists[selectedInstance.id].online}/{playerLists[selectedInstance.id].max}
                                       </span>
                                    )}
                                 </div>
                              )}
                           </div>


                        </div>
                     </div>
                     <div className="flex items-center gap-2 shrink-0">
                        <HelpButton topic={editingBedrock ? `bedrock-${editTab}` : editingPumpkin && editTab === "version" ? "pumpkin" : editTab} className="p-1.5 hover:bg-hover-strong rounded-full text-muted" iconClassName="w-5 h-5" />
                        <button onClick={closeEditModal} className="p-1 hover:bg-hover-strong rounded-full text-muted hover:text-strong transition" title={t("Close")}>
                           <X className="w-6 h-6" />
                        </button>
                     </div>
                  </div>
                  )}

                  <div className="flex phone:flex-col flex-1 overflow-hidden">
                     {/* Left Sidebar Tabs */}
                     {!embeddedEditor && (
                     <div className="shrink-0 w-56 max-lg:w-48 phone:w-full bg-panel border-r phone:border-r-0 phone:border-b border-line p-4 max-lg:p-2 flex flex-col justify-between min-h-0">
                        {/* Tabs scroll on short windows so Save Changes below always stays visible */}
                        <div className="modal-nav flex flex-col gap-1.5 min-h-0 overflow-y-auto">
                           {/* All Files isn't about a server */}
                           {!isGlobalBrowser && (<>
                           {tabOpen(selectedId, "logs") && <button
                              onClick={() => setEditTab("logs")}
                              aria-current={editTab === "logs" ? "page" : undefined}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "logs" ? 'bg-accent text-on-solid shadow-lg' : 'text-muted hover:bg-hover hover:text-body'}`}
                           >
                              <Terminal className="w-4 h-4" />
                              {t("Console")}
                           </button>}
                           {tabOpen(selectedId, "version") && <button
                              onClick={() => setEditTab("version")}
                              aria-current={editTab === "version" ? "page" : undefined}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "version" ? 'bg-accent text-on-solid shadow-lg' : 'text-muted hover:bg-hover hover:text-body'}`}
                           >
                              <Database className="w-4 h-4" />
                              {t("Versions")}
                           </button>}
                           {!editingBedrock && tabOpen(selectedId, "loader") && (
                           <button
                              onClick={() => setEditTab("loader")}
                              aria-current={editTab === "loader" ? "page" : undefined}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "loader" ? 'bg-accent text-on-solid shadow-lg' : 'text-muted hover:bg-hover hover:text-body'}`}
                           >
                              <Cpu className="w-4 h-4" />
                              {t("Loaders")}
                           </button>
                           )}
                           </>)}
                           {(isGlobalBrowser || tabOpen(selectedId, "files")) && <button
                              onClick={() => {
                                 setEditTab("files");
                                 fetchFileList(isGlobalBrowser ? null : (selectedInstance?.id || null));
                              }}
                              aria-current={editTab === "files" ? "page" : undefined}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "files" ? 'bg-accent text-on-solid shadow-lg' : 'text-muted hover:bg-hover hover:text-body'}`}
                           >
                              <Folder className="w-4 h-4" />
                              {t("Files")}
                           </button>}
                           {!isGlobalBrowser && (<>
                           {tabOpen(selectedId, "world") && <button
                              onClick={() => setEditTab("world")}
                              aria-current={editTab === "world" ? "page" : undefined}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "world" ? 'bg-accent text-on-solid shadow-lg' : 'text-muted hover:bg-hover hover:text-body'}`}
                           >
                              <Globe className="w-4 h-4" />
                              {t("World")}
                           </button>}
                           {tabOpen(selectedId, "properties") && <button
                              onClick={() => setEditTab("properties")}
                              aria-current={editTab === "properties" ? "page" : undefined}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "properties" ? 'bg-accent text-on-solid shadow-lg' : 'text-muted hover:bg-hover hover:text-body'}`}
                           >
                              <Settings className="w-4 h-4" />
                              {t("Server Settings")}
                           </button>}
                           {tabOpen(selectedId, "backups") && <button
                              onClick={() => setEditTab("backups")}
                              aria-current={editTab === "backups" ? "page" : undefined}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "backups" ? 'bg-accent text-on-solid shadow-lg' : 'text-muted hover:bg-hover hover:text-body'}`}
                           >
                              <Archive className="w-4 h-4" />
                              {t("Backups")}
                           </button>}
                           {tabOpen(selectedId, "schedules") && <button
                              onClick={() => setEditTab("schedules")}
                              aria-current={editTab === "schedules" ? "page" : undefined}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "schedules" ? 'bg-accent text-on-solid shadow-lg' : 'text-muted hover:bg-hover hover:text-body'}`}
                           >
                              <CalendarClock className="w-4 h-4" />
                              {t("Schedules")}
                           </button>}
                           {tabOpen(selectedId, "notifications") && <button
                              onClick={() => setEditTab("notifications")}
                              aria-current={editTab === "notifications" ? "page" : undefined}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "notifications" ? 'bg-accent text-on-solid shadow-lg' : 'text-muted hover:bg-hover hover:text-body'}`}
                           >
                              <BellRing className="w-4 h-4" />
                              {t("Notifications")}
                           </button>}
                           {tabOpen(selectedId, "mods") && <button
                              onClick={() => setEditTab("mods")}
                              aria-current={editTab === "mods" ? "page" : undefined}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "mods" ? 'bg-accent text-on-solid shadow-lg' : 'text-muted hover:bg-hover hover:text-body'}`}
                           >
                              <Box className="w-4 h-4" />
                              {editingBedrock ? t("Add-ons") : modText("Mods")}
                           </button>}
                           {!!config.environment?.["MODRINTH_MODPACK"] && tabOpen(selectedId, "modpack") && (
                           <button
                              onClick={() => setEditTab("modpack")}
                              aria-current={editTab === "modpack" ? "page" : undefined}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "modpack" ? 'bg-accent text-on-solid shadow-lg' : 'text-muted hover:bg-hover hover:text-body'}`}
                           >
                              <Package className="w-4 h-4" />
                              {t("Modpack")}
                           </button>
                           )}
                           {tabOpen(selectedId, "resource-pack") && <button
                              onClick={() => setEditTab("resource-pack")}
                              aria-current={editTab === "resource-pack" ? "page" : undefined}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "resource-pack" ? 'bg-accent text-on-solid shadow-lg' : 'text-muted hover:bg-hover hover:text-body'}`}
                           >
                              <Layers className="w-4 h-4" />
                              {t("Resource Packs")}
                           </button>}
                           {tabOpen(selectedId, "config") && <button
                              onClick={() => setEditTab("config")}
                              aria-current={editTab === "config" ? "page" : undefined}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "config" ? 'bg-accent text-on-solid shadow-lg' : 'text-muted hover:bg-hover hover:text-body'}`}
                           >
                              <Settings className="w-4 h-4" />
                              {t("Configuration")}
                           </button>}
                           {tabOpen(selectedId, "users") && <button
                              onClick={() => {
                                 if (editTab === "users") fetchInstanceUsers(selectedInstance?.id || "");
                                 setEditTab("users");
                                 if (!editingBedrock) banList.refresh();
                              }}
                              aria-current={editTab === "users" ? "page" : undefined}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "users" ? 'bg-accent text-on-solid shadow-lg' : 'text-muted hover:bg-hover hover:text-body'}`}
                           >
                              <Users className="w-4 h-4" />
                              {t("User Management")}
                           </button>}
                           {tabOpen(selectedId, "notes") && <button
                              onClick={() => setEditTab("notes")}
                              aria-current={editTab === "notes" ? "page" : undefined}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded text-left font-medium transition-all ${editTab === "notes" ? 'bg-accent text-on-solid shadow-lg' : 'text-muted hover:bg-hover hover:text-body'}`}
                           >
                              <NotebookPen className="w-4 h-4" />
                              {t("Notes")}
                           </button>}
                           </>)}
                        </div>

                        <div className={`mt-auto pt-4 phone:pt-2 flex flex-col gap-2 shrink-0 ${configChanged ? "" : "phone:hidden"}`}>
                           {!isGlobalBrowser && configChanged && (
                              <div className="text-[11px] text-warn font-bold mb-1 flex items-center gap-1">
                                 <AlertCircle className="w-3 h-3" /> {t("Unsaved Changes")}
                              </div>
                           )}
                           {!isGlobalBrowser && <ServerPropertyErrorSummary errors={editPropertyErrors} className="mb-1" />}
                           {!isGlobalBrowser && can(selectedId, "configure") && (
                              <button
                                 onClick={handleSaveConfig}
                                 disabled={isSaving || editPropertiesInvalid || !configChanged}
                                 className={`w-full flex items-center justify-center gap-2 font-bold py-2 rounded shadow-lg transition-all ${editPropertiesInvalid || !configChanged
                                       ? 'bg-control text-faint cursor-not-allowed opacity-50'
                                       : 'bg-accent hover:bg-accent-hover text-on-solid'
                                    }`}
                              >
                                 {isSaving ? <RefreshCw className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
                                 {t("Save Changes")}
                              </button>
                           )}
                        </div>
                     </div>
                     )}

                     {/* Main Area */}
                     <div className="flex-1 bg-inset flex flex-col min-w-0 overflow-hidden">
                        {needsConfig && !configLoaded && (
                           <div className="h-full flex flex-col items-center justify-center gap-3 p-4 md:p-8 text-center text-muted" role="status">
                              {configError ? (
                                 <>
                                    <AlertCircle className="w-6 h-6 text-danger" />
                                    <p>{t("Couldn't load this server's settings: {configError}", { configError })}</p>
                                    <button onClick={() => selectedId && fetchConfig(selectedId)} className="px-4 py-2 rounded bg-control hover:bg-hover-strong text-body text-sm font-bold">{t("Try again")}</button>
                                 </>
                              ) : (
                                 <>
                                    <RefreshCw className="w-6 h-6 animate-spin" />
                                    <p>{t("Loading this server's settings...")}</p>
                                 </>
                              )}
                           </div>
                        )}

                        {editTab === "logs" && logView === "crash" && selectedInstance && (
                           <CrashReportPanel key={selectedInstance.id} instanceId={selectedInstance.id} onBack={() => setLogView("console")} showToast={toastFor(selectedInstance.id)} showAlert={showAlert} showConfirm={showConfirm} />
                        )}

                        {editTab === "logs" && logView === "console" && (
                           // Scrolls when the window is too short for a readable log
                           <div className="flex flex-col h-full bg-inset overflow-y-auto [&>*]:shrink-0">
                              {/* Header with Title, Checkboxes, and Actions */}
                              <div className="flex flex-wrap justify-between items-center gap-3 px-5 phone:px-3 py-3 phone:py-2 phone:gap-2 border-b border-line-soft bg-surface">
                                 <div className="flex flex-wrap items-center gap-5 phone:gap-x-3 phone:gap-y-2">
                                    <div className="flex items-center gap-2">
                                       <Terminal className="w-5 h-5 text-accent-text" />
                                       <span className="text-base font-bold text-strong">{t("Console")}</span>
                                       <button
                                          type="button"
                                          onClick={() => setLogView("crash")}
                                          className="ml-2 flex items-center gap-1.5 px-2 py-1 rounded border border-line text-xs text-muted hover:text-strong hover:bg-hover transition-colors"
                                       >
                                          <Skull className="w-3.5 h-3.5" /> {t("Crash Report")}
                                       </button>
                                    </div>
                                    <div className="flex items-center gap-4 text-xs select-none">
                                       <label className="flex items-center gap-1.5 cursor-pointer text-soft hover:text-strong transition-colors">
                                          <input
                                             type="checkbox"
                                             checked={logWrapLines}
                                             onChange={(e) => setLogWrapLines(e.target.checked)}
                                             className="w-4 h-4 rounded border-line bg-inset text-accent-text accent-accent-line cursor-pointer"
                                          />
                                          <span>{t("Wrap lines")}</span>
                                       </label>
                                       <label className="flex items-center gap-1.5 cursor-pointer text-soft hover:text-strong transition-colors">
                                          <input
                                             type="checkbox"
                                             checked={logColorLines}
                                             onChange={(e) => setLogColorLines(e.target.checked)}
                                             className="w-4 h-4 rounded border-line bg-inset text-accent-text accent-accent-line cursor-pointer"
                                          />
                                          <span>{t("Color lines")}</span>
                                       </label>
                                    </div>
                                 </div>

                                 <div className="flex flex-wrap items-center gap-2.5">
                                    <div className="flex bg-sunken border border-line p-0.5 rounded">
                                       <button
                                          onClick={() => setIsVerbose(false)}
                                          className={`px-2.5 py-1 rounded text-[11px] font-medium transition-all ${!isVerbose ? 'bg-accent text-on-solid shadow-sm' : 'text-muted hover:text-body'}`}
                                       >
                                          {t("Simplified")}
                                       </button>
                                       <button
                                          onClick={() => setIsVerbose(true)}
                                          className={`px-2.5 py-1 rounded text-[11px] font-medium transition-all ${isVerbose ? 'bg-accent text-on-solid shadow-sm' : 'text-muted hover:text-body'}`}
                                       >
                                          {t("Verbose")}
                                       </button>
                                    </div>
                                    <button
                                       onClick={handleCopyLogs}
                                       className="flex items-center gap-1.5 px-3 py-1.5 bg-raised hover:bg-hover-strong text-body hover:text-strong border border-line rounded text-xs font-medium transition-colors cursor-pointer"
                                       title={t("Copy log output to clipboard")}
                                    >
                                       {logCopied ? <Check className="w-3.5 h-3.5 text-ok" /> : <Copy className="w-3.5 h-3.5" />}
                                       <span className="phone:sr-only">{logCopied ? t("Copied") : t("Copy")}</span>
                                    </button>
                                    <button
                                       onClick={handleClearLogs}
                                       className="flex items-center gap-1.5 px-3 py-1.5 bg-raised hover:bg-hover-strong text-body hover:text-strong border border-line rounded text-xs font-medium transition-colors cursor-pointer"
                                       title={t("Clear console view")}
                                    >
                                       <Trash2 className="w-3.5 h-3.5" />
                                       <span className="phone:sr-only">{t("Clear")}</span>
                                    </button>
                                    <button
                                       onClick={() => {
                                          // Reconnects to the live output, which resends everything since the server started
                                          setFollowLatest(true);
                                          setConsoleStreamKey(k => k + 1);
                                       }}
                                       className="flex items-center gap-1.5 px-3 py-1.5 bg-raised hover:bg-hover-strong text-body hover:text-strong border border-line rounded text-xs font-medium transition-colors cursor-pointer"
                                       title={t("Reconnect to the server's live output")}
                                    >
                                       <RefreshCw className={`w-3.5 h-3.5 ${isLogsLoading ? 'animate-spin text-accent-text' : ''}`} />
                                       <span className="phone:sr-only">{t("Refresh")}</span>
                                    </button>
                                 </div>
                              </div>

                              <div className="phone:hidden"><ConsoleLogo /></div>

                              {/* Console Log Pre View */}
                              <div className="relative flex-1 min-h-40 flex flex-col">
                              <pre
                                 ref={scrollRef}
                                 data-testid="console-output"
                                 // Scrolling up stops following new output; back at the bottom, it follows again
                                 onScroll={(e) => setFollowLatest(isScrolledToBottom(e.currentTarget))}
                                 className={`flex-1 min-h-0 bg-console p-4 overflow-auto text-xs font-mono selection:bg-accent-line/40 shadow-inner scrollbar-custom ${
                                    logWrapLines ? 'whitespace-pre-wrap break-words' : 'whitespace-pre overflow-x-auto'
                                 }`}
                              >
                                 {displayLogLines.length === 0 ? (
                                    <span className="text-faint italic">
                                       {logs ? t("No logs match current filter.") : (isLogsLoading ? t("Connecting...") : t("Waiting for output..."))}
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

                                       let lineStyle = "text-soft";
                                       let containerStyle = "";

                                       if (logColorLines) {
                                          if (isCommand) {
                                             lineStyle = "text-ok font-semibold";
                                             containerStyle = "bg-ok/20 border border-ok/40 px-1.5 py-0.5 rounded my-0.5";
                                          } else if (isError) {
                                             lineStyle = "text-danger font-semibold";
                                             containerStyle = "bg-danger/20 border border-danger/40 px-1.5 py-0.5 rounded my-0.5";
                                          } else if (isWarn) {
                                             lineStyle = "text-warn";
                                             containerStyle = "bg-warn/20 border border-warn/40 px-1.5 py-0.5 rounded my-0.5";
                                          } else if (isPlayer) {
                                             lineStyle = "text-teal font-medium";
                                          } else if (isLauncherMeta) {
                                             lineStyle = "text-violet font-medium";
                                          } else if (isInfo) {
                                             lineStyle = "text-info";
                                          }
                                       }

                                       let matchHighlight = "";
                                       if (isCurrentMatch) {
                                          matchHighlight = " ring-2 ring-warn bg-warn/20";
                                       } else if (isMatch) {
                                          matchHighlight = " bg-warn/10";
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
                                                            ? 'bg-warn-solid text-on-solid font-bold ring-1 ring-warn'
                                                            : 'bg-control-strong text-strong font-semibold'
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
                                    className="absolute bottom-4 left-1/2 -translate-x-1/2 flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-accent hover:bg-accent-hover text-on-solid text-xs font-bold shadow-lg"
                                 >
                                    <ArrowDown className="w-3.5 h-3.5" /> {t("Jump to latest")}
                                 </button>
                              )}
                              </div>

                              {/* Search and Find Row */}
                              <div className="flex items-center gap-2 bg-panel border-t border-line-soft px-4 py-2.5">
                                 <div className="relative flex-1">
                                    <Search className="w-4 h-4 absolute left-3 top-1/2 -translate-y-1/2 text-faint" />
                                    <input
                                       type="text"
                                       placeholder={t("Search")}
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
                                       className="w-full bg-sunken border border-line pl-9 pr-24 py-1.5 rounded text-xs text-body placeholder-faint focus:outline-none focus:border-accent-line"
                                    />
                                    {logSearchQuery.trim() && (
                                       <span className="absolute right-3 top-1/2 -translate-y-1/2 text-[11px] text-muted font-mono select-none">
                                          {matchingLineIndices.length > 0
                                             ? t("{currentMatchIndex} of {n}", { currentMatchIndex: currentMatchIndex + 1, n: matchingLineIndices.length })
                                             : t("No match")}
                                       </span>
                                    )}
                                 </div>
                                 <button
                                    onClick={handleFindNext}
                                    disabled={matchingLineIndices.length === 0}
                                    className="px-4 py-1.5 bg-raised hover:bg-hover-strong disabled:opacity-40 disabled:hover:bg-hover-soft text-body hover:text-strong border border-line rounded text-xs font-medium transition-colors select-none cursor-pointer"
                                 >
                                    {t("Find")}
                                 </button>
                              </div>

                              {/* Command Input Row: off until the server takes commands (RCON up) */}
                              <div className="flex items-center bg-inset p-3 gap-3 border-t border-line-soft">
                                 {!commandsAccepted && (
                                    <span className="text-xs font-medium text-warn whitespace-nowrap" role="note" data-testid="command-unavailable">
                                       {connectionLost ? t("No connection") : !selectedStatus?.is_running ? t("Server offline") : serverStopping ? t("Server stopping") : t("Server starting")}
                                    </span>
                                 )}
                                 <input
                                    type="text"
                                    aria-label={t("Console command")}
                                    placeholder={commandsAccepted ? t("Type a command (whitelist, op, kick...)") : connectionLost ? t("Commands open once Isopod is back") : (selectedStatus?.is_running ? t("Commands open once the server is up") : t("Start the server to send commands"))}
                                    className="flex-1 min-w-0 bg-sunken border border-line px-3 py-2 rounded text-ok font-mono text-sm focus:outline-none focus:border-accent-line"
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
                                    className="px-4 py-2 bg-raised hover:bg-hover-strong disabled:opacity-50 disabled:cursor-not-allowed rounded text-xs font-bold text-soft hover:text-strong transition-colors flex items-center gap-2 border border-line cursor-pointer"
                                 >
                                    {isExecuting ? <RefreshCw className="w-3.5 h-3.5 animate-spin text-accent-text" /> : <Terminal className="w-3.5 h-3.5" />}
                                    {t("Send")}
                                 </button>
                              </div>
                           </div>
                        )}

                        {editTab === "users" && (
                           <div className="flex flex-col h-full p-4 md:p-8 overflow-auto scrollbar-custom text-body">
                              <div className="max-w-4xl w-full mx-auto space-y-6">
                                 {/* Header with Whitelist Toggle */}
                                 <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-2 border-b border-line-soft">
                                    <div className="flex items-center gap-3">
                                       <div className="p-2.5 rounded-xl bg-accent-line/10 border border-accent-line/30 text-accent-text">
                                          <Users className="w-6 h-6" />
                                       </div>
                                       <div>
                                          <h3 className="text-xl font-bold tracking-tight">{t("User Management")}</h3>
                                          <p className="text-xs text-muted">{editingBedrock ? t("Manage the allowlist and operators by Xbox gamertag.") : t("Manage player access, whitelist gating, and operator permissions.")}</p>
                                       </div>
                                    </div>

                                    {/* Whitelist (On/Off) Toggle Switch */}
                                    <div className="flex items-center gap-3 bg-surface border border-line px-4 py-2.5 rounded-xl shadow-lg">
                                       <div className="flex items-center gap-2">
                                          <Shield className={`w-4 h-4 transition-colors ${usersWhitelistOn ? 'text-warn' : 'text-faint'}`} />
                                          <div className="flex flex-col">
                                             <span className="text-xs font-bold text-body uppercase tracking-wider">{editingBedrock ? t("Allowlist") : t("Whitelist")}</span>
                                             <span className="text-[11px] text-faint font-medium">{t("Access Restriction")}</span>
                                          </div>
                                       </div>
                                       <Switch label={editingBedrock ? t("Allowlist") : t("Whitelist")} checked={usersWhitelistOn} onChange={setUsersWhitelistOn} color="bg-warn-solid" />
                                       <span className={`px-2.5 py-0.5 rounded text-[11px] font-bold border transition-all ${usersWhitelistOn
                                             ? 'bg-warn/20 border-warn/50 text-warn'
                                             : 'bg-control border-line-strong text-faint'
                                          }`}>
                                          {usersWhitelistOn ? t("ON") : t("OFF")}
                                       </span>
                                    </div>
                                 </div>

                                 {/* Live Permission Synchronization Status Banner (#224) */}
                                 {userPermissionSync && (userPermissionSync.status === "pending_retry" || userPermissionSync.status === "restart_required") && (
                                    <div
                                       role="alert"
                                       className={`flex flex-col gap-2.5 p-4 rounded-xl border text-xs ${
                                          userPermissionSync.status === "pending_retry"
                                             ? "bg-danger/10 border-danger/40 text-danger"
                                             : "bg-warn/10 border-warn/40 text-warn"
                                       }`}
                                    >
                                       <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                                          <div className="flex items-start gap-2.5">
                                             <AlertTriangle className={`w-4 h-4 shrink-0 mt-0.5 ${userPermissionSync.status === "pending_retry" ? "text-danger" : "text-warn"}`} />
                                             <div className="space-y-1">
                                                <div className="font-bold">
                                                   {userPermissionSync.status === "pending_retry"
                                                      ? t("Saved to disk — live permission sync failed")
                                                      : t("Saved to disk — restart required")}
                                                </div>
                                                <p className="text-soft">{userPermissionSync.summary}</p>
                                             </div>
                                          </div>
                                          {userPermissionSync.retry_recommended && selectedInstance && (
                                             <button
                                                type="button"
                                                disabled={isUsersSyncRetrying}
                                                onClick={() => retryInstanceUserSync(selectedInstance.id)}
                                                className="shrink-0 flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-danger/10 hover:bg-danger/20 border border-danger/50 text-danger font-bold text-xs transition-all disabled:opacity-50"
                                             >
                                                <RefreshCw className={`w-3.5 h-3.5 ${isUsersSyncRetrying ? "animate-spin" : ""}`} />
                                                {t("Retry Live Sync")}
                                             </button>
                                          )}
                                       </div>
                                       {userPermissionSync.failed_commands && userPermissionSync.failed_commands.length > 0 && (
                                          <ul className="pl-6 space-y-1 text-[11px] font-mono text-danger list-disc">
                                             {userPermissionSync.failed_commands.map((f, i) => (
                                                <li key={`${f.command}-${i}`}>
                                                   <span>{f.command}</span>: <span className="font-sans text-soft">{f.error}</span>
                                                </li>
                                             ))}
                                          </ul>
                                       )}
                                    </div>
                                 )}

                                 {/* State Notification Banner */}
                                 {usersWhitelistOn ? (
                                    <div className="flex items-center gap-3 p-3.5 bg-warn/10 border border-warn/30 rounded-xl text-xs text-warn">
                                       <Shield className="w-4 h-4 text-warn shrink-0" />
                                       <div>
                                          {editingBedrock
                                             ? <>{rich("<0>Allowlist On:</0> Only allowlisted, active players below can join this server.", [<span className="font-bold" />])}</>
                                             : <>{rich("<0>Whitelist Gating Active:</0> Only explicitly whitelisted and active players listed below are permitted to join this server.", [<span className="font-bold" />])}</>}
                                       </div>
                                    </div>
                                 ) : (
                                    <div className="flex items-center gap-3 p-3.5 bg-surface border border-line rounded-xl text-xs text-muted">
                                       <Users className="w-4 h-4 text-faint shrink-0" />
                                       <div>
                                          {editingBedrock
                                             ? <>{rich("<0>Allowlist Off:</0> Anyone can join. The players below are kept for when you turn the allowlist on.", [<span className="font-bold text-soft" />])}</>
                                             : <>{rich("<0>Standard Access Active:</0> Whitelist gating is disabled. Standard user access rules apply without whitelist gating.", [<span className="font-bold text-soft" />])}</>}
                                       </div>
                                    </div>
                                 )}

                                 {/* Add Player Section (Fully functional regardless of whitelist state) */}
                                 <div className="bg-surface border border-line rounded-xl shadow-xl relative z-20">
                                    <div className="px-4 py-3 bg-raised border-b border-line flex justify-between items-center  rounded-t-xl">
                                       <span className="text-xs font-bold text-body uppercase tracking-wider">{t("Add Player")}</span>
                                    </div>
                                    <div className="p-5 space-y-4">
                                       <div className="flex gap-2">
                                          <div className="relative flex-1 group">
                                             <div className="absolute left-3 top-1/2 -translate-y-1/2 w-6 h-6 rounded bg-inset border border-line flex items-center justify-center overflow-hidden">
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
                                                   <Users className="w-3 h-3 text-faint" />
                                                )}
                                             </div>
                                             <input aria-label={t("Player to add")}
                                                type="text"
                                                value={userSearchText}
                                                onFocus={() => setIsUserSearchFocused(true)}
                                                onBlur={() => setTimeout(() => setIsUserSearchFocused(false), 200)}
                                                onChange={(e) => setUserSearchText(e.target.value)}
                                                onKeyDown={(e) => {
                                                   if (e.key === 'Tab' && !e.shiftKey && userSearchSuggestions.length > 0 && userSearchText !== userSearchSuggestions[0].name) {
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
                                                placeholder={editingBedrock ? t("Xbox gamertag...") : t("Minecraft Gamertag...")}
                                                className="w-full bg-inset border border-line pl-12 pr-4 py-3 rounded-lg focus:outline-none focus:border-accent-line/60 text-sm placeholder:text-faint transition-all font-medium text-body"
                                             />
                                             {isUserSearchVerifying && (
                                                <div className="absolute right-3 top-1/2 -translate-y-1/2">
                                                   <RefreshCw className="w-3.5 h-3.5 animate-spin text-faint" />
                                                </div>
                                             )}
                                             {userSearchPreview && (
                                                <div className="absolute right-3 top-1/2 -translate-y-1/2 text-[11px] font-bold text-accent-text bg-accent-line/10 px-2 py-0.5 rounded border border-accent-line/30">
                                                   {t("FOUND")}
                                                </div>
                                             )}

                                             {/* Autocomplete Dropdown (2-3 gamertags) */}
                                             {isUserSearchFocused && userSearchText.trim().length >= 1 && userSearchSuggestions.length > 0 && (
                                                <div className="absolute top-full left-0 right-0 mt-2 bg-inset border-2 border-accent-line/70 rounded-xl shadow-[0_16px_45px_rgba(0,0,0,0.95)] z-50 overflow-hidden animate-in fade-in slide-in-from-top-1 duration-150">
                                                   <div className="px-4 py-2.5 bg-surface border-b border-line flex justify-between items-center text-[11px] font-bold text-soft uppercase tracking-wider">
                                                      <span className="flex items-center gap-1.5 text-accent-text">
                                                         <Users className="w-3.5 h-3.5" />
                                                         {t("Suggested Gamertags ({n})", { n: userSearchSuggestions.length })}
                                                      </span>
                                                      <span className="text-faint font-normal">{t("Click or Tab to autocomplete")}</span>
                                                   </div>
                                                   <div className="divide-y divide-line-soft">
                                                      {userSearchSuggestions.map((sug: { name: string; uuid?: string }) => (
                                                         <div
                                                            key={sug.name}
                                                            onMouseDown={(e) => {
                                                               e.preventDefault();
                                                               setUserSearchText(sug.name);
                                                               setUserSearchPreview({ name: sug.name, uuid: sug.uuid || "" });
                                                               setIsUserSearchFocused(false);
                                                            }}
                                                            className="flex items-center gap-3.5 px-4 py-3 hover:bg-hover-soft cursor-pointer transition-colors group"
                                                         >
                                                            <img
                                                               src={playerAvatarUrl(sug.uuid || sug.name, 32)}
                                                               alt=""
                                                               className="w-7 h-7 rounded-md border border-line-strong shadow-sm shrink-0 bg-sunken"
                                                               onError={(e) => {
                                                                  showFallbackAvatar(e.currentTarget, sug.name, 32);
                                                               }}
                                                            />
                                                            <div className="flex flex-col min-w-0">
                                                               <span className="text-sm font-bold text-body group-hover:text-strong truncate">
                                                                  {sug.name}
                                                               </span>
                                                               {sug.uuid && <span className="text-[11px] font-mono text-faint truncate">{sug.uuid}</span>}
                                                            </div>
                                                            <div className="ml-auto flex items-center">
                                                               <span className="text-[11px] font-bold text-accent-text bg-accent-line/15 px-2.5 py-1 rounded-md border border-accent-line/30 group-hover:bg-accent group-hover:text-on-solid transition-all shadow-sm">
                                                                  {t("Autocomplete")}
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
                                             className="px-6 py-2 bg-accent hover:bg-accent-hover rounded-lg text-sm font-bold transition-all text-on-solid shadow-md shadow-accent-line/15"
                                          >
                                             {t("Add Player")}
                                          </button>
                                       </div>
                                       {userSearchProblem && <p role="status" className="text-xs text-warn text-warn">{lookupMessage(userSearchProblem)}</p>}
                                    </div>
                                 </div>

                                 {/* Players List Table */}
                                 <div className="bg-surface border border-line rounded-xl overflow-hidden shadow-xl">
                                    <div className="px-4 py-3 bg-raised border-b border-line flex justify-between items-center ">
                                       <span className="text-xs font-bold text-body uppercase tracking-wider">{t("Managed Players ({n})", { n: instanceUsers.length })}</span>
                                    </div>

                                    {isUsersLoading ? (
                                       <div className="flex flex-col items-center justify-center py-12 gap-3">
                                          <RefreshCw className="w-8 h-8 text-accent-text animate-spin" />
                                          <span className="text-xs text-faint">{t("Loading user lists...")}</span>
                                       </div>
                                    ) : instanceUsers.length === 0 ? (
                                       <div className="flex flex-col items-center justify-center py-12 text-faint text-sm gap-2">
                                          <Users className="w-8 h-8 opacity-20" />
                                          <span className="italic">{t("No players configured on this server.")}</span>
                                       </div>
                                    ) : (
                                       <div className="overflow-x-auto">
                                          <table className="w-full text-left border-collapse text-xs">
                                             <thead>
                                                <tr className="border-b border-line-soft text-[11px] font-bold text-faint uppercase tracking-wider">
                                                   <th className="px-5 py-3.5">{t("Player")}</th>
                                                   <th className="px-5 py-3.5">{t("Account Status")}</th>
                                                   <th className="px-5 py-3.5">{editingBedrock ? t("Allowlist") : t("Whitelist")}</th>
                                                   <th className="px-5 py-3.5">{editingBedrock ? t("Permission") : t("Operator (OP) Level")}</th>
                                                   <th className="px-5 py-3.5 text-right">{t("Actions")}</th>
                                                </tr>
                                             </thead>
                                             <tbody className="divide-y divide-line-soft">
                                                {instanceUsers.map((user, idx) => (
                                                   <tr key={user.name} className={`hover:bg-hover-soft transition-colors ${user.active === false ? 'bg-sunken text-faint' : ''}`}>
                                                      <td className="px-5 py-3 flex items-center gap-3">
                                                         {editingBedrock ? (
                                                            // A gamertag isn't a Java account, so there's no skin to show
                                                            <div className="w-7 h-7 rounded bg-sunken border border-line flex items-center justify-center">
                                                               <Users className="w-3.5 h-3.5 text-faint" />
                                                            </div>
                                                         ) : (
                                                            <img
                                                               src={playerAvatarUrl(user.uuid || user.name, 32)}
                                                               alt=""
                                                               className="w-7 h-7 rounded bg-sunken border border-line"
                                                               onError={(e) => {
                                                                  showFallbackAvatar(e.currentTarget, user.name, 32);
                                                               }}
                                                            />
                                                         )}
                                                         <div className="flex flex-col min-w-0">
                                                            <span className="flex items-center gap-2 min-w-0">
                                                               <span className={`text-sm font-bold truncate max-w-[14rem] ${user.active === false ? 'text-faint line-through' : 'text-body'}`} title={user.name}>{user.name}</span>
                                                               {selectedInstance && <OnlineBadge list={playerLists[selectedInstance.id]} name={user.name} />}
                                                               <BannedBadge banned={banList.isBanned(user.name)} />
                                                            </span>
                                                            {editingBedrock
                                                               ? user.xuid && <span className="text-[11px] font-mono text-faint">{t("XUID {xuid}", { xuid: user.xuid })}</span>
                                                               : user.uuid && <span className="text-[11px] font-mono text-faint">{user.uuid}</span>}
                                                         </div>
                                                      </td>
                                                      <td className="px-5 py-3">
                                                         <button
                                                            type="button"
                                                            onClick={() => {
                                                               setInstanceUsers(prev => prev.map((u, i) => i === idx ? { ...u, active: u.active === false ? true : false } : u));
                                                            }}
                                                            className={`px-3 py-1 rounded text-[11px] font-bold transition-all border ${user.active !== false
                                                                  ? 'bg-ok/10 border-ok/40 text-ok hover:bg-ok/20'
                                                                  : 'bg-danger/10 border-danger/40 text-danger hover:bg-danger/20'
                                                               }`}
                                                            title={user.active !== false ? t("Click to deactivate player access") : t("Click to activate player access")}
                                                         >
                                                            {user.active !== false ? t("ACTIVE") : t("DEACTIVATED")}
                                                         </button>
                                                      </td>
                                                      <td className="px-5 py-3">
                                                         <button
                                                            type="button"
                                                            onClick={() => {
                                                               setInstanceUsers(prev => prev.map((u, i) => i === idx ? { ...u, whitelisted: !u.whitelisted } : u));
                                                            }}
                                                            className={`px-3 py-1 rounded text-[11px] font-bold transition-all border ${user.whitelisted
                                                                  ? 'bg-warn/10 border-warn/50 text-warn hover:bg-warn/20'
                                                                  : 'bg-control border-line-strong text-faint hover:bg-hover-strong hover:text-soft'
                                                               }`}
                                                            title={editingBedrock ? t("Toggle whether the player is on the allowlist") : t("Toggle player whitelist eligibility")}
                                                         >
                                                            {editingBedrock
                                                               ? (user.whitelisted ? t("ALLOWLISTED") : t("NOT ALLOWLISTED"))
                                                               : (user.whitelisted ? t("WHITELISTED") : t("NOT WHITELISTED"))}
                                                         </button>
                                                      </td>
                                                      <td className="px-5 py-3">
                                                         <select
                                                            value={user.is_op ? (editingBedrock ? 4 : user.level) : 0}
                                                            aria-label={t("Permission for {name}", { name: user.name })}
                                                            onChange={(e) => {
                                                               const val = parseInt(e.target.value);
                                                               setInstanceUsers(prev => prev.map((u, i) => i === idx ? {
                                                                  ...u,
                                                                  is_op: val > 0,
                                                                  level: val
                                                               } : u));
                                                            }}
                                                            className="w-44 bg-sunken border border-line p-1.5 rounded text-xs text-soft focus:outline-none focus:border-accent-line/40"
                                                         >
                                                            {editingBedrock ? (<>
                                                               {/* Bedrock has no operator levels */}
                                                               <option value={0}>{t("Member")}</option>
                                                               <option value={4}>{t("Operator")}</option>
                                                            </>) : (<>
                                                               <option value={0}>{t("Standard Player (No OP)")}</option>
                                                               <option value={1}>{t("Level 1: Bypass Spawn Protection")}</option>
                                                               <option value={2}>{t("Level 2: Cheat Commands / Command Blocks")}</option>
                                                               <option value={3}>{t("Level 3: Kick, Ban, Promote")}</option>
                                                               <option value={4}>{t("Level 4: Full Operator")}</option>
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
                                                            className="p-1.5 bg-danger/10 hover:bg-danger/20 text-danger rounded border border-danger/20 transition-all"
                                                            title={t("Remove player")}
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
                                    <div role="note" className="flex flex-col gap-1.5 p-3.5 bg-surface border border-line rounded-xl text-xs text-muted">
                                       <span>{t(BEDROCK_OPS_NOTE)}</span>
                                       <span>{t(BEDROCK_NO_BAN_NOTE)}</span>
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
                                 <div className="flex flex-wrap justify-end gap-3 pt-4 border-t border-line">
                                    <button
                                       type="button"
                                       onClick={() => fetchInstanceUsers(selectedInstance?.id || "")}
                                       className="px-5 py-2.5 rounded-lg text-muted hover:bg-hover hover:text-strong font-bold transition-all text-xs"
                                    >
                                       {t("Discard Changes")}
                                    </button>
                                    <button
                                       type="button"
                                       onClick={() => saveInstanceUsers(selectedInstance?.id || "")}
                                       disabled={isUsersSaving || !usersLoaded}
                                       className="px-6 disabled:opacity-50 disabled:cursor-not-allowed py-2.5 bg-accent hover:bg-accent-hover text-on-solid rounded-lg font-bold text-xs shadow-md shadow-accent-line/15 transition-all flex items-center gap-2"
                                    >
                                       {isUsersSaving ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
                                       {t("Save User Configuration")}
                                    </button>
                                 </div>

                              </div>
                           </div>
                        )}

                        {shownTab === "version" && (
                           <div className="flex flex-col h-full p-4 md:p-8 max-w-2xl mx-auto w-full">
                              <div className="flex flex-col gap-6">
                                 <div>
                                    <h3 className="text-xl font-bold mb-2 flex items-center gap-2">
                                       <Database className="text-accent-text" /> {t("Minecraft Version")}
                                    </h3>
                                    <p className="text-muted text-sm mb-6">
                                       {editingBedrock
                                          ? t("Choose which Bedrock Dedicated Server release to run, or type an exact version like 1.21.50.07 to pin it.")
                                          : editingPumpkin ? t("Choose which Pumpkin release to run. Each one is for one Minecraft version.")
                                          : t("Select the base version of Minecraft for this instance. This will pull the appropriate server JAR.")}
                                    </p>
                                 </div>

                                 <div className="space-y-4">
                                    <label className="block text-sm font-medium text-soft">{t("Current Version")}</label>
                                    <div className="flex gap-2">
                                       <input
                                          type="text"
                                          className="flex-1 bg-sunken border border-line p-3 rounded focus:outline-none focus:border-accent-line text-body font-mono"
                                          value={config.environment["VERSION"] || "latest"}
                                          onChange={(e) => setConfig(prev => ({
                                             ...prev,
                                             environment: { ...prev.environment, VERSION: e.target.value }
                                          }))}
                                          placeholder={t("latest")}
                                       />
                                    </div>

                                    {editingBedrock ? (
                                       <BedrockVersionOptions
                                          value={config.environment["VERSION"] || "LATEST"}
                                          onChange={(v) => setConfig(prev => ({ ...prev, environment: { ...prev.environment, VERSION: v } }))}
                                       />
                                    ) : editingPumpkin ? (
                                       <>
                                          <PumpkinVersionOptions
                                             value={config.environment["VERSION"] || "latest"}
                                             onChange={(v) => setConfig(prev => ({ ...prev, environment: { ...prev.environment, VERSION: v } }))}
                                          />
                                          <PumpkinNote />
                                       </>
                                    ) : (<>
                                    <div className="bg-surface border border-line rounded-lg overflow-hidden h-72 flex flex-col">
                                       <div className="p-3 bg-raised border-b border-line flex justify-between items-center">
                                          <span className="text-xs font-bold text-muted uppercase tracking-widest">{t("Available Versions")}</span>
                                          <div className="text-[11px] bg-ok/10 text-ok px-2 py-0.5 rounded border border-ok/20">{t("Official Manifest")}</div>
                                       </div>
                                       <Choices label={t("Minecraft version")} className="overflow-auto flex-1">
                                          {mcVersions.length === 0 && versionsError && !isVersionsLoading ? (
                                             <VersionsError message={versionsError} retry={fetchMcVersions} />
                                          ) : mcVersions.length === 0 ? (
                                             <div className="p-4 md:p-8 text-center text-faint italic">{t("Loading versions...")}</div>
                                          ) : (
                                             mcVersions.slice(0, 50).map((v: any) => (
                                                <div
                                                   key={v.id}
                                                   {...choice(config.environment["VERSION"] === v.id, () => handleVersionClick(v.id))}
                                                   className={`px-4 py-2.5 flex items-center justify-between cursor-pointer border-b border-line-soft transition-colors ${config.environment["VERSION"] === v.id ? 'bg-accent-line/20 text-accent-text' : 'hover:bg-hover-soft'}`}
                                                >
                                                   <span className="font-mono text-sm">{v.id}</span>
                                                   <span className={`text-[11px] px-2 py-0.5 rounded uppercase font-bold ${v.type === 'release' ? 'bg-ok/10 text-ok' : 'bg-warn/10 text-warn'}`}>
                                                      {versionType(v.type)}
                                                   </span>
                                                </div>
                                             ))
                                          )}
                                       </Choices>
                                    </div>
                                    <p className="text-xs text-faint mt-2">{t("Showing the 50 most recent versions from Mojang manifest.")}</p>
                                    </>)}
                                 </div>
                              </div>
                           </div>
                        )}

                        {shownTab === "loader" && (
                           <div className="flex flex-col h-full p-4 md:p-8 max-w-2xl mx-auto w-full overflow-auto scrollbar-custom">
                              <div className="flex flex-col gap-6 text-soft">
                                 <div>
                                    <h3 className="text-xl font-bold mb-2 flex items-center gap-2">
                                       <Cpu className="text-accent-text" /> {t("Mod Loader")}
                                    </h3>
                                    <p className="text-muted text-sm">{t("Choose what runs this server: a mod loader, or a server for plugins. Vanilla has neither.")}</p>
                                 </div>

                                 <Choices label={t("Mod loader")} className="grid grid-cols-2 gap-4">
                                    {[
                                       { id: "VANILLA", name: "Vanilla", icon: Gamepad2, desc: t("Standard Minecraft experience") },
                                       { id: "FABRIC", name: "Fabric", icon: Cpu, desc: t("Lightweight and modular") },
                                       { id: "FORGE", name: "Forge", icon: Settings, desc: t("Traditional and powerful") },
                                       { id: "QUILT", name: "Quilt", icon: RefreshCw, desc: t("The open community loader") },
                                       { id: "NEOFORGE", name: "NeoForge", icon: Layers, desc: t("Modern community fork") },
                                       { id: "PAPER", name: "Paper", icon: FileText, desc: t("Fast server for Spigot/Bukkit plugins") },
                                       { id: "PURPUR", name: "Purpur", icon: Box, desc: t("Paper fork with extra gameplay options") },
                                       { id: "SPIGOT", name: "Spigot", icon: Settings, desc: t("The original plugin server, built at its first start") },
                                       { id: "FOLIA", name: "Folia", icon: Cpu, desc: t("Multithreaded Paper fork for big servers") },
                                       { id: "MOHIST", name: "Mohist", icon: Layers, desc: t("Forge mods and plugins together") },
                                       { id: "YOUER", name: "Youer", icon: Layers, desc: t("NeoForge mods and plugins together") },
                                       { id: "KETTING", name: "Ketting", icon: Layers, desc: t("Forge mods and plugins together, for 1.20.1 to 1.20.4") }
                                    ].map((l) => (
                                       <div
                                          key={l.id}
                                          {...choice(config.environment["TYPE"] === l.id, () => setConfig(prev => {
                                             const environment: Record<string, string> = { ...prev.environment, TYPE: l.id };
                                             // Geyser can't run on every server type
                                             if (environment[CROSSPLAY_ENV] === "true" && !supportsCrossplay(l.id)) environment[CROSSPLAY_ENV] = "false";
                                             return { ...prev, environment };
                                          }))}
                                          className={`p-4 rounded-lg border-2 cursor-pointer transition-all ${config.environment["TYPE"] === l.id ? 'border-accent-line bg-accent-line/10' : 'border-line hover:border-line-strong bg-surface'}`}
                                       >
                                          <div className="flex items-center gap-3 mb-2">
                                             <l.icon className={`w-5 h-5 ${config.environment["TYPE"] === l.id ? 'text-accent-text' : 'text-faint'}`} />
                                             <span className="font-bold">{l.name}</span>
                                          </div>
                                          <p className="text-xs text-faint leading-tight">{l.desc}</p>
                                       </div>
                                    ))}
                                 </Choices>

                                 <CrossplayCard
                                    environment={config.environment}
                                    onChange={(environment) => setConfig(prev => ({ ...prev, environment }))}
                                 />

                                 {config.environment["TYPE"] !== "VANILLA" && (
                                    <>
                                       <div className="bg-warn/10 border border-warn/30 p-4 rounded-lg flex items-start gap-2.5 text-xs text-warn">
                                          <AlertCircle className="w-4 h-4 mt-0.5 flex-shrink-0" />
                                          <p>{t("Warning: Changing the loader or its version can stop your mods or plugins from working. Check first that they support the new one.")}</p>
                                       </div>

                                       {config.environment["TYPE"] === "FOLIA" && (
                                          <div role="note" className="bg-warn/10 border border-warn/30 p-4 rounded-lg flex items-start gap-2.5 text-xs text-warn">
                                             <AlertCircle className="w-4 h-4 mt-0.5 flex-shrink-0" />
                                             <p>
                                                {t(FOLIA_WARNING)}
                                                {!isLoaderLoading && loaderVersions.length === 0 && ` ${t("Folia has no builds for Minecraft {version}; pick a version it supports (1.19.4 or newer).", { version: config.environment["VERSION"] || "latest" })}`}
                                             </p>
                                          </div>
                                       )}

                                       {hybridOf(config.environment["TYPE"]) && (
                                          <div role="note" className="bg-warn/10 border border-warn/30 p-4 rounded-lg flex items-start gap-2.5 text-xs text-warn">
                                             <AlertCircle className="w-4 h-4 mt-0.5 flex-shrink-0" />
                                             <div className="space-y-2">
                                                <HybridNote
                                                   type={config.environment["TYPE"]}
                                                   version={config.environment["VERSION"]}
                                                   missing={!isLoaderLoading && loaderVersions.length === 0}
                                                   onVersion={(version) => setConfig(prev => ({ ...prev, environment: { ...prev.environment, VERSION: version } }))}
                                                />
                                             </div>
                                          </div>
                                       )}

                                       {config.environment["TYPE"] === "SPIGOT" ? (
                                          <div role="note" className="bg-surface border border-line p-4 rounded-lg text-xs text-muted space-y-2">
                                             <SpigotNote version={config.environment["VERSION"] || "latest"} missing={!isLoaderLoading && loaderVersions.length === 0} />
                                          </div>
                                       ) : (
                                       <div className="bg-surface border border-line rounded-lg overflow-hidden h-60 flex flex-col">
                                          <div className="grid grid-cols-2 px-4 py-2.5 border-b border-line bg-raised text-[11px] font-bold text-muted uppercase tracking-widest">
                                             <div>{t("Loader Version")}</div>
                                             <div className="text-right">{t("Status")}</div>
                                          </div>
                                          <div className="flex-1 overflow-auto relative">
                                             {isLoaderLoading ? (
                                                <div className="absolute inset-0 flex items-center justify-center bg-sunken/50">
                                                   <div className="flex flex-col items-center gap-3">
                                                      <RefreshCw className="w-5 h-5 text-accent-text animate-spin" />
                                                      <span className="text-[11px] text-faint">{t("Scanning versions...")}</span>
                                                   </div>
                                                </div>
                                             ) : (
                                                <Choices label={t("Loader version")} className="divide-y divide-line-soft">
                                                   <div
                                                      {...choice(["", "latest"].includes((config.environment[loaderVersionKey(config.environment["TYPE"])] || "").toLowerCase()), () => setConfig(prev => {
                                                         const environment = { ...prev.environment };
                                                         delete environment[loaderVersionKey(environment["TYPE"])];
                                                         return { ...prev, environment };
                                                      }))}
                                                      className={`grid grid-cols-2 px-4 py-2 text-sm cursor-pointer transition-all ${(!config.environment[loaderVersionKey(config.environment["TYPE"])] || config.environment[loaderVersionKey(config.environment["TYPE"])] === 'latest') ? 'bg-accent-line/20 text-accent-text border-l-2 border-l-accent-line' : 'text-muted hover:bg-hover-soft'}`}
                                                   >
                                                      <div className="font-bold italic">{t("Latest Recommended")}</div>
                                                      <div className="text-right text-[11px]">{t("AUTO")}</div>
                                                   </div>
                                                   {loaderVersions.filter(lv => lv.id !== "latest").map((lv) => (
                                                      <div
                                                         key={lv.id}
                                                         {...choice(config.environment[loaderVersionKey(config.environment["TYPE"])] === lv.id, () => setConfig(prev => ({
                                                            ...prev,
                                                            environment: { ...prev.environment, [loaderVersionKey(prev.environment["TYPE"])]: lv.id }
                                                         })))}
                                                         className={`grid grid-cols-2 px-4 py-2 text-sm font-mono cursor-pointer transition-all ${config.environment[loaderVersionKey(config.environment["TYPE"])] === lv.id ? 'bg-accent-line/20 text-accent-text border-l-2 border-l-accent-line' : 'text-muted hover:bg-hover-soft'}`}
                                                      >
                                                         <div>{lv.id}</div>
                                                         <div className="text-right">
                                                            <span className={`text-[11px] px-1.5 py-0.5 rounded ${lv.stable ? 'bg-ok/10 text-ok border border-ok/20' : 'bg-warn/10 text-warn border border-warn/20'}`}>
                                                               {lv.stable ? t("STABLE") : t("UNSTABLE")}
                                                            </span>
                                                         </div>
                                                      </div>
                                                   ))}
                                                </Choices>
                                             )}
                                          </div>
                                       </div>
                                       )}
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
                                       <Settings className="w-8 h-8 text-accent-text" />
                                       <h3 className="text-2xl font-bold text-strong">{t("Server Settings")}</h3>
                                    </div>
                                    <p className="text-faint text-sm">
                                       {rich("Common <0>{file}</0> settings. Isopod keeps them in the server's environment, so they aren't overwritten when it starts. For anything else, edit the file in the Files tab.", [<span className="font-mono text-muted" />], { file: editingPumpkin ? "pumpkin.toml" : "server.properties" })}
                                    </p>
                                    <p className="text-warn text-sm font-medium mt-2" role="note">
                                       {selectedStatus?.is_running
                                          ? t("The server is running. Saving restarts it to apply these settings.")
                                          : t("Click Save to keep your changes. They apply the next time the server starts.")}
                                    </p>
                                 </div>
                                 {instanceProperties?.id === selectedId ? (
                                    <ServerPropertiesForm
                                       fields={instanceProperties.fields}
                                       values={Object.fromEntries(instanceProperties.fields
                                          .filter(f => config.environment[f.env] !== undefined)
                                          .map(f => [f.env, config.environment[f.env]]))}
                                       current={instanceProperties.current}
                                       errors={editPropertyErrors}
                                       motd={editingBedrock || !selectedInstance ? undefined : {
                                          name: selectedInstance.name,
                                          iconUrl: selectedInstance.icon_url ? `${selectedInstance.icon_url}?v=${iconCacheBuster}` : undefined,
                                          hex: hasHexColours(config.environment.TYPE, config.environment.VERSION),
                                          onChangeIcon: () => { setPendingIconId(selectedInstance.id); iconInputRef.current?.click(); },
                                          onRemoveIcon: selectedInstance.icon_url ? () => void handleRemoveIcon(selectedInstance.id) : undefined,
                                       }}
                                       onChange={(env, value) => setConfig(prev => ({ ...prev, environment: { ...prev.environment, [env]: value } }))}
                                    />
                                 ) : (
                                    <div className="flex items-center gap-2 text-sm text-faint"><RefreshCw className="w-4 h-4 animate-spin" /> {t("Loading settings…")}</div>
                                 )}
                              </div>
                           </div>
                        )}

                        {editTab === "backups" && selectedId && (
                           <BackupsPanel
                              modText={modText}
                              key={selectedId}
                              instanceId={selectedId}
                              isRunning={!!selectedStatus?.is_running}
                              canDownload={can(selectedId, "files")}
                              failure={selectedStatus?.backup_failure}
                              disk={diskSpace?.disks.find(d => d.name === "backups") || diskSpace?.disks[0]}
                              onBackedUp={() => fetchStatus(selectedId)}
                              showToast={toastFor(selectedId)}
                              showAlert={showAlert}
                              showConfirm={showConfirm}
                           />
                        )}

                        {editTab === "schedules" && selectedId && <SchedulesPanel key={selectedId} instanceId={selectedId} showAlert={showAlert} showConfirm={showConfirm} />}

                        {editTab === "notifications" && selectedId && (
                           <div className="h-full p-10 phone:p-4 overflow-auto animate-in fade-in slide-in-from-bottom-4 duration-300">
                              <div className="max-w-2xl mx-auto w-full">
                                 <DiscordSettings key={selectedId} confirm={showConfirm} instanceId={selectedId} covered={isSettingsModalOpen} onOpenShared={() => openSettings("notifications")} />
                              </div>
                           </div>
                        )}

                        {editTab === "notes" && selectedId && <NotesPanel key={selectedId} instanceId={selectedId} showAlert={showAlert} />}

                        {shownTab === "modpack" && selectedId && (
                           <ModpackPanel
                              key={selectedId}
                              instanceId={selectedId}
                              isRunning={!!selectedStatus?.is_running}
                              canRestart={can(selectedId, "control")}
                              showToast={toastFor(selectedId)}
                              showAlert={showAlert}
                              onUpdated={(result) => handleModpackUpdated(selectedId, result)}
                           />
                        )}

                        {shownTab === "world" && (
                           <div className="flex flex-col h-full p-10 phone:p-4 overflow-auto animate-in fade-in slide-in-from-bottom-4 duration-300">
                              <div className="max-w-2xl mx-auto w-full space-y-10">
                                 {selectedId && <WorldsPanel
                                    key={selectedId}
                                    instanceId={selectedId}
                                    type={serverType}
                                    version={savedVersion}
                                    isRunning={!!selectedStatus?.is_running}
                                    level={savedLevel}
                                    canExport={can(selectedId, "files")}
                                    onChanged={() => fetchStatus(selectedId)}
                                    showAlert={showAlert}
                                    showConfirm={showConfirm}
                                    showPrompt={showPrompt}
                                    showToast={toastFor(selectedId)}
                                 />}
                                 <div>
                                    <div className="flex items-center gap-3 mb-2">
                                       <Sprout className="w-8 h-8 text-accent-text" />
                                       <h3 className="text-2xl font-bold text-strong">{t("World Settings")}</h3>
                                    </div>
                                    <p className="text-faint text-sm">{rich("Configure your world generation and core gameplay settings.<0>Note: Most changes require a server restart.</0>", [<span className="text-warn ml-1 font-medium" />])}</p>
                                 </div>

                                 <div className="grid grid-cols-1 gap-8">
                                    <div className="space-y-3">
                                       <label htmlFor="world-name" className="text-[11px] font-bold text-faint uppercase tracking-widest pl-1">{t("World Name")}</label>
                                       <input
                                          id="world-name"
                                          type="text"
                                          value={config.environment[worldEnv.name] || ""}
                                          onChange={(e) => setConfig(prev => {
                                             const environment = { ...prev.environment, [worldEnv.name]: e.target.value.replace(/[/\\]/g, "") };
                                             if (!environment[worldEnv.name]) delete environment[worldEnv.name];
                                             return { ...prev, environment };
                                          })}
                                          placeholder={t("Same world as now")}
                                          className="w-full bg-sunken border border-line p-4 rounded-xl focus:outline-none focus:border-accent-line text-sm font-mono text-strong transition-all hover:border-line-strong"
                                       />
                                       <p className="text-[11px] text-faint pl-1 italic">{t("The world the server uses from its next start. If there's none with this name, the server makes a new one. The others stay. Leave it empty to keep the current world.")}</p>
                                    </div>
                                    <div className="space-y-3">
                                       <label className="text-[11px] font-bold text-faint uppercase tracking-widest pl-1">{t("World Seed")}</label>
                                       <div className="relative group">
                                          <input
                                             type="text"
                                             value={config.environment[worldEnv.seed] || ""}
                                             onChange={(e) => setConfig(prev => ({
                                                ...prev,
                                                environment: { ...prev.environment, [worldEnv.seed]: e.target.value }
                                             }))}
                                             placeholder={t("Random Seed")}
                                             className="w-full bg-sunken border border-line p-4 rounded-xl focus:outline-none focus:border-accent-line text-sm font-mono text-strong transition-all group-hover:border-line-strong"
                                          />
                                       </div>
                                       <p className="text-[11px] text-faint pl-1 italic">{t("Used for terrain generation. Changing this won't alter already generated terrain.")}</p>
                                    </div>

                                    <div className="grid sm:grid-cols-2 gap-8">
                                       {!editingPumpkin && <div className="space-y-3">
                                          <label className="text-[11px] font-bold text-faint uppercase tracking-widest pl-1">{t("Level Type")}</label>
                                          <select aria-label={t("Level Type")}
                                             value={config.environment["LEVEL_TYPE"] || "DEFAULT"}
                                             onChange={(e) => setConfig(prev => ({
                                                ...prev,
                                                environment: { ...prev.environment, LEVEL_TYPE: e.target.value }
                                             }))}
                                             className="w-full bg-sunken border border-line p-4 rounded-xl focus:outline-none focus:border-accent-line text-sm text-soft appearance-none transition-all hover:border-line-strong"
                                          >
                                             {editingBedrock ? (
                                                BEDROCK_LEVEL_TYPES.map(type => <option key={type.id} value={type.id}>{t(type.name)}</option>)
                                             ) : (
                                                <>
                                                   <option value="DEFAULT">{t("Default")}</option>
                                                   <option value="FLAT">{t("Flat")}</option>
                                                   <option value="LARGEBIOMES">{t("Large Biomes")}</option>
                                                   <option value="AMPLIFIED">{t("Amplified")}</option>
                                                   <option value="BUFFET">{t("Buffet")}</option>
                                                </>
                                             )}
                                          </select>
                                       </div>}
                                       {!editingBedrock && !editingPumpkin && (
                                       <div className="space-y-3">
                                          <label className="text-[11px] font-bold text-faint uppercase tracking-widest pl-1">{t("Structures")}</label>
                                          <button
                                             onClick={() => setConfig(prev => ({
                                                ...prev,
                                                environment: { ...prev.environment, GENERATE_STRUCTURES: prev.environment["GENERATE_STRUCTURES"] === "false" ? "true" : "false" }
                                             }))}
                                             className={`w-full flex items-center justify-between p-4 rounded-xl border transition-all ${config.environment["GENERATE_STRUCTURES"] !== "false" ? 'bg-ok/5 border-ok/20 text-ok' : 'bg-danger/5 border-danger/20 text-danger'}`}
                                          >
                                             <span className="text-sm font-bold uppercase tracking-wider">{config.environment["GENERATE_STRUCTURES"] !== "false" ? t("Enabled") : t("Disabled")}</span>
                                             {config.environment["GENERATE_STRUCTURES"] !== "false" ? <Check className="w-5 h-5" /> : <X className="w-5 h-5" />}
                                          </button>
                                       </div>
                                       )}
                                    </div>
                                 </div>

                                 <div className="bg-raised border border-line p-6 rounded-2xl flex gap-5 items-start shadow-xl">
                                    <div className="p-2 bg-warn/10 rounded-lg text-warn">
                                       <AlertCircle className="w-6 h-6" />
                                    </div>
                                    <div className="space-y-2">
                                       <h4 className="font-bold text-body">{t("World Management Info")}</h4>
                                       <p className="text-xs text-faint leading-relaxed">
                                          {editingPumpkin ? t("The seed only counts when a world is made. To get a new world with this one, enter a World Name that isn't used yet, save, and restart the server.")
                                             : t("Seed, Level Type and Structures only count when a world is made. To get a new world with these settings, enter a World Name that isn't used yet, save, and restart the server.")}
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
                           <div className="flex flex-col h-full overflow-hidden bg-panel">
                              {hybridOf(serverType) && <HybridListSwitch shown={hybridList} onShow={(list) => { clearModSelection(); setHybridList(list); }} />}
                              <div className="flex-1 min-h-0">
                              {pluginsShown && selectedId ? (
                                 <HybridPlugins
                                    key={selectedId}
                                    instanceId={selectedId}
                                    type={serverType}
                                    version={savedVersion}
                                    restartNotice={modsChangedNotice}
                                    onChanged={() => fetchStatus(selectedId)}
                                    onOpenFolder={() => {
                                       setEditTab("files");
                                       fetchFileList(selectedId, "data/plugins");
                                    }}
                                    showAlert={showAlert}
                                    showConfirm={showConfirm}
                                 />
                              ) : modListView === "list" ? (
                                 /* PRISM LAUNCHER STYLE MOD CONSOLE VIEW */
                                 <div className="flex flex-col h-full bg-inset text-body select-none">
                                    {/* Hidden file input for "Add File" */}
                                    <input
                                       type="file"
                                       ref={modFileInputRef}
                                       accept=".jar,.zip,.litemod,.disabled"
                                       onChange={handleModUpload}
                                       className="hidden"
                                    />

                                    {/* Top Header */}
                                    <div className="px-5 py-3 border-b border-line-soft bg-surface flex items-center justify-between">
                                       <h3 className="text-base font-bold text-strong flex items-center gap-2">
                                          {pendingModCount > 0 ? modText("Mods ({count} installed, {pending} pending)", { count: installedModCount, pending: pendingModCount }) : modText("Mods ({count} installed)", { count: installedModCount })}
                                          {isInstanceModsLoading && <RefreshCw className="w-3.5 h-3.5 animate-spin text-accent-text" />}
                                          <span className="text-[11px] font-normal text-faint">{t("Changes here apply right away; no need to Save.")}</span>
                                       </h3>
                                       {selectedMods.length > 1 && (
                                          <div className="flex items-center gap-2 text-xs" data-testid="mod-selection-count">
                                             <span className="font-semibold text-accent-text">{modText("{count} mods selected", { count: selectedMods.length })}</span>
                                             <button
                                                onClick={clearModSelection}
                                                className="text-faint hover:text-strong transition-colors"
                                             >
                                                {t("Clear")}
                                             </button>
                                          </div>
                                       )}
                                    </div>
                                    {selectedId && <InstalledPackSource instanceId={selectedId} refresh={selectedStatus?.is_running} />}

                                    {modsChangedNotice}

                                    {/* Main Content: Split Table (Left) + Action Sidebar (Right) */}
                                    <div className="flex-1 flex max-lg:flex-col-reverse overflow-hidden p-3 gap-3">
                                       {/* Left Panel: Table & Bottom Search */}
                                       <div className="flex-1 flex flex-col min-w-0 min-h-0 bg-panel border border-line-soft rounded">
                                          {/* Table Container */}
                                          <div
                                             ref={modListRef}
                                             className="flex-1 overflow-auto scrollbar-custom"
                                             onClick={(e) => { if (e.target === e.currentTarget) clearModSelection(); }}
                                          >
                                             <table className="w-full text-left border-collapse table-fixed">
                                                <thead>
                                                   <tr className="bg-surface border-b border-line text-[11px] font-bold text-muted sticky top-0 z-10 select-none">
                                                      <th className="px-2 py-2 w-16 text-center">{t("Enable")}</th>
                                                      <th className="px-2 py-2 w-14 text-center phone:hidden">{t("Image")}</th>
                                                      <th className="px-3 py-2">{t("Name")}</th>
                                                      <th className="px-3 py-2 w-28">{t("Version")}</th>
                                                      <th className="px-3 py-2 w-36 phone:hidden">{t("Last Modified")}</th>
                                                   </tr>
                                                </thead>
                                                <tbody className="divide-y divide-line-soft">
                                                   {filteredInstanceMods.length === 0 ? (
                                                      <tr>
                                                         <td colSpan={5} className="py-16 text-center text-faint italic text-xs">
                                                            {instanceMods.length === 0
                                                               ? modText("No mods installed. Click \"Download Mods\" or \"Add File\" to install mods.")
                                                               : modText("No mods match your search filter.")}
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
                                                         displayName = displayName.replace(/\.(jar|zip|litemod)(\.disabled)?$/i, '');
                                                         displayName = displayName.replace(/[-_vV]?\d+(\.\d+)+.*$/, '');
                                                         displayName = displayName.replace(/[-_]\d+.*$/, '').trim();
                                                         if (!/[\p{L}\p{N}]/u.test(displayName)) displayName = mod.name || mod.id;
                                                         if (displayName.includes('-') || displayName.includes('_')) {
                                                            displayName = displayName.split(/[-_]/).map((w: string) => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');
                                                         }

                                                         const update = mod.source === "file" ? modUpdates.byFile.get(updateKey(mod.filename)) : undefined;
                                                         // Resolving version
                                                         let displayVersion = mod.version || "-";
                                                         if (displayVersion === "-") {
                                                            const vm = mod.filename.replace(/\.(jar|zip|litemod)(\.disabled)?$/i, '').match(/[-_vV](\d+(\.\d+).*)$/);
                                                            if (vm) displayVersion = vm[1];
                                                         }

                                                         return (
                                                            <tr
                                                               key={mod.filename || mod.id}
                                                               onClick={(e) => handleModRowClick(e, mod)}
                                                               onContextMenu={(e) => { e.preventDefault(); openModMenu(mod, e.clientX, e.clientY); }}
                                                               onDoubleClick={() => toggleMods([mod], !mod.enabled)}
                                                               aria-selected={isSelected}
                                                               className={`cursor-pointer transition-colors text-xs ${
                                                                  isSelected
                                                                     ? 'bg-accent-line/20 text-strong shadow-[inset_3px_0_0_var(--color-accent-line)]'
                                                                     : 'hover:bg-hover-soft text-soft'
                                                               } ${!mod.enabled ? (isSelected ? 'text-muted' : 'text-faint') : ''}`}
                                                            >
                                                               {/* Enable Checkbox */}
                                                               <td className="px-2 py-2 text-center" onClick={(e) => e.stopPropagation()}>
                                                                  <input
                                                                     type="checkbox"
                                                                     checked={mod.enabled}
                                                                           aria-label={t("Enable {displayName}", { displayName })}
                                                                     onChange={(e) => toggleMods([mod], e.target.checked)}
                                                                     className="rounded border-line-strong bg-inset accent-accent-line w-4 h-4 cursor-pointer"
                                                                  />
                                                               </td>

                                                               {/* Mod Thumbnail Image */}
                                                               <td className="px-2 py-2 phone:hidden text-center">
                                                                  <div className="w-8 h-8 rounded bg-raised border border-line overflow-hidden flex items-center justify-center mx-auto shadow-sm">
                                                                     {displayIcon ? (
                                                                        <img src={displayIcon} alt="" className="w-full h-full object-cover" />
                                                                     ) : (
                                                                        <Box className="w-4 h-4 text-faint" />
                                                                     )}
                                                                  </div>
                                                               </td>

                                                               {/* Name (Clean name ONLY) */}
                                                               <td className="px-3 py-2 min-w-0">
                                                                  <div className="flex items-center gap-1.5 min-w-0">
                                                                     {/* The click goes on to the row */}
                                                             <button type="button" aria-pressed={isSelected} className={`font-semibold truncate text-left ${isSelected ? 'text-strong' : mod.enabled ? 'text-body' : 'text-muted'}`} title={displayName}>
                                                                        {displayName}
                                                                     </button>
                                                                     {mod.source === "pending" && (
                                                                        <span className="text-[11px] font-bold text-warn bg-warn/10 px-1.5 py-0.5 rounded border border-warn/20 whitespace-nowrap">
                                                                           {t("Pending")}
                                                                        </span>
                                                                     )}
                                                                     <button
                                                                        type="button"
                                                                        onClick={(e) => {
                                                                           e.stopPropagation();
                                                                           const { left, bottom } = e.currentTarget.getBoundingClientRect();
                                                                           openModMenu(mod, left, bottom);
                                                                        }}
                                                                        onDoubleClick={(e) => e.stopPropagation()}
                                                                        aria-label={t("Actions for {displayName}", { displayName })}
                                                                        aria-haspopup="menu"
                                                                        title={t("More actions")}
                                                                        className="ml-auto shrink-0 p-1 hover:bg-hover rounded text-muted hover:text-strong transition"
                                                                     >
                                                                        <MoreVertical className="w-3.5 h-3.5" />
                                                                     </button>
                                                                  </div>
                                                               </td>

                                                               {/* Version */}
                                                               <td className="px-3 py-2 font-mono text-[11px] text-muted">
                                                                  <div className="truncate" title={displayVersion}>{displayVersion}</div>
                                                                  {update && (
                                                                     <button
                                                                        type="button"
                                                                        onClick={(e) => { e.stopPropagation(); setModUpdatesOpen(true); }}
                                                                        onDoubleClick={(e) => e.stopPropagation()}
                                                                        title={`${update.current} → ${update.latest}`}
                                                                        aria-label={t("Update {displayName} from {current} to {latest}", { displayName, current: update.current, latest: update.latest })}
                                                                        className="block max-w-full truncate font-bold text-ok hover:underline"
                                                                     >
                                                                        → {update.latest}
                                                                     </button>
                                                                  )}
                                                               </td>

                                                               {/* Last Modified */}
                                                               <td className="px-3 py-2 phone:hidden font-mono text-[11px] text-muted whitespace-nowrap">
                                                                  {mod.source === "pending" ? (
                                                                     <span className="text-warn font-semibold bg-warn/10 px-1.5 py-0.5 rounded border border-warn/20 text-[11px]">
                                                                        {t("Installing...")}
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
                                          <div className="px-3 py-2 border-t border-line-soft bg-surface flex items-center gap-2">
                                             <span className="text-xs font-semibold text-muted">{t("Search")}</span>
                                             <div className="relative flex-1 max-w-sm">
                                                <input aria-label={modText("Search installed mods")}
                                                   type="text"
                                                   value={modFilterQuery}
                                                   onChange={(e) => setModFilterQuery(e.target.value)}
                                                   placeholder=""
                                                   className="w-full bg-sunken border border-line px-2.5 py-1 rounded text-xs text-body focus:outline-none focus:border-accent-line"
                                                />
                                                {modFilterQuery && (
                                                   <button
                                                      aria-label={t("Clear filter")}
                                                      onClick={() => setModFilterQuery("")}
                                                      className="absolute right-2 top-1/2 -translate-y-1/2 text-faint hover:text-strong text-xs font-bold"
                                                   >
                                                      ×
                                                   </button>
                                                )}
                                             </div>
                                          </div>
                                       </div>

                                       {/* Right Panel: Prism Launcher Action Sidebar */}
                                       <div className="w-44 max-lg:w-full flex flex-col max-lg:flex-row max-lg:flex-wrap gap-1.5 flex-shrink-0 select-none max-lg:[&>button]:w-auto max-lg:[&>div]:hidden">
                                          <button
                                             onClick={() => setModListView("search")}
                                             className="w-full text-left px-3 py-1.5 rounded text-xs font-medium bg-raised hover:bg-hover text-body border border-line transition-colors"
                                          >
                                             {modText("Download Mods")}
                                          </button>

                                          <button
                                             onClick={handleCheckModUpdates}
                                             disabled={modUpdates.isChecking}
                                             className="w-full text-left px-3 py-1.5 rounded text-xs font-medium bg-raised hover:bg-hover text-body border border-line transition-colors flex items-center justify-between gap-2 disabled:cursor-wait"
                                          >
                                             <span>{modUpdates.isChecking ? t("Checking...") : modUpdates.job?.running ? t("Updating ({done} of {total})", { done: modUpdates.job.done, total: modUpdates.job.total }) : t("Check for Updates")}</span>
                                             {(isInstanceModsLoading || modUpdates.job?.running) && <RefreshCw className="w-3 h-3 animate-spin text-accent-text" />}
                                          </button>

                                          {updatableCount > 0 && !modUpdates.job?.running && (
                                             <button
                                                onClick={() => setModUpdatesOpen(true)}
                                                className="w-full text-left px-3 py-1.5 rounded text-xs font-bold bg-ok/10 hover:bg-ok/20 text-ok border border-ok/30 transition-colors"
                                             >
                                                {tn(updatableCount, "{n} Update", "{n} Updates")}
                                             </button>
                                          )}

                                          <button
                                             disabled
                                             className="w-full text-left px-3 py-1.5 rounded text-xs font-medium text-faint bg-surface border border-line-soft cursor-not-allowed"
                                          >
                                             {t("Change Version")}
                                          </button>

                                          <button
                                             onClick={() => modFileInputRef.current?.click()}
                                             className="w-full text-left px-3 py-1.5 rounded text-xs font-medium bg-raised hover:bg-hover text-body border border-line transition-colors"
                                          >
                                             {t("Add File")}
                                          </button>

                                          <div className="h-px bg-raised my-1" />

                                          <button
                                             disabled={selectedMods.length === 0}
                                             onClick={() => deleteMods(selectedMods)}
                                             className={`w-full text-left px-3 py-1.5 rounded text-xs font-medium transition-colors ${selectedMods.length > 0
                                                   ? 'bg-raised hover:bg-danger/20 text-body hover:text-danger border border-line hover:border-danger/40'
                                                   : 'text-faint bg-surface border border-line-soft cursor-not-allowed'
                                                }`}
                                          >
                                             {selectedMods.length > 1 ? t("Remove ({n})", { n: selectedMods.length }) : t("Remove")}
                                          </button>

                                          <button
                                             disabled={selectedDisabledMods.length === 0}
                                             onClick={() => toggleMods(selectedDisabledMods, true)}
                                             className={`w-full text-left px-3 py-1.5 rounded text-xs font-medium transition-colors ${selectedDisabledMods.length > 0
                                                   ? 'bg-raised hover:bg-hover text-body border border-line'
                                                   : 'text-faint bg-surface border border-line-soft cursor-not-allowed'
                                                }`}
                                          >
                                             {selectedMods.length > 1 ? t("Enable ({n})", { n: selectedDisabledMods.length }) : t("Enable")}
                                          </button>

                                          <button
                                             disabled={selectedEnabledMods.length === 0}
                                             onClick={() => toggleMods(selectedEnabledMods, false)}
                                             className={`w-full text-left px-3 py-1.5 rounded text-xs font-medium transition-colors ${selectedEnabledMods.length > 0
                                                   ? 'bg-raised hover:bg-hover text-body border border-line'
                                                   : 'text-faint bg-surface border border-line-soft cursor-not-allowed'
                                                }`}
                                          >
                                             {selectedMods.length > 1 ? t("Disable ({n})", { n: selectedEnabledMods.length }) : t("Disable")}
                                          </button>

                                          <div className="h-px bg-raised my-1" />

                                          <button
                                             disabled={!selectedModHomepage}
                                             onClick={() => openModHomepage(selectedModHomepage)}
                                             title={selectedMod && !selectedModHomepage ? modText("No valid HTTP/HTTPS homepage URL for this mod") : undefined}
                                             className={`w-full text-left px-3 py-1.5 rounded text-xs font-medium transition-colors ${selectedModHomepage
                                                   ? 'bg-raised hover:bg-hover text-body border border-line'
                                                   : 'text-faint bg-surface border border-line-soft cursor-not-allowed'
                                                }`}
                                          >
                                             {t("View Homepage")}
                                          </button>

                                          <button
                                             onClick={exportModsList}
                                             className="w-full text-left px-3 py-1.5 rounded text-xs font-medium bg-raised hover:bg-hover text-body border border-line transition-colors"
                                          >
                                             {t("Export List")}
                                          </button>

                                          <div className="h-px bg-raised my-1" />

                                          <button
                                             onClick={() => {
                                                setEditTab("files");
                                                fetchFileList(selectedId, isPluginServer ? "data/plugins" : "data/mods");
                                             }}
                                             className="w-full text-left px-3 py-1.5 rounded text-xs font-medium bg-raised hover:bg-hover text-body border border-line transition-colors"
                                          >
                                             {t("View Folder")}
                                          </button>

                                          <button
                                             onClick={() => {
                                                setEditTab("files");
                                                fetchFileList(selectedId, "data/config");
                                             }}
                                             className="w-full text-left px-3 py-1.5 rounded text-xs font-medium bg-raised hover:bg-hover text-body border border-line transition-colors"
                                          >
                                             {t("View Configs")}
                                          </button>
                                       </div>
                                    </div>
                                 </div>
                              ) : (
                                 /* SEARCH / DOWNLOAD VIEW */
                                 <div className="flex flex-col h-full overflow-hidden">
                                    <div className="p-4 border-b border-line bg-surface flex items-center gap-4 shadow-sm">
                                       <button
                                          onClick={() => setModListView("list")}
                                          className="flex items-center gap-1.5 px-3 py-1.5 hover:bg-hover text-soft hover:text-strong rounded border border-line transition-colors text-xs font-semibold"
                                       >
                                          <ArrowLeft className="w-4 h-4" /> {modText("Back to Mods")}
                                       </button>
                                       <h3 className="text-xl font-bold flex items-center gap-2">
                                          {modText("Mod Search")}
                                          {(isModSearching || searchableVersion === null) && <RefreshCw data-testid="mod-searching" className="w-4 h-4 animate-spin text-accent-text" />}
                                       </h3>
                                       <div className="ml-auto flex rounded border border-line overflow-hidden" role="group" aria-label={modText("Mod source")}>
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
                                                className={`px-3 py-1.5 text-xs font-semibold transition-colors ${modSearchProvider === p.id ? 'bg-accent text-on-solid' : 'bg-inset text-muted hover:text-strong hover:bg-hover'}`}
                                             >
                                                {p.name}
                                             </button>
                                          ))}
                                       </div>
                                       <HelpButton topic="mod-search" />
                                    </div>

                                    <div className="p-6 bg-surface border-b border-line flex flex-col gap-4">
                                       <div className="flex items-center gap-3">
                                          <div className="flex-1 relative group">
                                             <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-faint group-focus-within:text-accent-text transition-colors" />
                                             <input aria-label={modText("Search mods")}
                                                type="text"
                                                className="w-full bg-inset border border-line pl-10 pr-4 py-2 rounded focus:outline-none focus:border-accent-line text-sm transition-all"
                                                placeholder={modText("Search for mods...")}
                                                value={modSearchQuery}
                                                onChange={(e) => setModSearchQuery(e.target.value)}
                                                onKeyDown={(e) => e.key === 'Enter' && handleModSearch()}
                                             />
                                          </div>

                                          <select aria-label={t("Minecraft version")}
                                             className="bg-inset border border-line px-3 py-2 rounded text-xs focus:outline-none focus:border-accent-line"
                                             value={modSearchVersion}
                                             onChange={(e) => setModSearchVersion(e.target.value)}
                                          >
                                             <option value="">{t("Any Version")}</option>
                                             {mcVersions.filter((v: any) => v.type === "release").slice(0, 150).map((v: any) => (
                                                <option key={v.id} value={v.id}>{v.id}</option>
                                             ))}
                                          </select>

                                          <select aria-label={t("Loader")}
                                             className="bg-inset border border-line px-3 py-2 rounded text-xs focus:outline-none focus:border-accent-line"
                                             value={modSearchLoader}
                                             onChange={(e) => setModSearchLoader(e.target.value)}
                                          >
                                             <option value="">{t("Any Loader")}</option>
                                             {/* The server's own, when it isn't one of the mod loaders below */}
                                             {searchableLoader && !MOD_LOADER_FILTERS.includes(searchableLoader) && (
                                                <option value={searchableLoader}>{searchableLoader[0] + searchableLoader.slice(1).toLowerCase()}</option>
                                             )}
                                             <option value="VANILLA">{t("Vanilla")}</option>
                                             <option value="FABRIC">{t("Fabric")}</option>
                                             <option value="FORGE">{t("Forge")}</option>
                                             <option value="QUILT">{t("Quilt")}</option>
                                             <option value="NEOFORGE">{t("NeoForge")}</option>
                                          </select>

                                          <button
                                             onClick={handleModSearch}
                                             className="px-6 py-2 bg-accent hover:bg-accent-hover text-on-solid rounded font-bold text-sm shadow-sm transition-all whitespace-nowrap"
                                          >
                                             {t("Search")}
                                          </button>
                                       </div>
                                    </div>

                                    <div className="flex-1 overflow-auto p-4 bg-panel">
                                       <div className="grid grid-cols-1 gap-2">
                                          {modSearchResults.length === 0 ? (
                                             <div className="flex flex-col items-center justify-center p-12 text-faint">
                                                <Search className="w-12 h-12 mb-3" />
                                                <p className="text-sm font-medium text-center">{modSearchFailed ? t("The search failed. Click Search to try again.") : modSearchQuery ? modText("No mods found matching your query and filters.") : searchableVersion === null ? t("Finding out which version this server runs...") : t("Search for something above!")}</p>
                                             </div>
                                          ) : (
                                             modSearchResults.map((res) => {
                                                const envKey = MOD_ENV_KEYS[modSearchProvider].enabled;
                                                const currentList: string = config.environment[envKey] || "";
                                                const isAdded = currentList.split(',').map(s => envModId(s.trim()).toLowerCase()).includes(res.id.toLowerCase()) || instanceMods.some(m => m.id.toLowerCase() === res.id.toLowerCase());
                                                const blockedReason = res.downloadable === false ? modText("The author only allows downloads through the CurseForge app, so Isopod can't install this mod.") : undefined;

                                                return (
                                                   <div key={res.id} className="flex gap-4 p-3 rounded-lg border border-line bg-surface hover:bg-hover-soft transition-colors group">
                                                      <div className="w-12 h-12 bg-control rounded overflow-hidden flex-shrink-0 shadow-inner">
                                                         {res.icon_url ? <img src={res.icon_url} alt="" className="w-full h-full object-cover" /> : <Box className="w-full h-full p-2 text-faint" />}
                                                      </div>
                                                      <div className="flex-1 min-w-0">
                                                         <div className="flex items-center justify-between mb-0.5">
                                                            <h5 className="font-bold text-body truncate text-sm">{res.name}</h5>
                                                            <a href={res.url} target="_blank" className="text-faint hover:text-strong group-hover:block hidden"><ExternalLink className="w-3 h-3" /></a>
                                                         </div>
                                                         <p className="text-[11px] text-muted line-clamp-2 leading-relaxed mb-2">{res.summary}</p>
                                                         <div className="flex items-center justify-between">
                                                            <div className="flex flex-col gap-1">
                                                               <span className="text-[11px] text-faint font-mono">{rich("By <0/> • <1/> downloads", [res.author, res.downloads.toLocaleString(locale())])}</span>
                                                               {/* Conflict/Warning display */}
                                                               {(() => {
                                                                  const instanceLoader = getInstanceModLoader(config.environment);
                                                                  const modCats = res.categories || [];
                                                                  const hasFabric = modCats.includes("fabric");
                                                                  const hasForge = modCats.includes("forge") || modCats.includes("neoforge");

                                                                  if (instanceLoader === "FABRIC" && hasForge && !hasFabric) {
                                                                     return <div className="text-[11px] text-danger font-bold flex items-center gap-1"><AlertCircle className="w-3 h-3" /> {t("Potential Forge-only mod")}</div>;
                                                                  }
                                                                  if ((instanceLoader === "FORGE" || instanceLoader === "NEOFORGE") && hasFabric && !hasForge) {
                                                                     return <div className="text-[11px] text-danger font-bold flex items-center gap-1"><AlertCircle className="w-3 h-3" /> {t("Potential Fabric-only mod")}</div>;
                                                                  }
                                                                  return null;
                                                               })()}
                                                            </div>
                                                            {isAdded ? (
                                                               <div className="flex items-center gap-1 text-ok text-[11px] font-bold bg-ok/10 px-2 py-0.5 rounded border border-ok/20">
                                                                  <Check className="w-3 h-3" /> {t("Added")}
                                                               </div>
                                                            ) : blockedReason ? (
                                                               <div title={blockedReason} className="flex items-center gap-1 text-faint text-[11px] font-bold bg-raised px-2 py-0.5 rounded border border-line">
                                                                  <AlertCircle className="w-3 h-3" /> {t("CurseForge app only")}
                                                               </div>
                                                            ) : (
                                                               <div className="flex gap-2">
                                                                  <button
                                                                     onClick={() => handleAddMod(res, modSearchProvider)}
                                                                     className="flex items-center gap-1.5 px-3 py-1 bg-surface hover:bg-hover text-muted hover:text-strong rounded border border-line transition-all text-[11px] font-bold"
                                                                  >
                                                                     <Plus className="w-3 h-3" /> {t("Add")}
                                                                  </button>
                                                                  <button
                                                                     onClick={() => addWithDependencies(res, modSearchProvider)}
                                                                     title={modText("Also installs every mod this one requires")}
                                                                     className="flex items-center gap-1.5 px-3 py-1 bg-accent-line/10 hover:bg-accent text-accent-text hover:text-on-solid rounded border border-accent-line/30 transition-all text-[11px] font-bold"
                                                                  >
                                                                     <RefreshCw className="w-3 h-3" /> {t("Add with Deps")}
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
                           <div className="flex flex-col h-full overflow-hidden bg-panel">
                              {resourcePackListView === "list" ? (
                                 /* INSTALLED RESOURCE PACKS LIST VIEW */
                                 <div className="flex flex-col h-full">
                                    <div className="p-4 border-b border-line bg-surface flex flex-wrap items-center justify-between gap-2">
                                       <h3 className="text-lg font-bold flex items-center gap-2">
                                          {t("Resource Packs ({n} selected)", { n: installedResourcePacksMeta.length })}
                                       </h3>
                                       <div className="flex gap-2">
                                          <button
                                             onClick={() => setResourcePackListView("search")}
                                             className="flex items-center gap-2 bg-accent hover:bg-accent-hover text-on-solid px-4 py-1.5 rounded text-sm font-bold transition-all"
                                          >
                                             <Plus className="w-4 h-4" /> {t("Add Packs")}
                                          </button>
                                          <button
                                             onClick={fetchInstalledResourcePacksMeta}
                                             className="flex items-center gap-2 bg-control hover:bg-hover-strong text-strong px-3 py-1.5 rounded text-sm font-bold transition-all"
                                          >
                                             <RefreshCw className={`w-4 h-4 ${isResourcePackMetaLoading ? 'animate-spin' : ''}`} /> {t("Refresh")}
                                          </button>
                                       </div>
                                    </div>

                                    <div className="flex-1 overflow-x-auto p-4">
                                       <div className="bg-surface border border-line rounded-lg overflow-x-auto scrollbar-custom">
                                          <table className="w-full text-left border-collapse min-w-[480px]">
                                             <thead>
                                                <tr className="bg-raised border-b border-line text-[11px] font-bold text-faint uppercase tracking-widest">
                                                   <th className="px-4 py-2 w-16">{t("Image")}</th>
                                                   <th className="px-4 py-2">{t("Name")}</th>
                                                   <th className="px-4 py-2">{t("Provider")}</th>
                                                   <th className="px-4 py-2 text-right">{t("Actions")}</th>
                                                </tr>
                                             </thead>
                                             <tbody className="divide-y divide-line-soft">
                                                {installedResourcePacksMeta.length === 0 ? (
                                                   <tr>
                                                      <td colSpan={5} className="p-12 text-center text-faint italic text-sm">
                                                         {t("No resource packs selected. Click \"Add Packs\" to search!")}
                                                      </td>
                                                   </tr>
                                                ) : (
                                                   installedResourcePacksMeta.map((pack) => {
                                                      return (
                                                         <tr key={pack.id} className="hover:bg-hover-soft transition-colors group">
                                                            <td className="px-4 py-3">
                                                               <div className="w-10 h-10 bg-control rounded overflow-hidden shadow-inner flex items-center justify-center">
                                                                  {pack.icon_url ? <img src={pack.icon_url} className="w-full h-full object-cover" /> : <Layers className="w-5 h-5 text-faint" />}
                                                               </div>
                                                            </td>
                                                            <td className="px-4 py-3">
                                                               <div className="flex flex-col min-w-0">
                                                                  <span className="font-bold text-sm text-body truncate max-w-md" title={pack.name}>{pack.name}</span>
                                                                  <span className="text-[11px] text-faint truncate max-w-md">{pack.summary || t("No description available")}</span>
                                                               </div>
                                                            </td>
                                                            <td className="px-4 py-3">
                                                               <span className="text-[11px] font-bold bg-control px-2 py-0.5 rounded text-muted capitalize">{pack.provider}</span>
                                                            </td>
                                                            <td className="px-4 py-3 text-right">
                                                               <div className="flex justify-end gap-2 items-center">
                                                                  <a href={pack.url} target="_blank" rel="noopener noreferrer" aria-label={t("Open the page of {name}", { name: pack.name })} className="p-1.5 hover:text-strong text-faint"><ExternalLink className="w-4 h-4" /></a>
                                                                  <button
                                                                     aria-label={t("Remove {name}", { name: pack.name })}
                                                                     onClick={() => {
                                                                        const envKey = pack.provider === 'modrinth' ? 'RESOURCE_PACKS_MODRINTH' : 'RESOURCE_PACKS_CF';
                                                                        const current = (config.environment[envKey] || "").split(',').map(s => s.trim()).filter(Boolean);
                                                                        const newList = current.filter(x => x !== pack.id && x !== pack.requested_id).join(',');
                                                                        setConfig(prev => ({
                                                                           ...prev,
                                                                           environment: { ...prev.environment, [envKey]: newList }
                                                                        }));
                                                                     }}
                                                                     className="p-1.5 hover:text-danger text-faint"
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

                                    <div className="p-4 lg:p-6 bg-surface border-t border-line flex flex-wrap items-center justify-between gap-4">
                                       <div className="flex flex-col gap-1">
                                          <div className="flex items-center gap-2">
                                             <span className="text-[11px] font-bold text-faint uppercase tracking-widest pl-1">{t("Requirement Policy")}</span>
                                             <div className="flex bg-sunken rounded-md p-1 border border-line h-[32px]">
                                                <button
                                                   onClick={() => setConfig(prev => ({
                                                      ...prev,
                                                      environment: {
                                                         ...prev.environment,
                                                         RESOURCE_PACK_ENFORCE: "FALSE",
                                                         REQUIRE_RESOURCE_PACK: "FALSE"
                                                      }
                                                   }))}
                                                   className={`px-3 rounded text-[11px] font-bold transition-all ${String(config.environment["RESOURCE_PACK_ENFORCE"]).toUpperCase() !== "TRUE" && String(config.environment["REQUIRE_RESOURCE_PACK"]).toUpperCase() !== "TRUE" ? 'bg-control text-strong shadow-inner' : 'text-faint hover:text-soft'}`}
                                                >
                                                   {t("SUGGESTED")}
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
                                                   className={`px-3 rounded text-[11px] font-bold transition-all ${String(config.environment["RESOURCE_PACK_ENFORCE"]).toUpperCase() === "TRUE" || String(config.environment["REQUIRE_RESOURCE_PACK"]).toUpperCase() === "TRUE" ? 'bg-warn/20 text-warn border border-warn/30 shadow-inner' : 'text-faint hover:text-soft'}`}
                                                >
                                                   {t("REQUIRED")}
                                                </button>
                                             </div>
                                          </div>
                                          <span className="text-[11px] text-faint italic">{t("All selected packs will be automatically bundled and served to players via MCPacks.")}</span>
                                       </div>
                                       <div className="flex flex-col gap-2 phone:w-full md:min-w-[300px]">
                                          <label className="text-[11px] font-bold text-faint uppercase tracking-widest px-1">{t("Bundle Install Message")}</label>
                                          <input
                                             type="text"
                                             value={config.environment["RESOURCE_PACK_PROMPT"] || ""}
                                             onChange={(e) => setConfig(prev => ({ ...prev, environment: { ...prev.environment, RESOURCE_PACK_PROMPT: e.target.value } }))}
                                             className="bg-sunken border border-line px-3 py-1.5 rounded text-xs text-muted focus:outline-none focus:border-accent-line"
                                             placeholder={t("Message shown when players join")}
                                          />
                                       </div>
                                    </div>
                                 </div>
                              ) : (
                                 /* SEARCH / DOWNLOAD VIEW */
                                 <div className="flex flex-col h-full overflow-hidden">
                                    <div className="p-4 border-b border-line bg-surface flex items-center gap-4 shadow-sm">
                                       <button
                                          aria-label={t("Close search")}
                                          onClick={() => setResourcePackListView("list")}
                                          className="p-2 hover:bg-hover rounded-full transition-colors text-muted hover:text-strong"
                                       >
                                          <X className="w-5 h-5" />
                                       </button>
                                       <h3 className="text-xl font-bold flex items-center gap-2">
                                          {t("Search Resource Packs (Modrinth)")}
                                          {isResourcePackSearching && <RefreshCw className="w-4 h-4 animate-spin text-accent-text" />}
                                       </h3>
                                    </div>

                                    <div className="p-6 bg-surface border-b border-line flex flex-col gap-4">
                                       <div className="flex items-center gap-3">
                                          <div className="flex-1 relative group">
                                             <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-faint group-focus-within:text-accent-text transition-colors" />
                                             <input
                                                type="text"
                                                className="w-full bg-inset border border-line pl-10 pr-4 py-2 rounded focus:outline-none focus:border-accent-line text-sm transition-all"
                                                placeholder={t("Search for textures, packs, assets...")}
                                                value={resourcePackQuery}
                                                onChange={(e) => setResourcePackQuery(e.target.value)}
                                                onKeyDown={(e) => e.key === 'Enter' && handleResourcePackSearch(resourcePackQuery, resourcePackProvider)}
                                             />
                                          </div>

                                          <button
                                             onClick={() => handleResourcePackSearch(resourcePackQuery, resourcePackProvider)}
                                             className="px-6 py-2 bg-accent hover:bg-accent-hover text-on-solid rounded font-bold text-sm shadow-sm transition-all whitespace-nowrap"
                                          >
                                             {t("Search")}
                                          </button>
                                       </div>
                                    </div>

                                    <div className="flex-1 overflow-auto p-4 bg-panel">
                                       <div className="grid grid-cols-1 gap-2">
                                          {resourcePackSearchError ? (
                                             <div role="alert" className="flex flex-col items-center justify-center p-12 text-danger text-danger gap-2 text-center">
                                                <AlertCircle className="w-10 h-10" />
                                                <p className="text-sm font-medium">{t("Couldn't load resource packs")}</p>
                                                <p className="text-xs break-words max-w-md">{resourcePackSearchError}</p>
                                                {isCurseForgeKeyError(resourcePackSearchError) ? (
                                                   <button
                                                      type="button"
                                                      onClick={() => openSettings("curseforge")}
                                                      className="mt-2 px-3 py-1.5 rounded-lg bg-accent hover:bg-accent-hover text-on-solid font-bold text-xs"
                                                   >
                                                      {t("Open CurseForge settings")}
                                                   </button>
                                                ) : (
                                                   <button
                                                      type="button"
                                                      onClick={() => handleResourcePackSearch(resourcePackQuery, resourcePackProvider)}
                                                      className="mt-2 px-3 py-1.5 rounded-lg bg-accent hover:bg-accent-hover text-on-solid font-bold text-xs"
                                                   >
                                                      {t("Retry")}
                                                   </button>
                                                )}
                                             </div>
                                          ) : resourcePackResults.length === 0 ? (
                                             <div className="flex flex-col items-center justify-center p-12 text-faint">
                                                <Search className="w-12 h-12 mb-3" />
                                                <p className="text-sm font-medium text-center">{resourcePackQuery ? t("No packs found matching your query.") : t("Search for a pack above!")}</p>
                                             </div>
                                          ) : (
                                             resourcePackResults.map((res) => {
                                                const envKey = "RESOURCE_PACKS_MODRINTH";
                                                const currentList: string = config.environment[envKey] || "";
                                                const isAdded = currentList.split(',').map(s => s.trim()).includes(res.id);

                                                return (
                                                   <div key={res.id} className="flex gap-4 p-3 rounded-lg border border-line bg-surface hover:bg-hover-soft transition-colors group">
                                                      <div className="w-12 h-12 bg-control rounded overflow-hidden flex-shrink-0 shadow-inner">
                                                         {res.icon_url ? <img src={res.icon_url} alt="" className="w-full h-full object-cover" /> : <Layers className="w-full h-full p-2 text-faint" />}
                                                      </div>
                                                      <div className="flex-1 min-w-0">
                                                         <div className="flex items-center justify-between mb-0.5">
                                                            <h5 className="font-bold text-body truncate text-sm">{res.name}</h5>
                                                            <a href={res.url} target="_blank" rel="noopener noreferrer" className="text-faint hover:text-strong group-hover:block hidden"><ExternalLink className="w-3 h-3" /></a>
                                                         </div>
                                                         <p className="text-[11px] text-muted line-clamp-1 leading-relaxed mb-1">{res.summary}</p>
                                                         <div className="flex items-center justify-between">
                                                            <span className="text-[11px] text-faint font-mono">{rich("By <0/> • <1/> dl", [res.author, res.downloads.toLocaleString(locale())])}</span>
                                                            {isAdded ? (
                                                               <div className="flex items-center gap-1 text-ok text-[11px] font-bold bg-ok/10 px-2 py-0.5 rounded border border-ok/20 shadow-sm">
                                                                  <Check className="w-3 h-3" /> {t("Added")}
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
                                                                  className="flex items-center gap-1.5 px-4 py-1 bg-accent hover:bg-accent-hover text-on-solid rounded transition-all text-xs font-bold shadow-md"
                                                               >
                                                                  <Plus className="w-3.5 h-3.5" /> {t("Add")}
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
                              className="flex flex-col h-full bg-inset p-6 overflow-hidden relative select-none"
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
                                 <div className="absolute inset-0 z-40 bg-accent-line/20 border-2 border-dashed border-accent-line rounded-xl flex flex-col items-center justify-center pointer-events-none animate-in fade-in duration-150">
                                    <Upload className="w-12 h-12 text-accent-text mb-2" />
                                    <span className="text-lg font-bold text-strong">{t("Drop files to upload here")}</span>
                                    <span className="text-xs text-soft mt-1 max-w-full px-6 text-center break-all">{t("Uploading to: {folder}", { folder: currentFilePath === "." ? t("root") : currentFilePath })}</span>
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
                                    <h3 className="text-xl font-bold flex items-center gap-2 text-strong">
                                       <Folder className="w-6 h-6 text-warn" /> {isGlobalBrowser ? t("All Files") : t("Files")}
                                    </h3>
                                    {/* Breadcrumbs with Drop Targets */}
                                    <div className="flex items-center gap-1 text-xs text-muted mt-1 flex-wrap">
                                       <button type="button"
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
                                          className={`px-1.5 py-0.5 rounded cursor-pointer transition ${dragTargetFolder === "." ? 'bg-accent text-on-solid font-bold ring-2 ring-accent-line' : 'hover:bg-hover hover:text-strong'}`}
                                       >
                                          {isGlobalBrowser ? t("isopod") : t("root")}
                                       </button>
                                       {currentFilePath !== "." && currentFilePath.split('/').map((seg, i, arr) => {
                                          const segPath = arr.slice(0, i + 1).join('/');
                                          const isLast = i === arr.length - 1;
                                          return (
                                             <React.Fragment key={i}>
                                                <ChevronRight className="w-3.5 h-3.5 text-faint" />
                                                <button type="button"
                                                   aria-current={isLast ? "location" : undefined}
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
                                                   className={`px-1.5 py-0.5 rounded transition break-all ${isLast ? 'text-body font-semibold cursor-default' : 'cursor-pointer hover:bg-hover hover:text-strong'} ${dragTargetFolder === segPath ? 'bg-accent text-on-solid font-bold ring-2 ring-accent-line' : ''}`}
                                                >
                                                   {seg}
                                                </button>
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
                                          className="flex items-center gap-1.5 px-2.5 py-1.5 bg-raised hover:bg-hover-strong border border-line rounded text-xs text-soft transition"
                                          title={t("Go to parent directory")}
                                       >
                                          <ArrowLeft className="w-3.5 h-3.5" /> {t("Back")}
                                       </button>
                                    )}

                                    <button
                                       onClick={() => setInlineEditing({ type: "new_file", value: "" })}
                                       className="flex items-center gap-1.5 px-2.5 py-1.5 bg-raised hover:bg-hover-strong border border-line rounded text-xs text-soft hover:text-strong transition"
                                       title={t("New File")}
                                    >
                                       <FilePlus className="w-3.5 h-3.5 text-accent-text" /> {t("New File")}
                                    </button>

                                    <button
                                       onClick={() => setInlineEditing({ type: "new_folder", value: "" })}
                                       className="flex items-center gap-1.5 px-2.5 py-1.5 bg-raised hover:bg-hover-strong border border-line rounded text-xs text-soft hover:text-strong transition"
                                       title={t("New Folder")}
                                    >
                                       <FolderPlus className="w-3.5 h-3.5 text-warn" /> {t("New Folder")}
                                    </button>

                                    <button
                                       onClick={() => fileUploadInputRef.current?.click()}
                                       className="flex items-center gap-1.5 px-2.5 py-1.5 bg-raised hover:bg-hover-strong border border-line rounded text-xs text-soft hover:text-strong transition"
                                       title={t("Upload Files from OS")}
                                    >
                                       <Upload className="w-3.5 h-3.5 text-ok" /> {t("Upload")}
                                    </button>

                                    {fileClipboard && (
                                       <button
                                          onClick={handlePasteClipboard}
                                          className="flex items-center gap-1.5 px-2.5 py-1.5 bg-accent-line/10 hover:bg-accent-line/20 border border-accent-line/50 rounded text-xs text-accent-text font-semibold transition"
                                          title={t(fileClipboard.action === "cut" ? "Paste {n} items (cut)" : "Paste {n} items (copied)", { n: fileClipboard.files.length })}
                                       >
                                          <Clipboard className="w-3.5 h-3.5" /> {t("Paste ({n})", { n: fileClipboard.files.length })}
                                       </button>
                                    )}

                                    {/* Always there: if they came with the first click of a double-click, the list could move under the second (#403) */}
                                    <button
                                       disabled={selectedFileNames.length === 0}
                                       onClick={() => handleDownloadFilesOrFolders(selectedFileNames)}
                                       className="flex items-center gap-1.5 px-2.5 py-1.5 bg-raised hover:bg-hover-strong border border-line rounded text-xs text-soft hover:text-strong transition disabled:opacity-40 disabled:pointer-events-none"
                                       title={t("Download selected items")}
                                    >
                                       <Download className="w-3.5 h-3.5 text-info" /> {t("Download ({n})", { n: selectedFileNames.length })}
                                    </button>
                                    <button
                                       disabled={selectedFileNames.length === 0}
                                       onClick={() => {
                                          setFileClipboard({
                                             action: "cut",
                                             files: [...selectedFileNames],
                                             sourceDir: currentFilePath,
                                             instanceId: isGlobalBrowser ? null : selectedId
                                          });
                                       }}
                                       className="flex items-center gap-1.5 px-2.5 py-1.5 bg-raised hover:bg-hover-strong border border-line rounded text-xs text-soft hover:text-strong transition disabled:opacity-40 disabled:pointer-events-none"
                                       title={t("Cut selected items")}
                                    >
                                       <Scissors className="w-3.5 h-3.5" /> {t("Cut")}
                                    </button>
                                    <button
                                       disabled={selectedFileNames.length === 0}
                                       onClick={() => {
                                          setFileClipboard({
                                             action: "copy",
                                             files: [...selectedFileNames],
                                             sourceDir: currentFilePath,
                                             instanceId: isGlobalBrowser ? null : selectedId
                                          });
                                       }}
                                       className="flex items-center gap-1.5 px-2.5 py-1.5 bg-raised hover:bg-hover-strong border border-line rounded text-xs text-soft hover:text-strong transition disabled:opacity-40 disabled:pointer-events-none"
                                       title={t("Copy selected items")}
                                    >
                                       <Copy className="w-3.5 h-3.5" /> {t("Copy")}
                                    </button>
                                    <button
                                       disabled={selectedFileNames.length === 0}
                                       onClick={() => handleDeleteFilesOrFolders(selectedFileNames)}
                                       className="flex items-center gap-1.5 px-2.5 py-1.5 bg-danger/10 hover:bg-danger/20 border border-danger/40 rounded text-xs text-danger font-medium transition disabled:opacity-40 disabled:pointer-events-none"
                                       title={t("Delete selected items")}
                                    >
                                       <Trash2 className="w-3.5 h-3.5" /> {t("Delete ({n})", { n: selectedFileNames.length })}
                                    </button>

                                    <button
                                       onClick={() => fetchFileList(isGlobalBrowser ? null : selectedId, currentFilePath)}
                                       className="flex items-center justify-center p-2 bg-raised hover:bg-hover-strong border border-line rounded text-soft transition"
                                       title={t("Refresh file list")}
                                    >
                                       <RefreshCw className={`w-3.5 h-3.5 ${isFilesLoading ? 'animate-spin' : ''}`} />
                                    </button>
                                 </div>
                              </div>

                              {/* File Viewer or Table */}
                              {viewingFile && viewingFile.instanceId === (isGlobalBrowser ? null : selectedId) ? (
                                 <div className="flex flex-col flex-1 bg-console border border-line rounded-lg overflow-hidden animate-in slide-in-from-bottom-4 duration-300">
                                    <div className="px-4 py-2.5 bg-panel border-b border-line flex justify-between items-center gap-3">
                                       <div className="flex items-center gap-2 min-w-0">
                                          <FileText className="w-4 h-4 text-accent-text shrink-0" />
                                          <span className="text-sm font-bold text-soft truncate" title={viewingFile.name}>{viewingFile.name}</span>
                                          {viewingFile.content !== viewingFile.original && <span aria-label={t("Unsaved changes")} title={t("Unsaved changes")} className="text-warn">●</span>}
                                       </div>
                                       <div className="flex items-center gap-2 shrink-0">
                                          {!isGlobalBrowser && <button onClick={saveViewingFile} disabled={viewingFile.saving || viewingFile.content === viewingFile.original} className="px-2 py-1 rounded text-sm text-body hover:bg-hover disabled:opacity-40">
                                             {viewingFile.saving ? t("Saving…") : t("Save")}
                                          </button>}
                                          <button
                                             onClick={() => handleDownloadFilesOrFolders([viewingFile.name])}
                                             className="p-1 hover:bg-hover rounded text-muted hover:text-strong transition"
                                             title={t("Download file")}
                                          >
                                             <Download className="w-4 h-4" />
                                          </button>
                                          <button aria-label={t("Close file")} disabled={viewingFile.saving} onClick={async () => {
                                             if (viewingFile.content === viewingFile.original || await showConfirm(t("Discard unsaved changes?"), t("Unsaved Changes"), { confirmLabel: t("Discard"), cancelLabel: t("Keep editing"), destructive: true })) setViewingFile(null);
                                          }} className="p-1 hover:bg-hover rounded text-faint hover:text-strong transition">
                                             <X className="w-5 h-5" />
                                          </button>
                                       </div>
                                    </div>
                                    <FileEditor key={viewingFile.path} fileName={viewingFile.name} value={viewingFile.content} readOnly={isGlobalBrowser || !viewingFile.instanceId}
                                       onChange={content => setViewingFile(current => current && { ...current, content })}
                                       onSave={saveViewingFile} />
                                 </div>
                              ) : (
                                 <div
                                    className="flex-1 flex flex-col bg-panel/50 border border-line rounded-lg overflow-hidden shadow-2xl"
                                    onClick={(e) => {
                                       if (e.target === e.currentTarget) {
                                          setSelectedFileNames([]);
                                       }
                                    }}
                                 >
                                    {/* Table Header */}
                                    <div className="grid grid-cols-12 px-4 py-2.5 border-b border-line text-[11px] uppercase font-bold text-muted tracking-wider bg-surface items-center">
                                       <div className="col-span-1 flex items-center">
                                          <input
                                             type="checkbox"
                                             aria-label={t("Select all")}
                                             checked={fileList.length > 0 && selectedFileNames.length === fileList.length}
                                             onChange={(e) => {
                                                if (e.target.checked) {
                                                   setSelectedFileNames(fileList.map(f => f.name));
                                                } else {
                                                   setSelectedFileNames([]);
                                                }
                                             }}
                                             className="w-3.5 h-3.5 rounded bg-inset border-line-strong text-accent-text focus:ring-0 cursor-pointer"
                                          />
                                       </div>
                                       <div className="col-span-6 phone:col-span-8">{t("Name")}</div>
                                       <div className="col-span-2 phone:hidden">{t("Size")}</div>
                                       <div className="col-span-3 phone:sr-only">{t("Modified")}</div>
                                    </div>

                                    {/* Table Body */}
                                    <div
                                       ref={fileListRef}
                                       // Takes the focus when an opened folder has nothing else that can
                                       tabIndex={-1}
                                       role="region"
                                       aria-label={t("Files in this folder")}
                                       className="flex-1 overflow-auto max-h-[calc(85vh-250px)] scrollbar-custom"
                                       onClick={(e) => {
                                          if (e.target === e.currentTarget) {
                                             setSelectedFileNames([]);
                                          }
                                       }}
                                    >
                                       {/* Synthetic Inline Creation Row */}
                                       {inlineEditing && (inlineEditing.type === "new_file" || inlineEditing.type === "new_folder") && (
                                          <div className="grid grid-cols-12 px-4 py-2.5 border-b border-accent-line/40 bg-accent-line/10 items-center animate-in fade-in duration-150">
                                             <div className="col-span-1 flex items-center">
                                                {inlineEditing.type === "new_folder" ? (
                                                   <Folder className="w-4 h-4 text-warn fill-current" />
                                                ) : (
                                                   <FileText className="w-4 h-4 text-accent-text" />
                                                )}
                                             </div>
                                             <div className="col-span-6 flex items-center gap-2">
                                                <input aria-label={inlineEditing.type === "new_folder" ? t("Folder name") : t("File name")}
                                                   type="text"
                                                   autoFocus
                                                   placeholder={inlineEditing.type === "new_folder" ? t("Folder name...") : t("File name...")}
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
                                                   className="bg-sunken border border-accent-line rounded px-2 py-1 text-xs text-strong focus:outline-none w-full"
                                                />
                                             </div>
                                             <div className="col-span-5 text-faint text-[11px] italic">
                                                {t("Press Enter to save, Esc to cancel")}
                                             </div>
                                          </div>
                                       )}

                                       {isFilesLoading ? (
                                          <div className="flex flex-col items-center justify-center h-64 text-faint gap-3">
                                             <RefreshCw className="w-8 h-8 animate-spin text-accent-text" />
                                             <span className="text-sm font-medium">{t("Scanning directory...")}</span>
                                          </div>
                                       ) : filesError ? (
                                          <div role="alert" className="flex flex-col items-center justify-center h-64 text-danger text-danger gap-2 px-6 text-center">
                                             <AlertCircle className="w-10 h-10" />
                                             <p className="text-sm font-medium">{t("Couldn't load this folder")}</p>
                                             <p className="text-xs break-words max-w-md">{filesError}</p>
                                             <button
                                                type="button"
                                                onClick={() => fetchFileList(isGlobalBrowser ? null : selectedId, currentFilePath)}
                                                className="mt-2 px-3 py-1.5 rounded-lg bg-accent hover:bg-accent-hover text-on-solid font-bold text-xs"
                                             >
                                                {t("Retry")}
                                             </button>
                                          </div>
                                       ) : fileList.length === 0 && !inlineEditing ? (
                                          <div
                                             className="flex flex-col items-center justify-center h-64 text-faint gap-2"
                                             onContextMenu={(e) => {
                                                e.preventDefault();
                                                e.stopPropagation();
                                                setFileContextMenu({ x: e.clientX, y: e.clientY, target: null });
                                             }}
                                          >
                                             <Box className="w-10 h-10" />
                                             <span className="text-sm">{t("Empty folder")}</span>
                                             <span className="text-xs text-faint text-center">{t("Drag files here to upload or right-click to create")}</span>
                                          </div>
                                       ) : (
                                          fileList.map((file, i) => {
                                             const isText = ['.txt', '.log', '.properties', '.yml', '.yaml', '.json', '.conf', '.cfg', '.env', '.toml'].includes(file.ext);
                                             const isSelected = selectedFileNames.includes(file.name);
                                             const isEditingThis = inlineEditing?.type === "rename" && inlineEditing?.targetName === file.name;
                                             const folderFullPath = currentFilePath === "." ? file.name : `${currentFilePath}/${file.name}`;
                                             const isDropTarget = file.is_dir && dragTargetFolder === folderFullPath;
                                             const open = () => {
                                                const instanceId = isGlobalBrowser ? null : selectedId;
                                                if (file.is_dir) {
                                                   setSelectedFileNames([]);
                                                   fetchFileList(instanceId, folderFullPath);
                                                } else if (isText) {
                                                   handleOpenFile(instanceId, folderFullPath, file.name);
                                                }
                                             };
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
                                                   onDoubleClick={open}
                                                   tabIndex={isEditingThis ? undefined : 0}
                                                   onKeyDown={(e) => {
                                                      if (e.target !== e.currentTarget) return;
                                                      if (e.key === "Enter") {
                                                         if (file.is_dir) focusFileList.current = true;
                                                         open();
                                                      } else if (e.key === " ") {
                                                         setSelectedFileNames(prev => isSelected ? prev.filter(n => n !== file.name) : [...prev, file.name]);
                                                      } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                                                         const row = e.key === "ArrowDown" ? e.currentTarget.nextElementSibling : e.currentTarget.previousElementSibling;
                                                         (row as HTMLElement | null)?.focus();
                                                      } else return;
                                                      e.preventDefault();
                                                   }}
                                                   role="group"
                                                   aria-label={file.is_dir ? t(isSelected ? "{name}, folder, selected" : "{name}, folder", { name: file.name })
                                                      : t(isSelected ? "{name}, file, selected" : "{name}, file", { name: file.name })}
                                                   data-file-row
                                                   onContextMenu={(e) => {
                                                      e.preventDefault();
                                                      e.stopPropagation();
                                                      openFileMenu(file, e.clientX, e.clientY);
                                                   }}
                                                   className={`grid grid-cols-12 px-4 py-2.5 border-b border-line-soft transition-colors cursor-pointer group items-center ${
                                                      isDropTarget
                                                         ? 'bg-accent-line/20 ring-2 ring-inset ring-accent-line'
                                                         : isSelected
                                                         ? 'bg-accent-line/15 border-accent-line/30'
                                                         : 'hover:bg-strong/[0.04]'
                                                   } ${isCut ? 'opacity-40' : ''}`}
                                                >
                                                   {/* Checkbox */}
                                                   <div
                                                      className="col-span-1 flex items-center"
                                                      onClick={(e) => e.stopPropagation()}
                                                   >
                                                      <input
                                                         type="checkbox"
                                                         aria-label={t("Select {name}", { name: file.name })}
                                                         checked={isSelected}
                                                         onChange={(e) => {
                                                            if (e.target.checked) {
                                                               setSelectedFileNames(prev => [...prev, file.name]);
                                                            } else {
                                                               setSelectedFileNames(prev => prev.filter(n => n !== file.name));
                                                            }
                                                         }}
                                                         className="w-3.5 h-3.5 rounded bg-inset border-line-strong text-accent-text focus:ring-0 cursor-pointer"
                                                      />
                                                   </div>

                                                   {/* Name column */}
                                                   <div className="col-span-6 phone:col-span-8 flex items-center gap-2.5 min-w-0 pr-2">
                                                      {file.is_dir ? (
                                                         <Folder className="w-4 h-4 text-warn fill-current shrink-0" />
                                                      ) : (
                                                         <FileText className="w-4 h-4 text-muted shrink-0" />
                                                      )}

                                                      {isEditingThis ? (
                                                         <input aria-label={t("New name")}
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
                                                            className="bg-sunken border border-accent-line rounded px-1.5 py-0.5 text-xs text-strong focus:outline-none w-full"
                                                         />
                                                      ) : (
                                                         <span className={`text-sm truncate ${file.is_dir ? 'text-body font-medium' : 'text-soft font-normal'} group-hover:text-strong transition-colors`} title={file.name}>
                                                            {file.name}
                                                         </span>
                                                      )}

                                                      {isText && !isEditingThis && (
                                                         <button type="button" aria-label={t("View {name}", { name: file.name })}
                                                            onClick={(e) => {
                                                               e.stopPropagation();
                                                               const instanceId = isGlobalBrowser ? null : selectedId;
                                                               handleOpenFile(instanceId, folderFullPath, file.name);
                                                            }}
                                                            className="bg-accent-line/10 text-[11px] px-1.5 py-0.5 rounded text-accent-text font-bold border border-accent-line/30 hidden group-hover:block group-focus-within:block shrink-0 cursor-pointer hover:bg-accent hover:text-on-solid"
                                                         >
                                                            {t("VIEW")}
                                                         </button>
                                                      )}
                                                   </div>

                                                   {/* Size column */}
                                                   <div className="col-span-2 phone:hidden text-xs text-muted flex items-center">
                                                      {file.is_dir ? '--' : (file.size > 1024 * 1024 ? t("{size} MB", { size: decimal(file.size / (1024 * 1024)) }) : t("{size} KB", { size: decimal(file.size / 1024) }))}
                                                   </div>

                                                   {/* Modified column */}
                                                   <div className="col-span-3 text-xs text-faint flex items-center justify-between phone:justify-end md:pr-2">
                                                      <span className="phone:hidden">{new Date(file.modified * 1000).toLocaleString(locale(), { dateStyle: 'short', timeStyle: 'short' })}</span>
                                                      <div className="flex items-center gap-1">
                                                         <button
                                                            onClick={(e) => {
                                                               e.stopPropagation();
                                                               handleDownloadFilesOrFolders([file.name]);
                                                            }}
                                                            className="opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 pointer-coarse:opacity-100 p-1 hover:bg-hover rounded text-muted hover:text-strong transition"
                                                            title={t("Download")}
                                                            aria-label={t("Download {name}", { name: file.name })}
                                                         >
                                                            <Download className="w-3.5 h-3.5" />
                                                         </button>
                                                         <button
                                                            type="button"
                                                            onClick={(e) => {
                                                               e.stopPropagation();
                                                               const { left, bottom } = e.currentTarget.getBoundingClientRect();
                                                               openFileMenu(file, left, bottom);
                                                            }}
                                                            aria-label={t("Actions for {name}", { name: file.name })}
                                                            aria-haspopup="menu"
                                                            title={t("More actions")}
                                                            className="p-1 hover:bg-hover rounded text-muted hover:text-strong transition"
                                                         >
                                                            <MoreVertical className="w-3.5 h-3.5" />
                                                         </button>
                                                      </div>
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
                                 <Menu
                                       label={fileContextMenu.target ? t("Actions for {name}", { name: fileContextMenu.target.name }) : t("File actions")}
                                       x={fileContextMenu.x}
                                       y={fileContextMenu.y}
                                       onClose={() => setFileContextMenu(null)}
                                       className="bg-surface border border-line rounded-lg shadow-2xl py-1 text-xs text-body min-w-[170px] animate-in fade-in zoom-in-95 duration-100"
                                    >
                                    {fileContextMenu.target ? (
                                       <>
                                          {fileContextMenu.target.is_dir ? (
                                             <button
                                                role="menuitem"
                                                onClick={() => {
                                                   const newPath = currentFilePath === "." ? fileContextMenu.target.name : `${currentFilePath}/${fileContextMenu.target.name}`;
                                                   const instanceId = isGlobalBrowser ? null : selectedId;
                                                   setSelectedFileNames([]);
                                                   focusFileList.current = true;
                                                   fetchFileList(instanceId, newPath);
                                                   setFileContextMenu(null);
                                                }}
                                                className="w-full text-left px-3 py-1.5 hover:bg-accent hover:text-on-solid flex items-center gap-2 transition"
                                             >
                                                <Folder className="w-3.5 h-3.5 text-warn" /> {t("Open Folder")}
                                             </button>
                                          ) : (
                                             <button
                                                role="menuitem"
                                                onClick={() => {
                                                   const newPath = currentFilePath === "." ? fileContextMenu.target.name : `${currentFilePath}/${fileContextMenu.target.name}`;
                                                   const instanceId = isGlobalBrowser ? null : selectedId;
                                                   handleOpenFile(instanceId, newPath, fileContextMenu.target.name);
                                                   setFileContextMenu(null);
                                                }}
                                                className="w-full text-left px-3 py-1.5 hover:bg-accent hover:text-on-solid flex items-center gap-2 transition"
                                             >
                                                <FileText className="w-3.5 h-3.5 text-accent-text" /> {t("View Content")}
                                             </button>
                                          )}

                                          <button
                                             role="menuitem"
                                             onClick={() => {
                                                const targets = selectedFileNames.includes(fileContextMenu.target.name)
                                                   ? selectedFileNames
                                                   : [fileContextMenu.target.name];
                                                handleDownloadFilesOrFolders(targets);
                                                setFileContextMenu(null);
                                             }}
                                             className="w-full text-left px-3 py-1.5 hover:bg-accent hover:text-on-solid flex items-center gap-2 transition"
                                          >
                                             <Download className="w-3.5 h-3.5 text-info" /> {t("Download")}
                                          </button>

                                          <div className="h-[1px] bg-control my-1" />

                                          <button
                                             role="menuitem"
                                             onClick={() => {
                                                setInlineEditing({
                                                   type: "rename",
                                                   targetName: fileContextMenu.target.name,
                                                   value: fileContextMenu.target.name
                                                });
                                                setFileContextMenu(null);
                                             }}
                                             className="w-full text-left px-3 py-1.5 hover:bg-accent hover:text-on-solid flex items-center gap-2 transition"
                                          >
                                             <Edit className="w-3.5 h-3.5 text-muted" /> {t("Rename (F2)")}
                                          </button>

                                          <button
                                             role="menuitem"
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
                                             className="w-full text-left px-3 py-1.5 hover:bg-accent hover:text-on-solid flex items-center gap-2 transition"
                                          >
                                             <Scissors className="w-3.5 h-3.5 text-muted" /> {t("Cut (Ctrl+X)")}
                                          </button>

                                          <button
                                             role="menuitem"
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
                                             className="w-full text-left px-3 py-1.5 hover:bg-accent hover:text-on-solid flex items-center gap-2 transition"
                                          >
                                             <Copy className="w-3.5 h-3.5 text-muted" /> {t("Copy (Ctrl+C)")}
                                          </button>

                                          <div className="h-[1px] bg-control my-1" />

                                          <button
                                             role="menuitem"
                                             onClick={() => {
                                                const targets = selectedFileNames.includes(fileContextMenu.target.name)
                                                   ? selectedFileNames
                                                   : [fileContextMenu.target.name];
                                                handleDeleteFilesOrFolders(targets);
                                                setFileContextMenu(null);
                                             }}
                                             className="w-full text-left px-3 py-1.5 hover:bg-danger-solid-hover hover:text-on-solid text-danger flex items-center gap-2 transition"
                                          >
                                             <Trash2 className="w-3.5 h-3.5" /> {t("Delete (Del)")}
                                          </button>
                                       </>
                                    ) : (
                                       <>
                                          <button
                                             role="menuitem"
                                             onClick={() => {
                                                setInlineEditing({ type: "new_file", value: "" });
                                                setFileContextMenu(null);
                                             }}
                                             className="w-full text-left px-3 py-1.5 hover:bg-accent hover:text-on-solid flex items-center gap-2 transition"
                                          >
                                             <FilePlus className="w-3.5 h-3.5 text-accent-text" /> {t("New File")}
                                          </button>

                                          <button
                                             role="menuitem"
                                             onClick={() => {
                                                setInlineEditing({ type: "new_folder", value: "" });
                                                setFileContextMenu(null);
                                             }}
                                             className="w-full text-left px-3 py-1.5 hover:bg-accent hover:text-on-solid flex items-center gap-2 transition"
                                          >
                                             <FolderPlus className="w-3.5 h-3.5 text-warn" /> {t("New Folder")}
                                          </button>

                                          <button
                                             role="menuitem"
                                             onClick={() => {
                                                fileUploadInputRef.current?.click();
                                                setFileContextMenu(null);
                                             }}
                                             className="w-full text-left px-3 py-1.5 hover:bg-accent hover:text-on-solid flex items-center gap-2 transition"
                                          >
                                             <Upload className="w-3.5 h-3.5 text-ok" /> {t("Upload Files...")}
                                          </button>

                                          {fileClipboard && (
                                             <button
                                                role="menuitem"
                                                onClick={() => {
                                                   handlePasteClipboard();
                                                   setFileContextMenu(null);
                                                }}
                                                className="w-full text-left px-3 py-1.5 hover:bg-accent hover:text-on-solid flex items-center gap-2 transition"
                                             >
                                                <Clipboard className="w-3.5 h-3.5 text-soft" /> {t("Paste ({n})", { n: fileClipboard.files.length })}
                                             </button>
                                          )}

                                          <div className="h-[1px] bg-control my-1" />

                                          <button
                                             role="menuitem"
                                             onClick={() => {
                                                setSelectedFileNames(fileList.map(f => f.name));
                                                setFileContextMenu(null);
                                             }}
                                             className="w-full text-left px-3 py-1.5 hover:bg-accent hover:text-on-solid flex items-center gap-2 transition"
                                          >
                                             <Check className="w-3.5 h-3.5" /> {t("Select All (Ctrl+A)")}
                                          </button>

                                          <button
                                             role="menuitem"
                                             onClick={() => {
                                                fetchFileList(isGlobalBrowser ? null : selectedId, currentFilePath);
                                                setFileContextMenu(null);
                                             }}
                                             className="w-full text-left px-3 py-1.5 hover:bg-accent hover:text-on-solid flex items-center gap-2 transition"
                                          >
                                             <RefreshCw className="w-3.5 h-3.5" /> {t("Refresh")}
                                          </button>
                                       </>
                                    )}
                                 </Menu>
                              )}

                              {/* Conflict Modal */}
                              {fileConflictModal && (
                                 <div className="fixed inset-0 z-50 flex items-center justify-center bg-overlay animate-in fade-in duration-200">
                                    <DialogPanel role="alertdialog" labelledBy="file-conflict-title" describedBy="file-conflict-message" className="bg-surface border border-line rounded-xl p-6 max-w-md w-full shadow-2xl space-y-4">
                                       <div className="flex items-center gap-3 text-warn">
                                          <AlertCircle className="w-6 h-6 shrink-0" />
                                          <h4 id="file-conflict-title" className="text-lg font-bold text-strong">{fileConflictModal.title}</h4>
                                       </div>
                                       <p id="file-conflict-message" className="text-xs text-soft whitespace-pre-line leading-relaxed">
                                          {fileConflictModal.message}
                                       </p>
                                       <div className="flex justify-end gap-2 pt-2">
                                          <button
                                             onClick={() => fileConflictModal.onResolve("cancel")}
                                             className="px-3 py-1.5 bg-control hover:bg-hover-strong rounded text-xs text-soft transition"
                                          >
                                             {t("Cancel")}
                                          </button>
                                          <button
                                             onClick={() => fileConflictModal.onResolve("rename_new")}
                                             className="px-3 py-1.5 bg-accent-line/10 hover:bg-accent-line/20 border border-accent-line/40 rounded text-xs text-accent-text font-semibold transition"
                                          >
                                             {t("Keep Both (Auto-Rename)")}
                                          </button>
                                          <button
                                             onClick={() => fileConflictModal.onResolve("overwrite")}
                                             className="px-3 py-1.5 bg-danger-solid hover:bg-danger-solid-hover rounded text-xs text-on-solid font-semibold transition shadow-md"
                                          >
                                             {t("Overwrite")}
                                          </button>
                                       </div>
                                    </DialogPanel>
                                 </div>
                              )}
                           </div>
                        )}

                        {shownTab === "config" && (
                           <div className="flex flex-col h-full p-4 md:p-8 overflow-auto">
                              <div className="max-w-4xl w-full mx-auto">
                                 <div className="flex items-center gap-3 mb-6">
                                    <Settings className="w-6 h-6 text-accent-text" />
                                    <h3 className="text-xl font-bold">{t("Configuration")}</h3>
                                 </div>

                                 <div className="space-y-6">
                                    {config.port != null && <label className="flex items-center gap-4 text-sm font-bold">{t("Server port")}
                                       <input type="number" value={config.port || ""} className="bg-sunken border border-line p-2 rounded"
                                          onChange={e => setConfig(prev => ({ ...prev, port: Number(e.target.value) }))} />
                                    </label>}
                                    {config.port != null && <PortRangeWarning port={config.port} bedrock={editingBedrock} />}
                                    {!editingBedrock && selectedId && <ServerHostnameField key={`hostname-${selectedId}`} instanceId={selectedId} covered={isSettingsModalOpen} onOpenSettings={isAdmin ? () => openSettings("hostnames") : undefined} />}
                                    {!editingBedrock && (
                                       <div className="bg-surface border border-line rounded-lg p-4 flex phone:flex-col items-start justify-between gap-4">
                                          <div>
                                             <label className="text-sm font-bold text-strong">{t("RAM")}</label>
                                             <p className="text-xs text-faint">
                                                {editingPumpkin ? t("Memory for the Minecraft server. Pumpkin needs far less than a Java server.") : t("Memory for the Minecraft server (Java heap). Modpacks need more than vanilla; too little and the server runs out of memory while loading mods.")} {t("Takes effect the next time the server starts.")}
                                             </p>
                                          </div>
                                          <div className="shrink-0 max-w-sm phone:max-w-full">
                                             <MemoryPicker
                                                instanceId={selectedInstance?.id}
                                                value={config.environment.MAX_MEMORY || config.environment.MEMORY || ""}
                                                onChange={(m) => setConfig(prev => ({ ...prev, environment: { ...prev.environment, MEMORY: m, ...(prev.environment.MAX_MEMORY ? { MAX_MEMORY: m } : {}) } }))}
                                                advice={instanceMemoryAdvice}
                                             />
                                          </div>
                                       </div>
                                    )}
                                    {!editingBedrock && !editingPumpkin && (
                                       <JavaOptions
                                          key={selectedId}
                                          environment={config.environment}
                                          onChange={(update) => setConfig(prev => ({ ...prev, environment: update(prev.environment) }))}
                                       />
                                    )}
                                    <div className="bg-surface border border-line rounded-lg p-4 flex phone:flex-col items-center phone:items-start justify-between gap-4">
                                       <div>
                                          <label htmlFor="restart-policy" className="text-sm font-bold text-strong">{t("Restart automatically")}</label>
                                          <p className="text-xs text-faint">
                                             {t("If the server crashes 3 times within 2 minutes, or fails to start 3 times in a row, Isopod stops it instead of restarting it again. Takes effect the next time the server starts.")}
                                          </p>
                                       </div>
                                       <select
                                          id="restart-policy"
                                          value={config.restart_policy || "always"}
                                          onChange={(e) => setConfig(prev => ({ ...prev, restart_policy: e.target.value }))}
                                          className="bg-sunken border border-line p-2 rounded text-sm text-body focus:outline-none focus:border-accent-line"
                                       >
                                          <option value="always">{t("Always (also after a reboot)")}</option>
                                          <option value="on-failure">{t("Only after a crash")}</option>
                                          <option value="never">{t("Never")}</option>
                                       </select>
                                    </div>

                                    {!editingBedrock && !editingPumpkin && (
                                       <div className="bg-surface border border-line rounded-lg p-4 flex items-center justify-between gap-4">
                                          <div>
                                             <label htmlFor="auto-pause" className="text-sm font-bold text-strong">{t("Sleep when empty")}</label>
                                             <p className="text-xs text-faint">
                                                {t("Pauses the server after nobody has been online for a while, so it stops using CPU. The first player to connect (or refresh their server list) wakes it within a few seconds. Takes effect the next time the server starts.")}
                                             </p>
                                          </div>
                                          <div className="flex items-center gap-3 shrink-0">
                                             {autoPauseOn && (
                                                <label className="flex items-center gap-2 text-xs text-muted">
                                                   {t("after")}
                                                   <input
                                                      type="number"
                                                      min={1}
                                                      aria-label={t("Minutes before sleeping")}
                                                      value={autoPauseMinutes}
                                                      onChange={(e) => setConfig(prev => ({
                                                         ...prev,
                                                         environment: { ...prev.environment, AUTOPAUSE_TIMEOUT_EST: String(Math.max(1, Math.round(Number(e.target.value) || 1)) * 60) }
                                                      }))}
                                                      className="w-16 bg-sunken border border-line p-2 rounded text-sm text-body focus:outline-none focus:border-accent-line"
                                                   />
                                                   {t("min")}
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
                                                className="w-4 h-4 accent-accent-line"
                                             />
                                          </div>
                                       </div>
                                    )}

                                    <section aria-labelledby="environment-heading" className="bg-surface border border-line rounded-lg overflow-hidden">
                                       <div className="px-4 py-2.5 bg-raised border-b border-line space-y-1">
                                          <h4 id="environment-heading" className="text-sm font-bold text-strong">{t("Advanced: environment variables")}</h4>
                                          <p className="text-xs text-muted">
                                             {t("The values the server's container starts with. Wrong ones can keep it from starting, so use the other tabs where they have the setting.")}
                                          </p>
                                       </div>
                                       <div className="p-4 space-y-3">
                                          {Object.entries(config.environment).map(([k, v]) => (
                                             <div key={k} className="flex gap-2">
                                                <input aria-label={t("Variable name")}
                                                   type="text"
                                                   readOnly
                                                   value={k}
                                                   className="flex-[0.4] bg-inset border border-line p-2 rounded text-xs font-mono text-accent-text focus:outline-none"
                                                />
                                                <input
                                                   type="text"
                                                   aria-label={t("Value of {name}", { name: k })}
                                                   value={v}
                                                   onChange={(e) => setConfig(prev => ({
                                                      ...prev,
                                                      environment: { ...prev.environment, [k]: e.target.value }
                                                   }))}
                                                   className="flex-1 bg-sunken border border-line p-2 rounded text-xs font-mono text-body focus:outline-none focus:border-accent-line"
                                                />
                                             </div>
                                          ))}
                                       </div>
                                    </section>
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

                     // Until the settings are loaded, config is another server's or empty; the status says what it knows
                     const env = configLoaded ? config.environment || {} : null;
                     const version = env ? env["VERSION"] || status?.version || t("Unknown") : status?.version || "";
                     const type = env ? serverTypeName(env["TYPE"] || "", env["ISOPOD_MODPACK_LOADER"]) : status?.type ? serverTypeName(status.type, status.modpack_loader || undefined) : t("Loading…");

                     return (
                        <div role="region" aria-label={t("Server controls")} className="bg-inset border-t border-line px-5 py-2.5 flex flex-col gap-2 select-none shadow-2xl z-20">
                           {/* Progress Bar Section (Visible during Starting, Stopping, or Restarting) */}
                           {showProgress && (
                              <div className="w-full bg-sunken border border-line-soft rounded-lg p-2.5 flex flex-col gap-1.5 shadow-inner animate-in fade-in slide-in-from-bottom-1 duration-200">
                                 <div className="flex justify-between items-center text-[11px] font-mono">
                                    <div className="flex items-center gap-2">
                                       <Loader className={`w-3.5 h-3.5 anim-spin-stepped ${isStopping ? 'text-warn' : 'text-accent-text'}`} />
                                       <span className={`font-semibold ${isStopping ? 'text-warn' : 'text-body'}`}>
                                          {fromBackend(status?.startup_status) || (isStopping ? t("Stopping server...") : t("Starting server..."))}
                                       </span>
                                    </div>
                                    {!!pct && (
                                       <span className="font-bold text-soft bg-surface px-2 py-0.5 rounded border border-line text-[11px]">
                                          {pct}%
                                       </span>
                                    )}
                                 </div>
                                 <ServerProgressBar
                                    percent={pct}
                                    trackClassName="bg-track h-1.5"
                                    fillClassName={isStopping
                                       ? 'bg-warn-mark shadow-[0_0_8px_rgba(245,158,11,0.5)]'
                                       : 'bg-info-mark shadow-[0_0_8px_rgba(62,142,208,0.5)]'}
                                 />
                              </div>
                           )}

                           {/* Status Bar Controls & Metadata */}
                           <div className="flex items-center justify-between flex-wrap gap-3">
                              {/* Left: Server Status & Metadata. A low window has no room for a second line. */}
                              <div className="flex items-center gap-3 max-w-full overflow-x-auto [@media(height>=40rem)]:flex-wrap">
                                 {/* Status Badge */}
                                 <div className={`flex items-center gap-2 px-3 py-1 rounded-full border text-xs font-bold transition-colors ${isPaused
                                       ? 'bg-info/10 border-info/30 text-info'
                                       : isReady
                                       ? 'bg-ok/10 border-ok/30 text-ok'
                                       : isRunning
                                          ? 'bg-warn/10 border-warn/30 text-warn'
                                          : isStopping
                                             ? 'bg-danger/10 border-danger/30 text-danger'
                                             : 'bg-control border-line-strong text-muted'
                                    }`}>
                                    <span className="relative flex h-2 w-2">
                                       {isReady && !isPaused && (
                                          <span className="anim-ping-once absolute inline-flex h-full w-full rounded-full bg-ok-mark" />
                                       )}
                                       <span className={`relative inline-flex rounded-full h-2 w-2 ${isPaused ? 'bg-info-mark' : isReady ? 'bg-ok-mark' : (isRunning ? 'bg-warn-mark anim-pulse-stepped' : 'bg-faint')
                                          }`} />
                                    </span>
                                    <span>
                                       {connectionLost ? t("UNKNOWN") : !isRunning
                                          ? (isStopping ? t("STOPPING...") : (showsCrash(status?.crash) ? crashLabel(status.crash).toUpperCase() : t("OFFLINE")))
                                          : (isPaused ? t("SLEEPING") : isReady ? t("ONLINE") : (fromBackend(status?.startup_status) || t("STARTING...")))}
                                    </span>
                                 </div>

                                 {/* Version & Loader Pill */}
                                 <div data-testid="server-type" className="hidden sm:flex items-center gap-1.5 px-2.5 py-1 rounded bg-surface border border-line text-[11px] text-soft font-mono">
                                    <span className="text-faint font-bold">{type}</span>
                                    <span className="text-soft">{version}</span>
                                 </div>

                                 {addressInfo && <ServerAddresses variant="pills" info={addressInfo} copiedId={copiedId} onCopy={copyToClipboard} onSetLan={isAdmin ? setLanAddress : undefined} />}
                              </div>

                              {/* Right: Quick Action Controls */}
                              <div className="flex flex-wrap justify-end items-center gap-2 ml-auto whitespace-nowrap">
                                 {editTab !== "logs" && tabOpen(selectedInstance.id, "logs") && (
                                    <button
                                       onClick={() => setEditTab("logs")}
                                       className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-surface hover:bg-hover text-soft hover:text-strong font-semibold text-xs border border-line transition-all"
                                       title={t("Switch to live Minecraft logs")}
                                    >
                                       <Terminal className="w-3.5 h-3.5 text-accent-text" />
                                       <span>{t("Console")}</span>
                                    </button>
                                 )}

                                 {!can(selectedInstance.id, "control") ? null : !isRunning ? (
                                    <button
                                       onClick={(e) => handleStart(selectedInstance.id, e)}
                                       disabled={connectionLost}
                                       className="flex items-center gap-1.5 px-4 py-1.5 rounded-lg bg-ok-solid hover:bg-ok-solid-hover text-on-solid font-bold text-xs shadow-md shadow-ok/20 transition-all disabled:opacity-40 disabled:pointer-events-none"
                                    >
                                       <Play className="w-3.5 h-3.5 fill-current" />
                                       <span>{t("Start")}</span>
                                    </button>
                                 ) : (
                                    <>
                                       <button
                                          onClick={() => handleRestart(selectedInstance.id)}
                                          className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-raised hover:bg-hover text-body font-bold text-xs border border-line transition-all"
                                          title={t("Stops the server safely, then starts it again")}
                                       >
                                          <RotateCcw className="w-3.5 h-3.5 text-muted" />
                                          <span>{t("Restart")}</span>
                                       </button>
                                       <button
                                          onClick={(e) => handleStop(selectedInstance.id, e)}
                                          className="flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-warn-solid hover:bg-warn-solid-hover text-on-solid font-bold text-xs shadow-md shadow-warn/20 transition-all"
                                          title={t("Saves the world, then stops the server")}
                                       >
                                          <Square className="w-3.5 h-3.5 fill-current" />
                                          <span>{t("Stop")}</span>
                                       </button>
                                       <button
                                          onClick={(e) => handleKill(selectedInstance.id, e)}
                                          className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-danger/10 hover:bg-danger/20 text-danger hover:text-danger font-bold text-xs border border-danger/40 transition-all"
                                          title={t("Powers the server off at once without saving. Use only if it's stuck")}
                                       >
                                          <Skull className="w-3.5 h-3.5" />
                                          <span>{t("Force Kill")}</span>
                                       </button>
                                    </>
                                 )}
                              </div>
                           </div>
                        </div>
                     );
                  })()}
               </EditorFrame>
            </div>
         )}
         {isVersionModalOpen && (
            <div onMouseDown={onBackdrop(() => setIsVersionModalOpen(false))} className="absolute inset-0 z-[60] flex items-center justify-center bg-overlay p-6 phone:p-0">
               <DialogPanel labelledBy="version-dialog-title" className="bg-panel border border-line rounded-xl shadow-2xl w-full max-w-2xl max-h-full phone:h-full phone:max-h-none phone:max-w-none phone:rounded-none phone:border-0 flex flex-col overflow-hidden animate-in fade-in zoom-in duration-200">
                  <div className="shrink-0 p-6 border-b border-line flex justify-between items-center bg-surface">
                     <div className="flex items-center gap-3">
                        <Database className="w-6 h-6 text-accent-text" />
                        <h3 id="version-dialog-title" className="text-xl font-bold text-strong">{t("Change Minecraft Version")}</h3>
                     </div>
                     <button onClick={() => setIsVersionModalOpen(false)} aria-label={t("Close")} className="text-faint hover:text-strong transition">
                        <X className="w-6 h-6" />
                     </button>
                  </div>

                  <div className="p-4 md:p-8 space-y-8 overflow-y-auto min-h-0">
                     <div className="flex items-center justify-center gap-8 py-4">
                        <div className="flex flex-col items-center gap-2">
                           <span className="text-[11px] font-bold text-faint uppercase tracking-widest">{t("Current")}</span>
                           <div className="px-4 py-2 bg-raised rounded border border-line font-mono text-accent-text font-bold shadow-inner">
                              {config.environment["VERSION"] || t("latest")}
                           </div>
                        </div>
                        <ChevronRight className="w-6 h-6 text-faint mt-6" />
                        <div className="flex flex-col items-center gap-2">
                           <span className="text-[11px] font-bold text-ok uppercase tracking-widest">{t("Target")}</span>
                           <div className="px-4 py-2 bg-ok/10 rounded border border-ok/30 font-mono text-ok font-bold shadow-lg">
                              {pendingVersion}
                           </div>
                        </div>
                     </div>

                     <div className="space-y-4">
                        <button type="button" role="checkbox" aria-checked={updateLoader} className="w-full text-left flex items-center gap-3 p-4 rounded-lg bg-surface border border-line hover:border-accent-line/40 transition-colors cursor-pointer group" onClick={() => setUpdateLoader(!updateLoader)}>
                           <div className={`w-5 h-5 rounded border-2 flex items-center justify-center transition-all ${updateLoader ? 'bg-accent border-accent-line' : 'border-line-strong group-hover:border-line-strong'}`}>
                              {updateLoader && <Check className="w-3.5 h-3.5 text-strong" />}
                           </div>
                           <div className="flex-1">
                              <p className="text-sm font-bold text-body">{isPluginServer ? t("Automatically update the server software") : t("Automatically update the mod loader")}</p>
                              <p className="text-xs text-faint">{isPluginServer ? t("Pick the latest recommended build for {version}", { version: pendingVersion }) : t("Pick the latest recommended loader for {version}", { version: pendingVersion })}</p>
                           </div>
                        </button>

                        <button type="button" role="checkbox" aria-checked={updateMods} className="w-full text-left flex items-center gap-3 p-4 rounded-lg bg-surface border border-line hover:border-accent-line/40 transition-colors cursor-pointer group" onClick={() => setUpdateMods(!updateMods)}>
                           <div className={`w-5 h-5 rounded border-2 flex items-center justify-center transition-all ${updateMods ? 'bg-accent border-accent-line' : 'border-line-strong group-hover:border-line-strong'}`}>
                              {updateMods && <Check className="w-3.5 h-3.5 text-strong" />}
                           </div>
                           <div className="flex-1">
                              <p className="text-sm font-bold text-body">{modText("Disable incompatible mods")}</p>
                              <p className="text-xs text-faint">{modText("Check compatibility and keep only working mods.")}</p>
                           </div>
                        </button>
                     </div>

                     {isCheckingCompatibility ? (
                        <div className="flex flex-col items-center justify-center p-4 md:p-8 bg-surface border border-dashed border-line rounded-lg gap-3">
                           <RefreshCw className="w-8 h-8 text-accent-text animate-spin" />
                           <p className="text-sm text-muted font-medium">{modText("Checking mod compatibility with {version}...", { version: pendingVersion })}</p>
                        </div>
                     ) : (
                        <div className="space-y-4 animate-in slide-in-from-top-2 duration-300">
                           {compatibilityUnknown && (
                              <div role="alert" className="p-5 bg-warn/10 border border-warn/30 rounded-lg space-y-3">
                                 <div className="flex items-center gap-2 text-warn text-warn font-bold">
                                    <AlertCircle className="w-5 h-5 shrink-0" />
                                    <span>{compatibilityError ? modText("Couldn't check mod compatibility") : modText("Couldn't check {count} of your mods", { count: compatibility.unchecked.length })}</span>
                                 </div>
                                 <p className="text-xs text-muted leading-relaxed break-words">
                                    {compatibilityError && <>{compatibilityError.replace(/\.$/, "")}. </>}
                                    {compatibilityError ? modText("If you continue, all your mods are kept, but they may not work on {version}.", { version: pendingVersion }) : modText("If you continue, these mods are kept, but they may not work on {version}.", { version: pendingVersion })}
                                 </p>
                                 {compatibility.unchecked.length > 0 && (
                                    <div className="flex flex-wrap gap-2">
                                       {compatibility.unchecked.map((m: any) => (
                                          <span key={`${m.provider}:${m.id}`} className="text-[11px] px-2 py-1 bg-warn/20 text-warn text-warn rounded-md font-bold">{m.name || m.id}</span>
                                       ))}
                                    </div>
                                 )}
                                 <button type="button" onClick={() => handleVersionClick(pendingVersion)} className="px-3 py-1.5 rounded bg-control hover:bg-hover-strong text-body font-bold text-xs">
                                    {t("Check again")}
                                 </button>
                              </div>
                           )}

                           {compatibility.incompatible.length > 0 && (
                              <div className="p-5 bg-danger/10 border border-danger/30 rounded-lg space-y-3 shadow-[0_0_20px_rgba(239,68,68,0.1)]">
                                 <div className="flex items-center gap-2 text-danger font-bold">
                                    <AlertCircle className="w-5 h-5" />
                                    <span>{compatibility.incompatible.length === 1 ? modText("1 mod is incompatible") : modText("{count} mods are incompatible", { count: compatibility.incompatible.length })}</span>
                                 </div>
                                 <p className="text-xs text-muted leading-relaxed">
                                    {rich(modText("These mods don't seem to have a version for <0>{version}</0> yet. If you proceed, they will be <1>automatically disabled</1> to prevent server crashes."), [<span className="font-bold text-strong" />, <span className="text-danger font-bold uppercase underline" />], { version: pendingVersion })}
                                 </p>
                                 <div className="flex flex-wrap gap-2 pt-2">
                                    {compatibility.incompatible.map((m: any) => (
                                       <span key={`${m.provider}:${m.id}`} className="text-[11px] px-2 py-1 bg-danger/20 text-danger rounded-md border border-danger/20 font-bold">
                                          {m.name || m.id}
                                       </span>
                                    ))}
                                 </div>
                              </div>
                           )}

                           {compatibility.compatible.length > 0 && (
                              <div className="flex items-center gap-2 text-ok text-xs font-bold px-1">
                                 <Check className="w-4 h-4" />
                                 <span>{compatibility.compatible.length === 1 ? modText("1 mod is compatible") : modText("{count} mods are compatible", { count: compatibility.compatible.length })}</span>
                              </div>
                           )}

                           {compatibility.incompatible.length === 0 && compatibility.compatible.length === 0 && !compatibilityUnknown && updateMods && (
                              <p className="text-xs text-faint italic text-center py-4">{modText("No mods to check.")}</p>
                           )}
                        </div>
                     )}
                  </div>

                  <div className="shrink-0 p-6 bg-surface border-t border-line flex gap-3">
                     <button
                        onClick={() => setIsVersionModalOpen(false)}
                        className="flex-1 px-4 py-3 bg-control hover:bg-hover-strong text-soft font-bold rounded-lg transition-all"
                     >
                        {t("Cancel")}
                     </button>
                     <button
                        onClick={applyVersionChange}
                        disabled={isCheckingCompatibility}
                        className={`flex-[1.5] px-4 py-3 bg-accent hover:bg-accent-hover text-on-solid font-bold rounded-lg shadow-xl shadow-accent-line/10 transition-all ${isCheckingCompatibility ? 'opacity-50 cursor-not-allowed' : ''}`}
                     >
                        {compatibilityUnknown && !isCheckingCompatibility ? t("Continue anyway") : t("Change to {pendingVersion}", { pendingVersion })}
                     </button>
                  </div>
               </DialogPanel>
            </div>
         )}

         {deleteTarget && (
            <DeleteServerDialog
               id={deleteTarget}
               name={instances.find(i => i.id === deleteTarget)?.name || deleteTarget}
               onExport={() => { const id = deleteTarget; setDeleteTarget(null); if (id) handleExport(id); }}
               onCancel={() => setDeleteTarget(null)}
               onDelete={(permanent) => handleDelete(deleteTarget, permanent)}
            />
         )}

         {isSettingsModalOpen && (
            <div onMouseDown={onBackdrop(closeSettings)} className="absolute inset-0 z-[110] flex items-center justify-center bg-overlay p-6 phone:p-0">
               <DialogPanel labelledBy="settings-title" className="bg-surface border border-line rounded-xl shadow-2xl w-full max-w-4xl h-[70vh] phone:h-full phone:max-h-none phone:max-w-none phone:rounded-none phone:border-0 flex flex-col overflow-hidden animate-in fade-in zoom-in duration-200 text-body">
                  {/* Header */}
                  <div className="px-6 phone:px-3 py-5 phone:py-2 border-b border-line bg-raised flex justify-between items-center">
                     <div className="flex items-center gap-3">
                        <div className="p-2 bg-accent-line/10 rounded-lg text-accent-text">
                           <Settings className="w-6 h-6" />
                        </div>
                        <div>
                           <h2 id="settings-title" className="text-xl font-bold text-strong">{t("Application Settings")}</h2>
                           {isAdmin && <p className="text-[11px] text-faint uppercase tracking-widest font-bold mt-0.5 phone:hidden">{t("Global Configuration & Defaults")}</p>}
                        </div>
                     </div>
                     <div className="flex items-center gap-2">
                        <HelpButton topic={`settings-${settingsTab}`} className="p-1.5 hover:bg-hover-strong rounded-full text-muted" iconClassName="w-5 h-5" />
                        <button
                           onClick={closeSettings}
                           title={t("Close")}
                           className="p-1.5 hover:bg-hover-strong rounded-full text-muted hover:text-strong transition"
                        >
                           <X className="w-6 h-6" />
                        </button>
                     </div>
                  </div>

                  <div className="flex-1 flex phone:flex-col overflow-hidden">
                     {/* Sidebar */}
                     <div data-testid="settings-tabs" className="modal-nav w-56 max-lg:w-44 bg-panel border-r border-line p-3 flex flex-col gap-1.5">
                        {isAdmin && <h5 className="px-3 text-[11px] font-bold text-faint uppercase tracking-widest mb-1 mt-2">{t("Preferences")}</h5>}
                        {[
                           { id: "general", name: t("General"), icon: Monitor },
                           { id: "language", name: t("Language"), icon: Languages },
                           { id: "appearance", name: t("Appearance"), icon: Moon }
                        ].filter(tab => isAdmin || tab.id === "language").map((tab) => (
                           <button
                              key={tab.id}
                              aria-current={settingsTab === tab.id ? "page" : undefined}
                              onClick={() => setSettingsTab(tab.id)}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm text-left font-medium transition-all ${settingsTab === tab.id ? 'bg-accent text-on-solid shadow-lg' : 'text-muted hover:bg-hover hover:text-body'}`}
                           >
                              <tab.icon className="w-4 h-4 shrink-0" />
                              {tab.name}
                           </button>
                        ))}

                        {isAdmin && <h5 className="px-3 text-[11px] font-bold text-faint uppercase tracking-widest mb-1 mt-4">{t("System")}</h5>}
                        {[
                           { id: "defaults", name: t("Server Defaults"), icon: Database },
                           { id: "updates", name: t("Updates"), icon: RefreshCw },
                           { id: "curseforge", name: "CurseForge", icon: Flame },
                           { id: "hostnames", name: t("Hostnames"), icon: Globe },
                           { id: "notifications", name: t("Notifications"), icon: BellRing },
                           { id: "account", name: t("Account"), icon: CircleUser },
                           { id: "users", name: t("Users"), icon: Users },
                           { id: "api", name: t("API Tokens"), icon: KeyRound },
                           { id: "deleted", name: t("Deleted Servers"), icon: Trash2 },
                           { id: "diagnostics", name: t("Diagnostics"), icon: Activity },
                           { id: "advanced", name: t("Advanced"), icon: Shield }
                        ].filter(tab => isAdmin || tab.id === "account").map((tab) => (
                           <button
                              key={tab.id}
                              aria-current={settingsTab === tab.id ? "page" : undefined}
                              onClick={() => {
                                 setSettingsTab(tab.id);
                                 if (tab.id === "updates") checkSystemUpdates();
                              }}
                              className={`flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm text-left font-medium transition-all ${settingsTab === tab.id ? 'bg-accent text-on-solid shadow-lg' : 'text-muted hover:bg-hover hover:text-body'}`}
                           >
                              <tab.icon className="w-4 h-4 shrink-0" />
                              {tab.name}
                           </button>
                        ))}
                     </div>

                     {/* Content Area */}
                     <div className="flex-1 bg-inset p-4 md:p-8 overflow-auto scrollbar-custom text-body">
                        {settingsTab === "general" && (
                           <div className="space-y-8 animate-in slide-in-from-bottom-2 duration-300">
                              <div>
                                 <h3 className="text-lg font-bold mb-1">{t("General Settings")}</h3>
                                 <p className="text-sm text-faint">{t("Configure basic application behavior.")}</p>
                              </div>
                              <div className="space-y-4">
                                 <fieldset className="flex flex-col gap-3 p-4 bg-surface rounded-lg border border-line">
                                    <legend className="sr-only">{t("Layout")}</legend>
                                    <div className="flex items-center gap-2">
                                       <span className="font-bold text-sm" aria-hidden="true">{t("Layout")}</span>
                                       <HelpButton topic="layout" className="p-1 hover:bg-hover-strong rounded-full text-muted" iconClassName="w-3.5 h-3.5" />
                                    </div>
                                    {([
                                       { value: "instance", label: t("Instance view"), help: t("Works like Prism Launcher: open a server's console and settings from Edit.") },
                                       { value: "console", label: t("Console view"), help: t("Works like Pterodactyl or Crafty: selecting a server shows its live console, CPU/RAM and players on the main page, with Mods, Files, Server Settings and Backups as tabs.") },
                                    ] as const).map(option => (
                                       <label key={option.value} className="flex items-start gap-3 cursor-pointer">
                                          <input
                                             type="radio"
                                             name="layout"
                                             value={option.value}
                                             checked={(globalSettings.layout || "instance") === option.value}
                                             onChange={() => setGlobalSettings({ ...globalSettings, layout: option.value })}
                                             className="mt-0.5 accent-accent-line"
                                          />
                                          <span className="flex flex-col">
                                             <span className="text-sm font-medium">{option.label}</span>
                                             <span className="text-xs text-faint">{option.help}</span>
                                          </span>
                                       </label>
                                    ))}
                                 </fieldset>
                                 <div className="flex items-center justify-between p-4 bg-surface rounded-lg border border-line">
                                    <div className="flex flex-col">
                                       <span className="font-bold text-sm">{t("Automatic Refresh")}</span>
                                       <span className="text-xs text-faint">{t("Auto-update instance statuses every 5 seconds.")}</span>
                                    </div>
                                    <Switch label={t("Automatic Refresh")} checked={globalSettings.autoRefresh} onChange={autoRefresh => setGlobalSettings({ ...globalSettings, autoRefresh })} color="bg-ok-solid" />
                                 </div>
                                 <div className="flex items-center justify-between p-4 bg-surface rounded-lg border border-line">
                                    <div className="flex flex-col">
                                       <span className="font-bold text-sm">{t("Show Snapshots")}</span>
                                       <span className="text-xs text-faint">{t("Show Minecraft snapshots in version selection by default.")}</span>
                                    </div>
                                    <Switch label={t("Show Snapshots")} checked={globalSettings.showSnapshots} onChange={showSnapshots => setGlobalSettings({ ...globalSettings, showSnapshots })} />
                                 </div>
                                 <div className="flex flex-col gap-2 p-4 bg-surface rounded-lg border border-line">
                                    <label htmlFor="backups-path" className="font-bold text-sm">{t("Backup Folder")}</label>
                                    <span className="text-xs text-faint">
                                       {rich("Where world backups are stored. Leave empty to keep them in each instance's <0>backups</0> folder. Otherwise each instance gets its own subfolder here. When running in Docker, the folder must be mounted into the Isopod container.", [<span className="font-mono" />])}
                                    </span>
                                    <input
                                       id="backups-path"
                                       type="text"
                                       placeholder={t("/servers/<instance>/backups")}
                                       value={globalSettings.backupsPath || ""}
                                       onChange={(e) => setGlobalSettings({ ...globalSettings, backupsPath: e.target.value })}
                                       className="w-full bg-sunken border border-line p-3 rounded-lg focus:outline-none focus:border-accent-line text-xs font-mono text-soft"
                                    />
                                 </div>
                                 <div className="flex flex-col gap-2 p-4 bg-surface rounded-lg border border-line">
                                    <label htmlFor="lan-address" className="font-bold text-sm">{t("LAN Address")}</label>
                                    <span className="text-xs text-faint">
                                       {t("What players on your own network connect to, like 192.168.1.20 or a name like minecraft.local. Leave empty to use the address you open the dashboard with. Isopod only shows it; it doesn't change your servers.")}
                                    </span>
                                    <input
                                       id="lan-address"
                                       autoFocus={focusLanAddress}
                                       type="text"
                                       placeholder={detectedLanAddress ? t("{detectedLanAddress} (automatic)", { detectedLanAddress }) : t("Not detected")}
                                       value={globalSettings.lanAddress || ""}
                                       onChange={(e) => setGlobalSettings({ ...globalSettings, lanAddress: e.target.value })}
                                       className="w-full bg-sunken border border-line p-3 rounded-lg focus:outline-none focus:border-accent-line text-xs font-mono text-soft"
                                    />
                                 </div>
                                 <div className="flex flex-col gap-2 p-4 bg-surface rounded-lg border border-line">
                                    <label htmlFor="bedrock-address" className="font-bold text-sm">{t("Bedrock Address")}</label>
                                    <span className="text-xs text-faint">
                                       {t("The IP address Bedrock players are told to connect to. Leave empty to use your public IP, which works for players outside your network once the port is forwarded. Enter your server's LAN IP (like 192.168.1.20) if only players on your network will join. Restart Bedrock servers after changing it.")}
                                    </span>
                                    <input
                                       id="bedrock-address"
                                       type="text"
                                       placeholder={t("Public IP (automatic)")}
                                       value={globalSettings.bedrockAddress || ""}
                                       onChange={(e) => setGlobalSettings({ ...globalSettings, bedrockAddress: e.target.value })}
                                       className="w-full bg-sunken border border-line p-3 rounded-lg focus:outline-none focus:border-accent-line text-xs font-mono text-soft"
                                    />
                                 </div>
                                 <div className="flex items-center justify-between gap-4 p-4 bg-surface rounded-lg border border-line">
                                    <div className="flex flex-col">
                                       <span className="font-bold text-sm">{t("Dashboard Walkthrough")}</span>
                                       <span className="text-xs text-faint">{t("A short guided tour that points out where everything is on the dashboard.")}</span>
                                    </div>
                                    <button
                                       type="button"
                                       data-tour="replay-walkthrough"
                                       onClick={() => {
                                          closeSettings();
                                          tours.start(WELCOME_TOUR);
                                       }}
                                       className="flex-shrink-0 px-4 py-2 rounded-lg bg-accent hover:bg-accent-hover text-on-solid font-bold text-xs transition"
                                    >
                                       {t("Replay Walkthrough")}
                                    </button>
                                 </div>
                              </div>
                           </div>
                        )}

                        {settingsTab === "language" && <LanguageSettings />}

                        {settingsTab === "appearance" && (
                           <div className="space-y-8 animate-in slide-in-from-bottom-2 duration-300">
                              <div>
                                 <h3 className="text-lg font-bold mb-1">{t("Appearance")}</h3>
                                 <p className="text-sm text-faint">{t("Customize the look and feel of Isopod.")}</p>
                              </div>
                              <div className="grid grid-cols-3 gap-4">
                                 {[
                                    { id: 'System', name: t("Same as Device"), icon: Monitor },
                                    { id: 'Dark', name: t("Dark Mode"), icon: Moon },
                                    { id: 'Light', name: t("Light Mode"), icon: Sun }
                                 ].map((theme) => (
                                    <button
                                       key={theme.id}
                                       aria-pressed={globalSettings.theme === theme.id}
                                       onClick={() => setGlobalSettings({ ...globalSettings, theme: theme.id })}
                                       className={`flex flex-col items-center gap-3 p-6 rounded-xl border transition-all ${globalSettings.theme === theme.id ? 'border-accent-line bg-accent-line/15' : 'border-line bg-surface grayscale hover:grayscale-0 hover:opacity-100 hover:border-line-strong'}`}
                                    >
                                       <theme.icon className={`w-8 h-8 ${globalSettings.theme === theme.id ? 'text-accent-text' : 'text-faint'}`} />
                                       <span className={`font-bold text-sm ${globalSettings.theme === theme.id ? 'text-strong' : 'text-muted'}`}>{theme.name}</span>
                                    </button>
                                 ))}
                              </div>
                           </div>
                        )}

                        {settingsTab === "defaults" && (
                           <div className="space-y-8 animate-in slide-in-from-bottom-2 duration-300">
                              <div>
                                 <h3 className="text-lg font-bold mb-1">{t("Server Defaults")}</h3>
                                 <p className="text-sm text-faint">{t("Initial values for new server instances.")}</p>
                              </div>
                              <div className="space-y-6">
                                 <div className="flex flex-col gap-2">
                                    <label className="text-[11px] font-bold text-faint uppercase tracking-widest">{t("Default Port Range Start")}</label>
                                    <input aria-label={t("Default Port Range Start")}
                                       type="number"
                                       value={globalSettings.defaultPort}
                                       onChange={(e) => setGlobalSettings({ ...globalSettings, defaultPort: e.target.value })}
                                       className="w-full bg-sunken border border-line p-3 rounded-lg focus:outline-none focus:border-accent-line text-sm font-mono text-ok"
                                    />
                                 </div>
                                 <div className="flex flex-col gap-2">
                                    <label className="text-[11px] font-bold text-faint uppercase tracking-widest">{t("Default Mod Loader")}</label>
                                    <div className="grid grid-cols-5 phone:grid-cols-3 gap-2">
                                       {['VANILLA', 'FABRIC', 'FORGE', 'QUILT', 'NEOFORGE'].map((loader) => (
                                          <button
                                             key={loader}
                                             aria-pressed={globalSettings.defaultLoader === loader}
                                             onClick={() => setGlobalSettings({ ...globalSettings, defaultLoader: loader })}
                                             className={`py-2 rounded-md border text-[11px] font-bold transition-all ${globalSettings.defaultLoader === loader ? 'border-accent-line bg-accent text-on-solid' : 'border-line bg-surface text-faint hover:border-line-strong'}`}
                                          >
                                             {loader}
                                          </button>
                                       ))}
                                    </div>
                                 </div>

                                 <div className="flex flex-col gap-3 pt-2 text-body">
                                    <label className="text-[11px] font-bold text-faint uppercase tracking-widest pl-1">{t("Default RAM Allocation")}</label>
                                    <div className="flex phone:flex-col gap-3">
                                       <input
                                          type="text"
                                          value={globalSettings.defaultMemory}
                                          onChange={(e) => setGlobalSettings({ ...globalSettings, defaultMemory: e.target.value })}
                                          placeholder="1G"
                                          className="flex-1 bg-sunken border border-line p-3 rounded-lg focus:outline-none focus:border-accent-line text-sm font-mono text-accent-text"
                                       />
                                       <div className="flex bg-surface rounded-lg p-1 border border-line gap-1">
                                          {['1G', '2G', '4G', '6G', '8G'].map(m => (
                                             <button
                                                key={m}
                                                aria-pressed={globalSettings.defaultMemory === m}
                                                type="button"
                                                onClick={() => setGlobalSettings({ ...globalSettings, defaultMemory: m })}
                                                className={`px-4 py-1.5 rounded-md text-[11px] font-bold transition-all ${globalSettings.defaultMemory === m ? 'bg-accent text-on-solid' : 'text-faint hover:text-strong'}`}
                                             >
                                                {m}
                                             </button>
                                          ))}
                                       </div>
                                    </div>
                                    <p className="text-[11px] text-faint px-1">{t("Memory allocated to new Minecraft server instances by default.")}</p>
                                 </div>

                                 <div className="pt-4 border-t border-line space-y-4">
                                    <div className="flex items-center justify-between">
                                       <div className="flex flex-col">
                                          <span className="font-bold text-sm text-body">{t("Default Whitelist")}</span>
                                          <span className="text-xs text-faint">{t("Enable whitelist by default for new servers.")}</span>
                                       </div>
                                       <Switch label={t("Default Whitelist")} checked={globalSettings.defaultWhitelistEnabled} onChange={defaultWhitelistEnabled => setGlobalSettings({ ...globalSettings, defaultWhitelistEnabled })} color="bg-warn-solid" />
                                    </div>

                                    <div className="space-y-3 pt-2 border-t border-line">
                                       <label className="text-[11px] font-bold text-faint uppercase tracking-widest block">{t("Default Whitelisted Players ({n})", { n: globalSettings.defaultWhitelistUsers.length })}</label>
                                          <div className="flex gap-2">
                                             <div className="relative flex-1">
                                                <div className="absolute left-3 top-1/2 -translate-y-1/2 w-5 h-5 rounded-sm bg-inset border border-line flex items-center justify-center overflow-hidden">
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
                                                      <Users className="w-3 h-3 text-faint" />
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
                                                   placeholder={t("Add username...")}
                                                   className="w-full bg-sunken border border-line pl-10 pr-4 py-2.5 rounded-lg focus:outline-none focus:border-warn/50 text-sm placeholder:text-faint"
                                                />
                                                {isVerifyingUser && (
                                                   <div className="absolute right-3 top-1/2 -translate-y-1/2">
                                                      <RefreshCw className="w-3 h-3 animate-spin text-faint" />
                                                   </div>
                                                )}

                                                {/* Dropdown Suggestions */}
                                                {newWhitelistUser.length >= 1 && (
                                                   <div className="absolute top-full left-0 right-0 mt-1 bg-panel border border-line rounded-lg shadow-2xl z-50 overflow-hidden animate-in fade-in slide-in-from-top-1 duration-200">
                                                      {seenPlayers.filter(p => p.name.toLowerCase().includes(newWhitelistUser.toLowerCase())).slice(0, 5).map(p => (
                                                         <button
                                                            type="button"
                                                            key={p.uuid}
                                                            onClick={() => {
                                                               setNewWhitelistUser(p.name);
                                                               setWhitelistPreview(p);
                                                            }}
                                                            className="w-full text-left flex items-center gap-3 px-4 py-2.5 hover:bg-hover cursor-pointer border-b border-line-soft last:border-0 group"
                                                         >
                                                            <img src={playerAvatarUrl(p.uuid || p.name, 16)} alt="" className="w-4 h-4 rounded-sm" onError={(e) => { showFallbackAvatar(e.currentTarget, p.name, 16); }} />
                                                            <span className="text-sm font-medium text-soft group-hover:text-strong truncate min-w-0" title={p.name}>{p.name}</span>
                                                            <span className="text-[11px] text-faint font-mono ml-auto shrink-0">{t("RECENT")}</span>
                                                         </button>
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
                                                className="px-4 py-2 bg-control hover:bg-hover-strong rounded-lg text-sm font-bold transition-all border border-line-strong"
                                             >
                                                {t("Add")}
                                             </button>
                                          </div>
                                          {whitelistProblem && <p role="status" className="text-xs text-warn text-warn">{lookupMessage(whitelistProblem)}</p>}

                                          <div className="flex flex-wrap gap-2 min-h-[40px] p-3 bg-sunken rounded-lg border border-line">
                                             {globalSettings.defaultWhitelistUsers.length === 0 ? (
                                                <span className="text-xs text-faint italic text-center w-full py-2">{t("No default users added.")}</span>
                                             ) : (
                                                globalSettings.defaultWhitelistUsers.map(user => (
                                                   <div key={user} className="flex items-center gap-2 px-2.5 py-1 bg-surface border border-line rounded-md text-xs group hover:border-warn/30 transition-colors max-w-full min-w-0">
                                                      <img src={playerAvatarUrl(user, 16)} alt="" className="w-3 h-3 rounded-sm shrink-0" onError={(e) => { showFallbackAvatar(e.currentTarget, user, 16); }} />
                                                      <span className="text-soft font-medium truncate min-w-0" title={user}>{user}</span>
                                                      <button
                                                         aria-label={t("Remove {user}", { user })}
                                                         onClick={() => {
                                                            setGlobalSettings({
                                                               ...globalSettings,
                                                               defaultWhitelistUsers: globalSettings.defaultWhitelistUsers.filter(u => u !== user)
                                                            });
                                                         }}
                                                         className="text-faint hover:text-danger opacity-0 group-hover:opacity-100 focus-visible:opacity-100 pointer-coarse:opacity-100 transition-all"
                                                      >
                                                         <X className="w-3 h-3 text-danger" />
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
                        {settingsTab === "users" && <UsersPanel confirm={showConfirm} servers={instances} />}
                        {settingsTab === "api" && <ApiTokens confirm={showConfirm} />}
                        {settingsTab === "curseforge" && <CurseForgeSettings />}
                        {settingsTab === "notifications" && <DiscordSettings confirm={showConfirm} />}
                        {settingsTab === "hostnames" && <HostnameSettings />}
                        {settingsTab === "deleted" && <DeletedServers confirm={showConfirm} showAlert={showAlert} showToast={showToast} onRestored={() => { fetchInstances(); fetchGroups(); }} />}

                        {settingsTab === "diagnostics" && <DiagnosticsPanel />}

                        {settingsTab === "advanced" && (
                           <div className="space-y-8 animate-in slide-in-from-bottom-2 duration-300">
                              <div className="p-6 bg-warn/10 border border-warn/20 rounded-xl flex gap-4">
                                 <AlertCircle className="w-8 h-8 text-warn flex-shrink-0" />
                                 <div className="space-y-2">
                                    <h3 className="text-warn font-bold">{t("Advanced Settings")}</h3>
                                    <p className="text-xs text-muted leading-relaxed">
                                       {t("These settings can affect application stability and security. Only modify them if you know what you are doing.")}
                                    </p>
                                 </div>
                              </div>
                              <div className="space-y-4">
                                 <div className="flex flex-col gap-2">
                                    <label className="text-[11px] font-bold text-faint uppercase tracking-widest">{t("Docker Socket Path")}</label>
                                    <input aria-label={t("Docker Socket Path")}
                                       type="text"
                                       value={globalSettings.dockerSocket || "/var/run/docker.sock"}
                                       onChange={(e) => setGlobalSettings({ ...globalSettings, dockerSocket: e.target.value })}
                                       className="w-full bg-sunken border border-line p-3 rounded-lg focus:outline-none focus:border-accent-line text-xs font-mono text-soft"
                                    />
                                 </div>
                              </div>
                           </div>
                        )}

                        {settingsTab === "updates" && (
                           <div className="space-y-8 animate-in slide-in-from-bottom-2 duration-300">
                              <div className="flex justify-between items-start">
                                 <div>
                                    <h3 className="text-lg font-bold mb-1">{t("Updates")}</h3>
                                    <p className="text-sm text-faint">{t("Manage Isopod application updates.")}</p>
                                 </div>
                                 <button
                                    aria-label={t("Check for updates")}
                                    onClick={() => checkSystemUpdates(true)}
                                    disabled={isCheckingUpdates}
                                    className="p-2 hover:bg-hover rounded-lg transition-colors text-accent-text disabled:opacity-50"
                                 >
                                    <RefreshCw className={`w-5 h-5 ${isCheckingUpdates ? 'animate-spin' : ''}`} />
                                 </button>
                              </div>

                              {updateInfo && (
                                 <div className="space-y-6">
                                    <div className="bg-surface border border-line rounded-xl overflow-hidden shadow-sm">
                                       <div className="p-6 flex items-center justify-between bg-raised">
                                          <div className="flex items-center gap-6">
                                             <div className="flex flex-col items-center">
                                                <span className="text-[11px] font-bold text-faint uppercase tracking-widest mb-1">{t("Current")}</span>
                                                <div className="bg-inset border border-line px-4 py-2 rounded-lg font-mono text-xs font-bold text-muted">{updateInfo.current_version}</div>
                                             </div>
                                             <ChevronRight className="w-5 h-5 text-faint mt-4" />
                                             <div className="flex flex-col items-center">
                                                <span className={`text-[11px] font-bold uppercase tracking-widest mb-1 ${updateInfo.has_update ? 'text-ok' : 'text-faint'}`}>{t("Latest")}</span>
                                                <div className={`px-4 py-2 rounded-lg font-mono text-xs font-bold border transition-all ${updateInfo.has_update ? 'bg-ok/10 border-ok/30 text-ok shadow-[0_0_15px_rgba(16,185,129,0.1)]' : 'bg-inset border-line text-muted'}`}>
                                                   {updateInfo.latest_version}
                                                </div>
                                             </div>
                                          </div>

                                          {updateInfo.failed_version && (
                                             <div className="flex items-center gap-2 text-danger text-xs font-bold bg-danger/10 px-4 py-2 rounded-lg border border-danger/20">
                                                <AlertTriangle className="w-4 h-4" /> {rich("<0/> didn't start, so Isopod went back", [updateInfo.failed_version])}
                                             </div>
                                          )}
                                          {updateInfo.has_update && !updateInfo.can_self_update ? (
                                             <div className="flex items-center gap-2 text-warn text-xs font-bold bg-warn/10 px-4 py-2 rounded-lg border border-warn/20">
                                                <AlertTriangle className="w-4 h-4" /> {t("Update available")}
                                             </div>
                                          ) : updateInfo.has_update ? (
                                             <button
                                                onClick={performSystemUpdate}
                                                disabled={isUpdatingSystem}
                                                className="px-6 py-2.5 bg-ok-solid hover:bg-ok-solid-hover text-on-solid rounded-lg font-bold text-sm shadow-xl shadow-ok/10 transition-all flex items-center gap-2"
                                             >
                                                {isUpdatingSystem ? <RefreshCw className="w-4 h-4 animate-spin" /> : <RefreshCw className="w-4 h-4" />}
                                                {t("Update Now")}
                                             </button>
                                          ) : (
                                             <div className="flex items-center gap-2 text-ok text-xs font-bold bg-ok/10 px-4 py-2 rounded-lg border border-ok/20">
                                                <Check className="w-4 h-4" /> {t("Up to date")}
                                             </div>
                                          )}
                                       </div>

                                       {updateInfo.has_update && !updateInfo.can_self_update && (
                                          <div className="p-6 border-t border-line bg-panel text-sm text-soft space-y-3">
                                             <p>{rich("This update can't be installed from the dashboard. To install <0/>, run these in the folder you cloned Isopod into, on the machine hosting it:", [updateInfo.latest_version])}</p>
                                             <pre className="bg-sunken border border-line rounded-lg p-3 font-mono text-xs text-body overflow-x-auto">{t("git pull\ndocker compose up -d --build")}</pre>
                                             <p className="text-xs text-muted">{rich("Use the Compose file from your install. If you use the original Docker-in-Docker setup, add <0>-f isopod-compose.yml</0>. On macOS, keep <1>COMPOSE_FILE</1> in <2>.env</2>.", [<code />, <code />, <code />])}</p>
                                          </div>
                                       )}

                                       {updateInfo.has_update && (
                                          <div className="p-6 border-t border-line bg-panel">
                                             <div className="flex items-center gap-2 mb-4">
                                                <FileText className="w-4 h-4 text-accent-text" />
                                                <h4 className="text-xs font-bold text-soft uppercase tracking-wider">{t("Release Notes")}</h4>
                                             </div>
                                             <div className="bg-sunken border border-line p-4 rounded-lg text-xs text-muted font-sans leading-relaxed whitespace-pre-wrap max-h-[200px] overflow-auto scrollbar-custom">
                                                {updateInfo.release_notes}
                                             </div>
                                             <div className="mt-4 flex items-center gap-2 text-[11px] text-faint">
                                                <Globe className="w-3 h-3" /> {t("Published on {date}", { date: new Date(updateInfo.published_at).toLocaleDateString(locale()) })}
                                             </div>
                                          </div>
                                       )}
                                    </div>

                                    <div className="bg-accent-line/5 border border-accent-line/20 p-4 rounded-lg flex gap-3 items-start">
                                       <AlertCircle className="w-5 h-5 text-accent-text mt-0.5" />
                                       <p className="text-[11px] text-faint leading-relaxed">
                                          {t("Updates will preserve all your instance data, world files, and configurations. The application will experience a brief downtime while it restarts with the new version.")}
                                       </p>
                                    </div>
                                 </div>
                              )}

                              {!updateInfo && isCheckingUpdates && (
                                 <div className="flex flex-col items-center justify-center p-12 gap-4">
                                    <RefreshCw className="w-8 h-8 text-accent-text animate-spin" />
                                    <span className="text-sm font-medium text-faint">{t("Retrieving update information...")}</span>
                                 </div>
                              )}
                           </div>
                        )}
                     </div>
                  </div>

                  {/* Footer */}
                  <div className="p-6 px-8 phone:px-3 phone:py-2 bg-raised border-t border-line flex justify-between items-center shadow-inner">
                     <div className="flex items-center gap-3">
                        {globalSettingsDirty && (
                           <div className="flex items-center gap-2 text-warn text-xs font-bold">
                              <AlertCircle className="w-4 h-4" />
                              {t("UNSAVED CHANGES")}
                           </div>
                        )}
                     </div>
                     <div className="flex gap-3">
                        <button
                           onClick={closeSettings}
                           className="px-6 py-2.5 rounded-lg text-muted hover:bg-hover-strong hover:text-strong font-bold transition-all text-sm"
                        >
                           {globalSettingsDirty ? t("Discard Changes") : t("Close")}
                        </button>
                        {isAdmin && <button
                           onClick={handleSaveGlobalSettings}
                           disabled={isSavingGlobal || !globalSettingsDirty}
                           className={`px-8 py-2.5 rounded-lg flex items-center gap-2 font-bold transition-all shadow-xl text-sm ${!globalSettingsDirty
                                 ? 'bg-control text-faint cursor-not-allowed opacity-50 border border-line-strong'
                                 : 'bg-accent hover:bg-accent-hover text-on-solid shadow-accent-line/15'
                              }`}
                        >
                           {isSavingGlobal ? <RefreshCw className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
                           {t("Save Settings")}
                        </button>}
                     </div>
                  </div>
               </DialogPanel>
            </div>
         )}
         {/* A job that isn't running is one that failed, and stays until it's dismissed */}
         {(modUpdatesOpen || (modUpdates.job && !modUpdates.job.running)) && modUpdates.check && editorOpen && editTab === "mods" && !pluginsShown && (
            <ModUpdatesDialog
               key={modUpdates.check.id}
               check={modUpdates.check}
               job={modUpdates.job}
               isRunning={!!selectedStatus?.is_running}
               modText={modText}
               onApply={modUpdates.apply}
               onBack={() => { modUpdates.dismissResult(); setModUpdatesOpen(true); }}
               onClose={() => { modUpdates.dismissResult(); setModUpdatesOpen(false); }}
            />
         )}
         {modContextMenu && editorOpen && editTab === "mods" && (
            <Menu
               label={modText("Mod actions")}
               x={modContextMenu.x}
               y={modContextMenu.y}
               onClose={() => setModContextMenu(null)}
               className="w-[220px] bg-raised border border-line rounded-lg shadow-2xl py-1 text-xs text-body animate-in fade-in zoom-in duration-150"
            >
               <div className="px-3 py-1.5 text-[11px] font-bold text-faint uppercase tracking-widest border-b border-line mb-1">
                  {selectedMods.length === 1 ? modText("1 mod selected") : modText("{count} mods selected", { count: selectedMods.length })}
               </div>
               <button
                  role="menuitem"
                  disabled={selectedDisabledMods.length === 0}
                  onClick={() => { setModContextMenu(null); toggleMods(selectedDisabledMods, true); }}
                  className={`w-full text-left px-3 py-1.5 flex items-center gap-2 transition-colors ${selectedDisabledMods.length > 0
                     ? 'hover:bg-accent hover:text-on-solid'
                     : 'text-faint cursor-not-allowed'}`}
               >
                  <Check className="w-3.5 h-3.5" /> {selectedMods.length > 1 ? t("Enable ({n})", { n: selectedDisabledMods.length }) : t("Enable")}
               </button>
               <button
                  role="menuitem"
                  disabled={selectedEnabledMods.length === 0}
                  onClick={() => { setModContextMenu(null); toggleMods(selectedEnabledMods, false); }}
                  className={`w-full text-left px-3 py-1.5 flex items-center gap-2 transition-colors ${selectedEnabledMods.length > 0
                     ? 'hover:bg-accent hover:text-on-solid'
                     : 'text-faint cursor-not-allowed'}`}
               >
                  <Check className="w-3.5 h-3.5" /> {selectedMods.length > 1 ? t("Disable ({n})", { n: selectedEnabledMods.length }) : t("Disable")}
               </button>
               <button
                  role="menuitem"
                  disabled={selectedMods.length === 0}
                  onClick={() => { setModContextMenu(null); deleteMods(selectedMods); }}
                  className={`w-full text-left px-3 py-1.5 flex items-center gap-2 transition-colors ${selectedMods.length > 0
                     ? 'text-danger hover:bg-danger-solid-hover hover:text-on-solid'
                     : 'text-faint cursor-not-allowed'}`}
               >
                  <Trash2 className="w-3.5 h-3.5" /> {selectedMods.length > 1 ? t("Remove ({n})", { n: selectedMods.length }) : t("Remove")}
               </button>
               <div className="h-px bg-control-strong my-1" />
               <button
                  role="menuitem"
                  disabled={!selectedModHomepage}
                  onClick={() => {
                     openModHomepage(selectedModHomepage);
                     setModContextMenu(null);
                  }}
                  title={selectedMod && !selectedModHomepage ? modText("No valid HTTP/HTTPS homepage URL for this mod") : undefined}
                  className={`w-full text-left px-3 py-1.5 flex items-center gap-2 transition-colors ${selectedModHomepage
                     ? 'hover:bg-accent hover:text-on-solid'
                     : 'text-faint cursor-not-allowed'}`}
               >
                  <ExternalLink className="w-3.5 h-3.5" /> {t("View Homepage")}
               </button>
            </Menu>
         )}
         {batchMenu && <BatchMenu allowed={batchActions} count={picked.ids.length} {...batchMenu} onAction={runBatch} onClose={() => setBatchMenu(null)} />}
         {contextMenu && (
            <Menu
               key={contextMenu.instanceId}
               label={t("Actions for {name}", { name: instances.find(i => i.id === contextMenu.instanceId)?.name || "server" })}
               x={contextMenu.x}
               y={contextMenu.y}
               onClose={() => setContextMenu(null)}
               className="w-[220px] bg-raised border border-line rounded-lg shadow-2xl py-1 animate-in fade-in zoom-in duration-150"
            >
               <div className="px-3 py-1.5 text-[11px] font-bold text-faint uppercase tracking-widest border-b border-line mb-1 truncate">
                  {instances.find(i => i.id === contextMenu.instanceId)?.name || t("Instance")}
               </div>

               {isAdmin && <button
                  role="menuitem"
                  onClick={() => { handleRename(contextMenu.instanceId); setContextMenu(null); }}
                  className="w-full flex items-center gap-3 px-3 py-2 text-sm text-soft hover:bg-accent hover:text-on-solid transition-colors text-left"
               >
                  <Pencil className="w-4 h-4" /> {t("Rename")}
               </button>}
               {can(contextMenu.instanceId, "configure") && <button
                  role="menuitem"
                  onClick={(e) => {
                     e.stopPropagation();
                     setPendingIconId(contextMenu.instanceId);
                     iconInputRef.current?.click();
                     setContextMenu(null);
                  }}
                  className="w-full flex items-center gap-3 px-3 py-2 text-sm text-soft hover:bg-accent hover:text-on-solid transition-colors text-left"
               >
                  <Image className="w-4 h-4 text-info" /> {t("Change Icon")}
               </button>}
               {!consoleLayout && canPick && (
                  <button
                     role="menuitem"
                     onClick={() => {
                        picked.toggle(contextMenu.instanceId);
                        setContextMenu(null);
                        if (panelCovers) setSelectedId(null); // Back to the other servers
                     }}
                     title={t("Pick several servers to start, stop, move or delete together")}
                     className="w-full flex items-center gap-3 px-3 py-2 text-sm text-soft hover:bg-accent hover:text-on-solid transition-colors text-left"
                  >
                     <CheckSquare className="w-4 h-4" /> {picked.ids.includes(contextMenu.instanceId) ? t("Deselect") : t("Select")}
                  </button>
               )}

               {can(contextMenu.instanceId, "control") && (can(contextMenu.instanceId, "configure") || (!consoleLayout && canPick)) && <div className="h-px bg-control-strong my-1"></div>}

               {can(contextMenu.instanceId, "control") && (() => {
                  const isRunning = statuses[contextMenu.instanceId]?.is_running;
                  return (
                     <>
                        <button
                           role="menuitem"
                           disabled={isRunning}
                           onClick={(e) => { handleStart(contextMenu.instanceId, e as any); setContextMenu(null); }}
                           className={`w-full flex items-center justify-between px-3 py-2 text-sm transition-colors text-left ${isRunning
                                 ? 'text-faint cursor-not-allowed opacity-40'
                                 : 'text-soft hover:bg-accent hover:text-on-solid'
                              }`}
                        >
                           <div className="flex items-center gap-3">
                              <Play className="w-4 h-4" /> {t("Start")}
                           </div>
                           <ChevronRight className="w-3.5 h-3.5 opacity-50" />
                        </button>
                        <button
                           role="menuitem"
                           disabled={!isRunning}
                           onClick={() => { handleRestart(contextMenu.instanceId); setContextMenu(null); }}
                           className={`w-full flex items-center gap-3 px-3 py-2 text-sm transition-colors text-left ${!isRunning
                                 ? 'text-faint cursor-not-allowed opacity-40'
                                 : 'text-soft hover:bg-accent hover:text-on-solid'
                              }`}
                           title={isRunning ? t("Stops the server safely, then starts it again") : t("Server is offline")}
                        >
                           <RotateCcw className="w-4 h-4" /> {t("Restart")}
                        </button>
                        <button
                           role="menuitem"
                           disabled={!isRunning}
                           onClick={(e) => { handleStop(contextMenu.instanceId, e as any); setContextMenu(null); }}
                           className={`w-full flex items-center gap-3 px-3 py-2 text-sm transition-colors text-left ${!isRunning
                                 ? 'text-faint cursor-not-allowed opacity-40'
                                 : 'text-warn hover:bg-warn-solid-hover hover:text-on-solid'
                              }`}
                           title={isRunning ? t("Saves the world, then stops the server") : t("Server is offline")}
                        >
                           <Square className="w-4 h-4" /> {t("Stop")}
                        </button>
                        <button
                           role="menuitem"
                           disabled={!isRunning}
                           onClick={(e) => { handleKill(contextMenu.instanceId, e as any); setContextMenu(null); }}
                           className={`w-full flex items-center gap-3 px-3 py-2 text-sm transition-colors text-left ${!isRunning
                                 ? 'text-faint cursor-not-allowed opacity-40'
                                 : 'text-danger hover:bg-danger-solid-hover hover:text-on-solid'
                              }`}
                           title={isRunning ? t("Powers the server off at once without saving. Use only if it's stuck") : t("Server is offline")}
                        >
                           <Skull className="w-4 h-4" /> {t("Force Kill")}
                        </button>
                     </>
                  );
               })()}

               {can(contextMenu.instanceId, "control") && firstTab(contextMenu.instanceId) && <div className="h-px bg-control-strong my-1"></div>}

               {firstTab(contextMenu.instanceId) && <button
                  role="menuitem"
                  onClick={async () => { if (await selectServer(contextMenu.instanceId)) openEditModal(contextMenu.instanceId); setContextMenu(null); }}
                  className="w-full flex items-center gap-3 px-3 py-2 text-sm text-soft hover:bg-accent hover:text-on-solid transition-colors text-left"
               >
                  <List className="w-4 h-4" /> {t("Edit...")}
               </button>}
               {isAdmin && <button
                  role="menuitem"
                  onClick={() => { handleChangeGroup(contextMenu.instanceId); setContextMenu(null); }}
                  className="w-full flex items-center gap-3 px-3 py-2 text-sm text-soft hover:bg-accent hover:text-on-solid transition-colors text-left"
               >
                  <Tag className="w-4 h-4 text-info" /> {t("Change Group...")}
               </button>}
               {can(contextMenu.instanceId, "files") && <button
                  role="menuitem"
                  onClick={async () => {
                     setContextMenu(null);
                     if (!(await selectServer(contextMenu.instanceId))) return;
                     setIsGlobalBrowser(false);
                     setIsEditModalOpen(true);
                     setEditTab("files");
                     fetchFileList(contextMenu.instanceId);
                  }}
                  className="w-full flex items-center gap-3 px-3 py-2 text-sm text-soft hover:bg-accent hover:text-on-solid transition-colors text-left"
               >
                  <Folder className="w-4 h-4" /> {t("Files")}
               </button>}
               {isAdmin && <button
                  role="menuitem"
                  onClick={() => { handleExport(contextMenu.instanceId); setContextMenu(null); }}
                  className="w-full flex items-center justify-between px-3 py-2 text-sm text-soft hover:bg-accent hover:text-on-solid transition-colors text-left"
               >
                  <div className="flex items-center gap-3">
                     <Share className="w-4 h-4" /> {t("Export...")}
                  </div>
                  <ChevronRight className="w-3.5 h-3.5 opacity-50" />
               </button>}
               {isAdmin && <button
                  role="menuitem"
                  onClick={() => { handleDuplicate(contextMenu.instanceId); setContextMenu(null); }}
                  className="w-full flex items-center gap-3 px-3 py-2 text-sm text-soft hover:bg-accent hover:text-on-solid transition-colors text-left"
               >
                  <Copy className="w-4 h-4" /> {t("Duplicate")}
               </button>}
               {isAdmin && <button
                  role="menuitem"
                  onClick={() => { setDeleteTarget(contextMenu.instanceId); setContextMenu(null); }}
                  className="w-full flex items-center gap-3 px-3 py-2 text-sm text-danger hover:bg-danger-solid-hover hover:text-on-solid transition-colors text-left"
               >
                  <Trash2 className="w-4 h-4" /> {t("Delete")}
               </button>}
            </Menu>
         )}
         {dialog && (
            <div onMouseDown={onBackdrop(() => dialog.onResult(null))} className="fixed inset-0 z-[2000] flex items-center justify-center bg-overlay p-4 animate-in fade-in duration-200">
               <DialogPanel key={`${dialog.title}\n${dialog.message}`} role="alertdialog" labelledBy="dialog-title" describedBy="dialog-message" className="bg-raised border border-line rounded-lg shadow-2xl w-full max-w-lg max-h-[85vh] flex flex-col overflow-hidden animate-in zoom-in duration-200">
                  <div className="px-6 py-4 border-b border-line bg-surface flex items-center gap-3 shrink-0">
                     {dialog.type === 'alert' && (dialog.kind === "info"
                        ? <Info className="w-5 h-5 text-accent-text" />
                        : <AlertCircle className={`w-5 h-5 ${dialog.kind === "warning" ? "text-warn" : "text-danger"}`} />)}
                     {dialog.type === 'confirm' && (dialog.destructive ? <AlertCircle className="w-5 h-5 text-danger" /> : <HelpCircle className="w-5 h-5 text-accent-text" />)}
                     {dialog.type === 'prompt' && <Edit className="w-5 h-5 text-accent-text" />}
                     <h3 id="dialog-title" className="font-bold text-strong tracking-wide uppercase text-[11px] truncate min-w-0" title={dialog.title}>{dialog.title}</h3>
                  </div>
                  <div className="p-6 overflow-y-auto max-h-[60vh] scrollbar-custom">
                     <p id="dialog-message" className="text-soft text-sm leading-relaxed mb-4 whitespace-pre-wrap break-words">{dialog.message}</p>
                     {dialog.type === 'prompt' && (
                        <input
                           autoFocus
                           id="dialog-input"
                           type="text"
                           defaultValue={dialog.defaultValue}
                           onKeyDown={(e) => {
                              if (e.key !== 'Enter') return;
                              // The focus goes back to the button that opened this, and Enter mustn't press that too
                              e.preventDefault();
                              dialog.onResult(e.currentTarget.value);
                           }}
                           className="w-full bg-inset border border-line px-3 py-2 rounded text-strong focus:outline-none focus:border-accent-line text-sm"
                        />
                     )}
                     {dialog.type === 'select' && (
                        <select
                           autoFocus
                           id="dialog-select"
                           defaultValue={dialog.defaultValue || (dialog.options?.[0] || "")}
                           onKeyDown={(e) => {
                              if (e.key !== 'Enter') return;
                              // The focus goes back to the button that opened this, and Enter mustn't press that too
                              e.preventDefault();
                              dialog.onResult(e.currentTarget.value);
                           }}
                           className="w-full bg-inset border border-line px-3 py-2 rounded text-strong focus:outline-none focus:border-accent-line text-sm"
                        >
                           {dialog.options?.map((opt) => (
                              <option key={opt} value={opt} className="bg-raised text-strong">
                                 {opt === "No group" ? t("No group") : opt}
                              </option>
                           ))}
                        </select>
                     )}
                  </div>
                  <div className="px-6 py-4 bg-surface border-t border-line flex justify-end gap-3">
                     {(dialog.type === 'confirm' || dialog.type === 'prompt' || dialog.type === 'select') && (
                        <button
                           autoFocus={dialog.type === 'confirm' && dialog.destructive}
                           onClick={() => dialog.onResult(null)}
                           className="px-4 py-2 text-[11px] font-bold text-muted hover:text-strong transition-colors uppercase tracking-widest"
                        >
                           {dialog.cancelLabel || t("Cancel")}
                        </button>
                     )}
                     <button
                        autoFocus={dialog.type === 'alert' || (dialog.type === 'confirm' && !dialog.destructive)}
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
                        className={`px-6 py-2 text-on-solid font-bold rounded text-[11px] transition-all shadow-lg uppercase tracking-widest ${dialog.destructive ? "bg-danger-solid hover:bg-danger-solid-hover" : "bg-accent hover:bg-accent-hover shadow-accent-line/15"}`}
                     >
                        {dialog.confirmLabel || t("OK")}
                     </button>
                  </div>
               </DialogPanel>
            </div>
         )}
         {isExportModalOpen && (
            <div onMouseDown={onBackdrop(() => { if (!isExporting) closeExport(); })} className="fixed inset-0 z-[1000] flex items-center justify-center bg-overlay p-4 animate-in fade-in duration-200">
               <DialogPanel labelledBy="export-title" className="bg-raised border border-line rounded-lg shadow-2xl w-full max-w-md overflow-hidden animate-in zoom-in duration-200">
                  <div className="px-6 py-4 border-b border-line bg-surface flex items-center justify-between">
                     <div className="flex items-center gap-2">
                        <Share className="w-5 h-5 text-info" />
                        <h3 id="export-title" className="font-bold text-strong tracking-wide uppercase text-[11px] tracking-widest">{t("Export Instance")}</h3>
                     </div>
                     <button
                        onClick={closeExport}
                        aria-label={t("Close")}
                        className="p-1 hover:bg-hover rounded-full text-muted hover:text-strong transition"
                     >
                        <X className="w-4 h-4" />
                     </button>
                  </div>
                  <div className="p-6 flex flex-col gap-4">
                     <p className="text-soft text-sm leading-relaxed">
                        {rich("Select the components you want to include in the backup zip for <0>{name}</0>:", [<strong className="text-strong break-all" />], { name: instances.find(i => i.id === exportInstanceId)?.name })}
                     </p>

                     <div className="flex flex-col gap-3">
                        <label className="flex items-start gap-3 p-3 bg-panel hover:bg-hover-soft rounded-lg border border-line cursor-pointer transition select-none">
                           <input
                              type="checkbox"
                              checked={exportWorld}
                              disabled={isExporting}
                              onChange={(e) => setExportWorld(e.target.checked)}
                              className="mt-1 accent-info rounded border-line-strong focus:ring-info"
                           />
                           <div className="ml-3">
                              <div className="text-sm font-semibold text-body">{t("World Files")}</div>
                              <div className="text-xs text-muted">{t("Includes Overworld, Nether, and End dimensions.")}</div>
                           </div>
                        </label>

                        <label className="flex items-start gap-3 p-3 bg-panel hover:bg-hover-soft rounded-lg border border-line cursor-pointer transition select-none">
                           <input
                              type="checkbox"
                              checked={exportConfigs}
                              disabled={isExporting}
                              onChange={(e) => setExportConfigs(e.target.checked)}
                              className="mt-1 accent-info rounded border-line-strong focus:ring-info"
                           />
                           <div className="ml-3">
                              <div className="text-sm font-semibold text-body">{t("Configurations & Settings")}</div>
                              <div className="text-xs text-muted">{t("Includes server.properties, compose files, mod configs, and your notes.")}</div>
                           </div>
                        </label>

                        <label className="flex items-start gap-3 p-3 bg-panel hover:bg-hover-soft rounded-lg border border-line cursor-pointer transition select-none">
                           <input
                              type="checkbox"
                              checked={exportMods}
                              disabled={isExporting}
                              onChange={(e) => setExportMods(e.target.checked)}
                              className="mt-1 accent-info rounded border-line-strong focus:ring-info"
                           />
                           <div className="ml-3">
                              <div className="text-sm font-semibold text-body">{t("Mods")}</div>
                              <div className="text-xs text-muted">{t("Includes Fabric/Forge jar files from the mods folder.")}</div>
                           </div>
                        </label>

                        <label className="flex items-start gap-3 p-3 bg-panel hover:bg-hover-soft rounded-lg border border-line cursor-pointer transition select-none">
                           <input
                              type="checkbox"
                              checked={exportPlugins}
                              disabled={isExporting}
                              onChange={(e) => setExportPlugins(e.target.checked)}
                              className="mt-1 accent-info rounded border-line-strong focus:ring-info"
                           />
                           <div className="ml-3">
                              <div className="text-sm font-semibold text-body">{t("Plugins")}</div>
                              <div className="text-xs text-muted">{t("Includes Spigot/Paper server plugins.")}</div>
                           </div>
                        </label>

                        <label className="flex items-start gap-3 p-3 bg-panel hover:bg-hover-soft rounded-lg border border-line cursor-pointer transition select-none">
                           <input
                              type="checkbox"
                              checked={exportLogs}
                              disabled={isExporting}
                              onChange={(e) => setExportLogs(e.target.checked)}
                              className="mt-1 accent-info rounded border-line-strong focus:ring-info"
                           />
                           <div className="ml-3">
                              <div className="text-sm font-semibold text-body">{t("Server Logs")}</div>
                              <div className="text-xs text-muted">{t("Includes historical console logs (can be very large).")}</div>
                           </div>
                        </label>
                     </div>
                     {isExporting && (
                        <p role="status" className="text-xs text-muted">
                           {t("Preparing the export. A large world can take several minutes. The download starts when it's ready.")}
                        </p>
                     )}
                  </div>
                  <div className="px-6 py-4 bg-surface border-t border-line flex justify-end gap-3">
                     <button
                        onClick={closeExport}
                        className="px-4 py-2 text-[11px] font-bold text-muted hover:text-strong transition-colors uppercase tracking-widest"
                     >
                        {t("Cancel")}
                     </button>
                     <button
                        onClick={handleExportSubmit}
                        disabled={isExporting}
                        className="px-6 py-2 bg-info-solid hover:bg-info-solid-hover text-on-solid disabled:opacity-60 disabled:cursor-wait font-bold rounded text-[11px] transition-all shadow-lg shadow-info/15 uppercase tracking-widest flex items-center gap-2"
                     >
                        {isExporting ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <Share className="w-3.5 h-3.5" />} {isExporting ? t("Preparing…") : t("Export")}
                     </button>
                  </div>
               </DialogPanel>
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
               const chosen = e.target.files?.[0];
               e.target.value = "";
               if (chosen) void squareIcon(chosen, "new").then(file => { if (file) setNewIconFile(file); });
            }}
         />
         {iconToCrop && <IconCropper picture={iconToCrop.picture} onDone={iconToCrop.onDone} />}

         {/* System Update Progress Overlay Modal */}
         {updateProgressState && (
            <div className="fixed inset-0 z-[100] flex items-center justify-center bg-overlay animate-in fade-in duration-200 select-none p-4">
               <DialogPanel labelledBy="update-title" className="bg-panel border border-line rounded-2xl p-4 md:p-8 max-w-lg w-full shadow-2xl space-y-6 text-center animate-in zoom-in-95 duration-200">
                  {/* Status Icon */}
                  <div className="flex justify-center">
                     {updateProgressState.stage === "success" ? (
                        <div className="w-16 h-16 rounded-full bg-ok/20 border-2 border-ok/40 flex items-center justify-center text-ok shadow-[0_0_25px_rgba(16,185,129,0.25)] animate-in zoom-in duration-300">
                           <Check className="w-8 h-8" />
                        </div>
                     ) : updateProgressState.stage === "error" ? (
                        <div className="w-16 h-16 rounded-full bg-warn/20 border-2 border-warn/40 flex items-center justify-center text-warn shadow-[0_0_25px_rgba(245,158,11,0.25)]">
                           <AlertCircle className="w-8 h-8" />
                        </div>
                     ) : (
                        <div className="w-16 h-16 rounded-full bg-accent-line/20 border-2 border-accent-line/40 flex items-center justify-center text-accent-text shadow-[0_0_25px_rgba(62,142,208,0.25)]">
                           <RefreshCw className="w-8 h-8 animate-spin" />
                        </div>
                     )}
                  </div>

                  {/* Title and Message */}
                  <div className="space-y-2">
                     <h3 id="update-title" className="text-xl font-bold text-strong tracking-tight">
                        {updateProgressState.stage === "success"
                           ? t("Update Completed!")
                           : updateProgressState.stage === "error"
                           ? t("Update Notice")
                           : t("Updating Isopod...")}
                     </h3>
                     <p className="text-xs text-soft leading-relaxed font-medium">
                        {updateProgressState.message}
                     </p>
                  </div>

                  {/* Animated Progress Bar */}
                  <div className="space-y-2 pt-2">
                     <div className="w-full h-3.5 bg-track border border-line rounded-full overflow-hidden p-0.5 relative shadow-inner">
                        <div
                           className={`h-full rounded-full transition-all duration-500 ease-out ${
                              updateProgressState.stage === "success"
                                 ? "bg-ok-mark shadow-[0_0_15px_rgba(16,185,129,0.5)]"
                                 : updateProgressState.stage === "error"
                                 ? "bg-warn-mark shadow-[0_0_15px_rgba(245,158,11,0.5)]"
                                 : "bg-info-mark shadow-[0_0_15px_rgba(62,142,208,0.5)]"
                           }`}
                           style={{ width: `${Math.max(5, Math.min(100, updateProgressState.progress))}%` }}
                        />
                     </div>
                     <div className="flex justify-between items-center text-[11px] text-muted px-1 font-mono">
                        <span className="capitalize text-muted">
                           {updateProgressState.stage === "initiating" && t("Step 1 of 3: Requesting update...")}
                           {updateProgressState.stage === "rebuilding" && t("Step 2 of 3: Rebuilding container...")}
                           {updateProgressState.stage === "waiting_reconnect" && t("Step 3 of 3: Restarting services...")}
                           {updateProgressState.stage === "success" && t("Finalizing: Ready")}
                           {updateProgressState.stage === "error" && t("Notice")}
                        </span>
                        <span className="font-bold text-body">
                           {Math.round(updateProgressState.progress)}%
                        </span>
                     </div>
                  </div>

                  {/* Error Details & Recovery Actions */}
                  {updateProgressState.stage === "error" && (
                     <div className="space-y-4 animate-in fade-in duration-200">
                        {updateProgressState.errorDetails && (
                           <div className="bg-sunken border border-line p-3 rounded-lg text-left text-[11px] text-muted font-mono leading-relaxed max-h-28 overflow-auto scrollbar-custom">
                              {updateProgressState.errorDetails}
                           </div>
                        )}
                        <div className="flex justify-center gap-3 pt-2">
                           <button
                              onClick={() => setUpdateProgressState(null)}
                              className="px-4 py-2 bg-raised hover:bg-hover-strong text-soft rounded-lg text-xs font-semibold transition"
                           >
                              {t("Dismiss")}
                           </button>
                           <button
                              onClick={() => window.location.reload()}
                              className="px-5 py-2 bg-accent hover:bg-accent-hover text-on-solid rounded-lg text-xs font-bold transition shadow-lg shadow-accent-line/20 flex items-center gap-2"
                           >
                              <RefreshCw className="w-3.5 h-3.5" /> {t("Reload Page")}
                           </button>
                        </div>
                     </div>
                  )}

                  {/* Safety note */}
                  {updateProgressState.stage !== "error" && (
                     <p className="text-[11px] text-muted pt-2 border-t border-line-soft">
                        {t("Please keep this browser window open while Isopod updates. All server instances and data remain safe.")}
                     </p>
                  )}
               </DialogPanel>
            </div>
         )}

         <Toast message={toast} onClose={closeToast} />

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
