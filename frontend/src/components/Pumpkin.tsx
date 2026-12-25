import { useEffect, useState } from "react";
import { AlertCircle } from "lucide-react";
import { PUMPKIN_NOTE } from "../lib/pumpkin";
import { t } from "../lib/i18n";

export function PumpkinNote({ className = "" }: { className?: string }) {
   return (
      <div role="note" className={`bg-warn/10 border border-warn/30 p-4 rounded-lg flex items-start gap-2.5 text-xs text-warn text-left ${className}`}>
         <AlertCircle className="w-4 h-4 mt-0.5 flex-shrink-0" />
         <p><span className="font-bold">{t("Experimental.")}</span> {t(PUMPKIN_NOTE)}</p>
      </div>
   );
}

/** The Minecraft versions that Isopod has a tested Pumpkin for. */
export function PumpkinVersionOptions({ value, onChange }: { value: string; onChange: (version: string) => void }) {
   const [releases, setReleases] = useState<{ id: string; minecraft: string }[]>([]);
   useEffect(() => {
      let cancelled = false;
      fetch("/api/meta/loaders/PUMPKIN")
         .then(res => (res.ok ? res.json() : []))
         .then(data => { if (!cancelled && Array.isArray(data)) setReleases(data); })
         .catch(() => { /* Latest still works */ });
      return () => { cancelled = true; };
   }, []);
   const selected = (value || "latest").toLowerCase();
   const newest = releases[0];
   const options = [
      { id: "latest", name: t("Latest"), desc: newest ? t("The newest Pumpkin that Isopod has tested, now {id} for Minecraft {minecraft}. Isopod's updates bring the next one.", { id: newest.id, minecraft: newest.minecraft }) : t("The newest Pumpkin that Isopod has tested. Isopod's updates bring the next one.") },
      ...releases.map(r => ({ id: r.minecraft, name: t("Minecraft {minecraft}", { minecraft: r.minecraft }), desc: t("Stay on Pumpkin {id}", { id: r.id }) })),
   ];
   return (
      <div className="flex flex-col gap-2">
         {options.map((v) => (
            <button
               key={v.id}
               type="button"
               onClick={() => onChange(v.id)}
               aria-pressed={selected === v.id}
               className={`text-left px-4 py-3 rounded border transition-all ${selected === v.id ? "border-accent-line bg-accent-line/10 text-accent-text" : "border-line bg-sunken text-soft hover:border-line-strong"}`}
            >
               <div className="text-sm font-bold">{v.name}</div>
               <div className="text-[11px] text-faint">{v.desc}</div>
            </button>
         ))}
      </div>
   );
}
