import { useEffect, useState } from "react";
import { Cpu, HardDrive, MemoryStick } from "lucide-react";
import { HelpButton } from "./HelpButton";
import { formatBytes } from "../lib/utils";
import { decimal, t, tn } from "../lib/i18n";

export interface InstanceUsage {
   cpu_percent: number;
   memory_used: number;
   memory_allocated: number | null;
}

export interface ResourceUsage {
   memory_check?: { overcommitted: boolean; message: string };
   instances: Record<string, InstanceUsage>;
   /** Only for admins: it's about all servers (#64) */
   total?: {
      cpu_percent: number;
      memory_used: number;
      memory_allocated: number;
      host_memory: number | null;
      host_cpus: number | null;
   };
}

export interface Disk {
   name: "servers" | "backups";
   total: number;
   free: number;
   low: boolean;
   message: string;
}

export interface DiskSpace {
   // The disk with the servers first, then the one with the backups if that's another
   disks: Disk[];
   // The largest file that can be imported, in bytes
   max_upload: number;
}

// `warn` turns the bar red near 100%.
function UsageBar({ percent, color, warn = false }: { percent: number; color: string; warn?: boolean }) {
   return (
      <div className="w-full bg-track rounded-full h-1.5 overflow-hidden">
         <div
            className={`h-1.5 rounded-full transition-all duration-500 ease-out ${warn && percent >= 90 ? "bg-danger-mark" : color}`}
            style={{ width: `${Math.min(Math.max(percent, 0), 100)}%` }}
         ></div>
      </div>
   );
}

/** Compact CPU / RAM totals across every running server, for the top bar. */
export function ResourceTotals({ usage, disk }: { usage: ResourceUsage | null; disk?: Disk }) {
   if (!usage?.total) return null;
   const { total } = usage;
   const running = Object.keys(usage.instances).length;
   const memPct = total.host_memory ? (total.memory_used / total.host_memory) * 100 : 0;
   const memTitle = tn(running, "RAM used by {n} running server, out of {total} on the host", "RAM used by {n} running servers, out of {total} on the host",
      { total: total.host_memory ? formatBytes(total.host_memory) : t("unknown") }) +
      (total.memory_allocated ? ` ${t("({size} of Java heap configured)", { size: formatBytes(total.memory_allocated) })}` : "");

   return (
      <div className="flex items-center gap-3" data-testid="resource-totals">
         <div className="flex flex-col items-end w-12" title={tn(running, "CPU used by {n} running server, as a share of {cores} host cores", "CPU used by {n} running servers, as a share of {cores} host cores", { cores: total.host_cpus ?? t("all") })}>
            <span className="text-[11px] font-black text-faint uppercase tracking-tighter leading-none mb-0.5 flex items-center gap-1">
               <Cpu className="w-2.5 h-2.5" /> {t("CPU")}
            </span>
            <span className="text-[11px] font-mono font-bold text-muted leading-none mb-1">{decimal(total.cpu_percent)}%</span>
            <UsageBar percent={total.cpu_percent} color="bg-info-mark" warn />
         </div>
         <div className="flex flex-col items-end w-20 whitespace-nowrap" title={memTitle}>
            <span className="text-[11px] font-black text-faint uppercase tracking-tighter leading-none mb-0.5 flex items-center gap-1">
               <MemoryStick className="w-2.5 h-2.5" /> {t("RAM")}
            </span>
            <span className="text-[11px] font-mono font-bold text-muted leading-none mb-1">
               {total.host_memory
                  ? t("{used}/{total} GB", { used: decimal(total.memory_used / 1024 ** 3), total: Math.round(total.host_memory / 1024 ** 3) })
                  : formatBytes(total.memory_used)}
            </span>
            <UsageBar percent={memPct} color="bg-ok-mark" warn />
         </div>
         {/* The side panel shows it on narrower screens */}
         {disk && disk.total > 0 && (
            <div className="hidden min-[1500px]:flex flex-col items-end w-16 whitespace-nowrap" data-testid="disk-total" title={t("{free} of {total} free on the disk with your servers", { free: formatBytes(disk.free), total: formatBytes(disk.total) })}>
               <span className="text-[11px] font-black text-faint uppercase tracking-tighter leading-none mb-0.5 flex items-center gap-1">
                  <HardDrive className="w-2.5 h-2.5" /> {t("Disk free")}
               </span>
               <span className="text-[11px] font-mono font-bold text-muted leading-none mb-1">{formatBytes(disk.free)}</span>
               <UsageBar percent={(1 - disk.free / disk.total) * 100} color={disk.low ? "bg-danger-mark" : "bg-warn-mark"} />
            </div>
         )}
      </div>
   );
}

/** CPU / RAM usage of one running server, for the side panel. */
export function InstanceResources({ usage }: { usage: InstanceUsage | undefined }) {
   if (!usage) return null;
   return (
      <div className="w-full mt-3 px-4" data-testid="instance-resources">
         <div className="w-full bg-inset border border-line p-2 rounded flex flex-col gap-2 shadow-inner">
            <div className="flex flex-col gap-1" title={t("Share of all host CPU cores")}>
               <div className="flex justify-between text-[11px] text-muted font-mono">
                  <span className="flex items-center gap-1"><Cpu className="w-3 h-3" /> {t("CPU")} <HelpButton topic="resources" iconClassName="w-3 h-3" /></span>
                  <span>{decimal(usage.cpu_percent)}%</span>
               </div>
               <UsageBar percent={usage.cpu_percent} color="bg-info-mark" warn />
            </div>
            {/* MEMORY only sizes the Java heap. The server also needs memory outside the heap
                (loaded classes, compiled code, threads, network buffers), so usage normally sits
                10-30% above it. Shown as two numbers rather than a bar so that isn't read as
                going over a limit. */}
            <div
               className="flex justify-between gap-2 text-[11px] text-muted font-mono"
               title={t("Total RAM the server is using. The heap is the memory set aside for Minecraft's world data; Java needs extra memory on top of it, so using more than the heap is normal.")}
            >
               <span className="flex items-center gap-1"><MemoryStick className="w-3 h-3" /> {t("RAM")}</span>
               <span className="text-right">
                  {t("{memory_used} used", { memory_used: formatBytes(usage.memory_used) })}
                  {usage.memory_allocated ? <span className="text-faint"> {t("· {memory_allocated} heap", { memory_allocated: formatBytes(usage.memory_allocated) })}</span> : null}
               </span>
            </div>
         </div>
      </div>
   );
}

// Isopod itself only measures a server's folder every few minutes; the backups are always current
const DISK_REFRESH_MS = 60_000;

/** What the selected server and its backups take up, and what's left, for the side panel. */
export function InstanceDisk({ instanceId, disks }: { instanceId: string; disks: Disk[] }) {
   const [use, setUse] = useState<{ server: number; backups: number } | null>(null);
   const [failed, setFailed] = useState(false);

   useEffect(() => {
      let current = true;
      const load = async () => {
         try {
            const res = await fetch(`/api/instances/${encodeURIComponent(instanceId)}/disk`);
            const data = res.ok ? await res.json() : null;
            if (!current) return;
            const measured = typeof data?.server === "number";
            setUse(measured ? data : null);
            setFailed(!measured);
         } catch (e) {
            console.error(e);
            if (!current) return;
            setUse(null);
            setFailed(true);
         }
      };
      void load();
      const interval = setInterval(load, DISK_REFRESH_MS);
      return () => {
         current = false;
         clearInterval(interval);
      };
   }, [instanceId]);

   const pending = failed ? t("Unknown") : t("Measuring...");
   const backupDisk = disks.find(d => d.name === "backups");
   const rows = [
      { label: t("Server files"), value: use ? formatBytes(use.server) : pending },
      { label: t("Backups"), value: use ? formatBytes(use.backups) : pending },
      ...(disks[0] ? [{ label: backupDisk ? t("Free for servers") : t("Free space"), value: formatBytes(disks[0].free), low: disks[0].low }] : []),
      ...(backupDisk ? [{ label: t("Free for backups"), value: formatBytes(backupDisk.free), low: backupDisk.low }] : []),
   ];
   return (
      <div className="w-full mt-3 px-4" data-testid="instance-disk">
         <dl className="w-full bg-inset border border-line p-2 rounded flex flex-col gap-1 shadow-inner text-[11px] text-muted font-mono">
            {rows.map((row, i) => (
               <div key={row.label} className="flex justify-between gap-2">
                  <dt className="flex items-center gap-1">{i === 0 ? <HardDrive className="w-3 h-3" /> : <span className="w-3" />} {row.label}</dt>
                  <dd className={`whitespace-nowrap ${"low" in row && row.low ? "text-danger text-danger font-bold" : ""}`}>{row.value}</dd>
               </div>
            ))}
         </dl>
      </div>
   );
}
