import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Download, RefreshCw } from "lucide-react";
import { request, send } from "../lib/request";
import { formatBytes, lastRan } from "../lib/utils";
import { type Msg, msg, t, tn } from "../lib/i18n";
import { fromBackend } from "../lib/backendTexts";

// Why a server or Isopod itself stopped, without a terminal (#212)

type ServerFacts = {
   id: string;
   name: string;
   /** Docker's word for the container. Missing if Docker couldn't say, null without a container. */
   state?: string | null;
   exit_code?: number | null;
   oom_killed?: boolean;
   restarts?: number | null;
   started?: number | null;
   finished?: number | null;
   last_active?: number | null;
   reason: string;
};

type Report = {
   isopod: { version: string; uptime: number; restarts: number };
   docker: { running: boolean; error: string | null; inside_isopod: boolean; version?: string; storage_driver?: string; cgroup_version?: string };
   host: { os: string; kernel: string; architecture: string; cpus: number | null; memory: number | null; disk: { free: number; total: number } | null };
   servers: ServerFacts[];
};

const daysOf = (n: number) => tn(n, "{n} day", "{n} days");
const hoursOf = (n: number) => tn(n, "{n} hour", "{n} hours");
const minutesOf = (n: number) => tn(n, "{n} minute", "{n} minutes");

function duration(seconds: number) {
   const minutes = Math.floor(seconds / 60), hours = Math.floor(minutes / 60), days = Math.floor(hours / 24);
   if (days) return `${daysOf(days)}, ${hoursOf(hours % 24)}`;
   if (hours) return `${hoursOf(hours)}, ${minutesOf(minutes % 60)}`;
   return minutes ? minutesOf(minutes) : t("less than a minute");
}

/** Names and values below each other. Leaves out what isn't known. */
function Facts({ items }: { items: [string, ReactNode][] }) {
   return (
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-xs">
         {items.filter(([, value]) => value !== null && value !== undefined && value !== "").map(([name, value]) => (
            <div key={name} className="contents">
               <dt className="text-faint">{name}</dt>
               <dd className="text-soft min-w-0 [overflow-wrap:anywhere]">{value}</dd>
            </div>
         ))}
      </dl>
   );
}

const card = "p-4 bg-surface border border-line rounded-lg space-y-3";
const button = "flex items-center gap-2 px-3 py-1.5 rounded-lg border border-line hover:bg-hover text-sm font-bold shrink-0 disabled:opacity-50";

/** What Docker says about a container */
const CONTAINER_STATES: Record<string, Msg> = {
   created: msg("created"), running: msg("running"), paused: msg("paused"), restarting: msg("restarting"),
   removing: msg("being removed"), exited: msg("exited"), dead: msg("dead"),
};

function ServerCard({ server }: { server: ServerFacts }) {
   const running = server.state === "running";
   return (
      <li className={card}>
         <div>
            <h5 className="text-sm font-bold text-strong [overflow-wrap:anywhere]">{server.name}</h5>
            <p className="text-sm text-soft">{fromBackend(server.reason)}</p>
         </div>
         <Facts items={[
            [t("Container"), server.state && (CONTAINER_STATES[server.state] ? t(CONTAINER_STATES[server.state]) : server.state)],
            [t("Exit code"), server.exit_code],
            [t("Ran out of memory"), server.oom_killed ? t("Yes") : server.exit_code !== null && server.exit_code !== undefined ? t("No") : null],
            [t("Restarted by Docker"), typeof server.restarts === "number" ? tn(server.restarts, "{n} time", "{n} times") : null],
            [t("Last started"), server.started ? lastRan(server.started) : null],
            [t("Stopped"), running ? null : server.finished ? lastRan(server.finished) : server.last_active ? lastRan(server.last_active) : null],
         ]} />
      </li>
   );
}

export function DiagnosticsPanel() {
   const [report, setReport] = useState<Report | null>(null);
   const [busy, setBusy] = useState<"load" | "download" | null>("load");
   const [error, setError] = useState("");

   const run = useCallback(async (what: "load" | "download", work: () => Promise<void>) => {
      setBusy(what);
      setError("");
      try {
         await work();
      } catch (e) {
         setError((e as Error).message);
      } finally {
         setBusy(null);
      }
   }, []);

   const load = useCallback(() => run("load", async () => setReport(await request("/api/system/diagnostics"))), [run]);
   useEffect(() => { void load(); }, [load]);

   const download = () => run("download", async () => {
      const res = await send("/api/system/diagnostics/download");
      const link = document.createElement("a");
      link.href = URL.createObjectURL(await res.blob());
      link.download = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? "isopod-diagnostics.zip";
      link.click();
      // Some browsers only read it after the click
      setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
   });

   return (
      <div className="space-y-6 animate-in slide-in-from-bottom-2 duration-300">
         <div className="flex items-start justify-between gap-4">
            <div>
               <h3 className="text-lg font-bold mb-1">{t("Diagnostics")}</h3>
               <p className="text-sm text-faint">{t("Why a server stopped, and what to add to a bug report.")}</p>
            </div>
            <button type="button" className={button} disabled={busy !== null} onClick={load}>
               <RefreshCw className={`w-4 h-4 ${busy === "load" ? "animate-spin" : ""}`} /> {t("Refresh")}
            </button>
         </div>

         {error && <p role="alert" className="text-sm text-danger">{error}</p>}

         <div className={card}>
            <button type="button" className={button} disabled={busy !== null} onClick={download}>
               {busy === "download" ? <RefreshCw className="w-4 h-4 animate-spin" /> : <Download className="w-4 h-4" />}
               {busy === "download" ? t("Collecting logs…") : t("Download diagnostics")}
            </button>
            <p className="text-xs text-faint">
               {t("A zip with the logs of Isopod, Docker and each server, their newest crash reports, and what's on this page. Passwords, API keys and public IP addresses are taken out. Player names and chat stay in, so look through it before you post it.")}
            </p>
         </div>

         {!report ? busy === "load" && <p className="text-sm text-faint">{t("Checking Docker and your servers…")}</p> : (
            <>
               <section aria-labelledby="diagnostics-servers" className="space-y-3">
                  <h4 id="diagnostics-servers" className="text-sm font-bold text-strong">{t("Servers")}</h4>
                  {report.servers.length === 0 && <p className="text-sm text-faint">{t("There are no servers yet.")}</p>}
                  <ul className="space-y-3">
                     {report.servers.map(server => <ServerCard key={server.id} server={server} />)}
                  </ul>
               </section>
               <section aria-label={t("Isopod")} className={card}>
                  <h4 className="text-sm font-bold text-strong">{t("Isopod")}</h4>
                  <Facts items={[
                     [t("Version"), report.isopod.version],
                     [t("Running for"), duration(report.isopod.uptime)],
                     [t("Restarts"), t("{restarts} since its container was made", { restarts: report.isopod.restarts })],
                  ]} />
               </section>
               <section aria-label={t("Docker")} className={card}>
                  <h4 className="text-sm font-bold text-strong">{t("Docker")}</h4>
                  <Facts items={[
                     [t("Status"), report.docker.running ? <span className="text-ok">{t("Running")}</span> : <span className="text-danger">{report.docker.error}</span>],
                     [t("Where"), report.docker.inside_isopod ? t("Inside Isopod's container") : t("On this computer")],
                     [t("Version"), report.docker.version],
                     [t("Storage driver"), report.docker.storage_driver],
                     [t("Cgroup version"), report.docker.cgroup_version],
                  ]} />
               </section>
               <section aria-label={t("Computer")} className={card}>
                  <h4 className="text-sm font-bold text-strong">{t("Computer")}</h4>
                  <Facts items={[
                     [t("System"), report.host.os],
                     [t("Kernel"), `${report.host.kernel} (${report.host.architecture})`],
                     [t("CPU"), report.host.cpus ? tn(report.host.cpus, "{n} core", "{n} cores") : null],
                     [t("RAM"), report.host.memory ? formatBytes(report.host.memory) : null],
                     [t("Free space"), report.host.disk ? t("{free} of {total}", { free: formatBytes(report.host.disk.free), total: formatBytes(report.host.disk.total) }) : null],
                  ]} />
               </section>
            </>
         )}
      </div>
   );
}
