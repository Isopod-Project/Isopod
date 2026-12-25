import { useState, useEffect } from "react";
import { MemoryStick, RefreshCw, AlertTriangle } from "lucide-react";
import { decimal, t } from "../lib/i18n";
import { fromBackend } from "../lib/backendTexts";

// RAM the backend suggests for a server, from /api/modpacks/memory or /api/instances/{id}/memory (#284)
export interface MemoryAdvice {
   memory: string;
   wanted: string;
   capped: boolean;
   mods: number;
   basis: "pack" | "mods";
   host_memory: number | null;
   current?: string | null;
}

const PRESETS = ["1G", "2G", "4G", "6G", "8G"];

export const memoryGb = (value: string) => {
   // Same sizes the backend accepts: a number and M or G, as in 4G or 3072M
   const m = /^\s*(\d{1,6}(?:\.\d{1,2})?)([MG])\s*$/i.exec(value || "");
   if (!m) return null;
   return m[2].toUpperCase() === "M" ? Number(m[1]) / 1024 : Number(m[1]);
};

export const isValidMemory = (value: string) => {
   const size = memoryGb(value);
   return size !== null && size >= 0.5;
};

/** The response as advice, or null when it isn't one (an error body, a mocked or older backend). */
export const asAdvice = (data: unknown): MemoryAdvice | null => {
   const advice = data as MemoryAdvice | null;
   return advice && typeof advice.memory === "string" && isValidMemory(advice.memory) ? advice : null;
};

/** Why the suggestion is what it is, in a sentence. */
export const adviceText = (advice: MemoryAdvice) => {
   const why = advice.basis === "pack"
      ? t("The pack recommends {wanted}", { wanted: advice.wanted })
      : advice.mods > 0
         ? t("Suggested for {mods} mods: {wanted}", { mods: advice.mods, wanted: advice.wanted })
         : t("Suggested: {wanted}", { wanted: advice.wanted });
   if (!advice.capped) return `${why}.`;
   const host = advice.host_memory ? `${decimal(advice.host_memory / 1024 ** 3)} GB` : t("too little memory");
   return t("{why}, but Docker only has {host}, so {memory} is the most that fits. It may run out of memory; give Docker more memory if you can.", { why, host, memory: advice.memory });
};

interface Props {
   value: string;
   onChange: (value: string) => void;
   advice?: MemoryAdvice | null;
   loading?: boolean;
   compact?: boolean;
   instanceId?: string;
}

/** RAM (Java heap) for a server, with presets and the backend's suggestion. */
export default function MemoryPicker({ value, onChange, advice: rawAdvice, loading, compact, instanceId }: Props) {
   const size = memoryGb(value);
   const [result, setResult] = useState<{ value: string; instanceId?: string; message: string }>();
   const warning = result && result.value === value && result.instanceId === instanceId && result.message;
   useEffect(() => {
      if (!isValidMemory(value)) return;
      const controller = new AbortController();
      const query = new URLSearchParams({ memory: value });
      if (instanceId) query.set("instance_id", instanceId);
      const timer = window.setTimeout(async () => {
         try {
            const res = await fetch(`/api/system/memory-check?${query}`, { signal: controller.signal });
            if (res.ok) {
               const check = await res.json();
               if (!controller.signal.aborted) setResult({ value, instanceId, message: check.overcommitted ? fromBackend(check.message) : "" });
            }
         } catch { /* The capacity check is advisory. */ }
      }, 250);
      return () => { window.clearTimeout(timer); controller.abort(); };
   }, [value, instanceId]);
   // No mods counted (a server whose pack hasn't installed yet) is nothing to suggest from;
   // the advice still carries Docker's memory for the warning below
   const advice = rawAdvice && (rawAdvice.basis === "pack" || rawAdvice.mods > 0) ? rawAdvice : null;
   const tooLittle = advice && size !== null && size < (memoryGb(advice.memory) ?? 0);
   const hostMemory = rawAdvice?.host_memory;
   const overHost = hostMemory && size !== null && size * 1024 ** 3 > hostMemory;
   return (
      <div className="flex flex-col gap-1">
         <div className="flex items-center gap-2 flex-wrap">
            <input
               aria-label={t("RAM")}
               type="text"
               value={value}
               onChange={(e) => onChange(e.target.value.toUpperCase())}
               placeholder="4G"
               className={`${compact ? "w-16 py-1.5 text-lg" : "w-20 p-2 text-sm"} bg-inset border ${isValidMemory(value) ? "border-line" : "border-danger"} px-2 rounded font-mono text-accent-text focus:outline-none focus:border-accent-line`}
            />
            <div className="flex bg-inset rounded p-0.5 border border-line gap-0.5">
               {PRESETS.map(m => (
                  <button
                     key={m}
                     type="button"
                     onClick={() => onChange(m)}
                     className={`px-2 py-1 rounded text-[11px] font-bold transition-all ${value === m ? "bg-accent text-on-solid" : "text-faint hover:text-strong"}`}
                  >
                     {m}
                  </button>
               ))}
            </div>
            {advice && value !== advice.memory && (
               <button
                  type="button"
                  onClick={() => onChange(advice.memory)}
                  className="px-2 py-1 rounded text-[11px] font-bold border border-accent-line/40 text-accent-text hover:bg-accent-line/10"
               >
                  {t("Use {memory}", { memory: advice.memory })}
               </button>
            )}
         </div>
         {warning && <p role="status" className="text-xs text-warn">{warning}</p>}
         {loading && (
            <p className="text-[11px] text-faint flex items-center gap-1"><RefreshCw className="w-3 h-3 animate-spin" /> {t("Checking how much RAM this pack needs...")}</p>
         )}
         {!loading && advice && (
            <p className={`text-[11px] flex items-start gap-1 ${advice.capped ? "text-warn" : "text-faint"}`}>
               <MemoryStick className="w-3 h-3 mt-px shrink-0" /> {adviceText(advice)}
            </p>
         )}
         {!loading && tooLittle && !advice?.capped && (
            <p className="text-[11px] text-warn flex items-start gap-1"><AlertTriangle className="w-3 h-3 mt-px shrink-0" /> {t("Less than suggested. The server may run out of memory while loading mods.")}</p>
         )}
         {!loading && overHost && (
            <p className="text-[11px] text-warn flex items-start gap-1"><AlertTriangle className="w-3 h-3 mt-px shrink-0" /> {t("More than the {hostMemory} GB Docker has. The server won't be able to use it all.", { hostMemory: decimal((hostMemory as number) / 1024 ** 3) })}</p>
         )}
      </div>
   );
}
