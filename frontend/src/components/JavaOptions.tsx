import { useRef } from "react";
import { HelpButton } from "./HelpButton";
import { memoryGb } from "./MemoryPicker";
import {
   customJavaOptions, javaPreset, withCustomJavaOptions, withInitialMemory, withJavaPreset, type JavaPreset,
} from "../lib/javaOptions";
import { msg, t, type Msg } from "../lib/i18n";

const PRESETS: { id: JavaPreset; name: Msg; about: Msg }[] = [
   { id: "default", name: msg("Default"), about: msg("Java's own settings. Fine for most servers.") },
   { id: "aikar", name: msg("Aikar's Flags (high performance)"), about: msg("Well-known settings for fewer and shorter lag spikes on busy or modded servers. The server takes all of its initial RAM as soon as it starts.") },
   { id: "low-ram", name: msg("Low RAM"), about: msg("Starts small, uses less memory, and can give some back later. Lag spikes can get longer, so it suits small servers.") },
];

interface Props {
   environment: Record<string, string>;
   onChange: (update: (environment: Record<string, string>) => Record<string, string>) => void;
}

/** Initial RAM, garbage collector preset, and custom arguments for a Java server. */
export default function JavaOptions({ environment, onChange }: Props) {
   const preset = javaPreset(environment);
   // Whether picking Low RAM here filled in the initial RAM, so that leaving it takes only that back
   const filledInitial = useRef(false);
   const pickPreset = (next: JavaPreset) => {
      const filled = filledInitial.current;
      if (next === "low-ram") filledInitial.current = !environment.INIT_MEMORY;
      onChange(env => withJavaPreset(env, next, filled));
   };
   const initial = environment.INIT_MEMORY || "";
   const ram = environment.MAX_MEMORY || environment.MEMORY || "";
   const problem = !initial ? ""
      : (memoryGb(initial) ?? 0) < 2 / 1024 ? t("Use a size like 2G or 512M.")
      : (memoryGb(initial) ?? 0) > (memoryGb(ram) ?? Infinity) ? t("More than the server's RAM ({ram}). The server can't start like that.", { ram })
      : "";
   return (
      <section aria-labelledby="java-options-heading" className="bg-surface border border-line rounded-lg p-4 space-y-4">
         <div>
            <div className="flex items-center gap-2">
               <h4 id="java-options-heading" className="text-sm font-bold text-strong">{t("Java launch options")}</h4>
               <HelpButton topic="java-options" iconClassName="w-3.5 h-3.5" />
            </div>
            <p className="text-xs text-faint">{t("How Java runs the server. Takes effect the next time the server starts.")}</p>
         </div>

         <div className="flex phone:flex-col items-start justify-between gap-4 phone:gap-2">
            <div>
               <label htmlFor="java-preset" className="text-sm font-bold text-body">{t("Preset")}</label>
               <p id="java-preset-about" className="text-xs text-faint">{t(PRESETS.find(p => p.id === preset)!.about)}</p>
            </div>
            <select
               id="java-preset"
               aria-describedby="java-preset-about"
               value={preset}
               onChange={(e) => pickPreset(e.target.value as JavaPreset)}
               className="shrink-0 max-w-full bg-sunken border border-line p-2 rounded text-sm text-body focus:outline-none focus:border-accent-line"
            >
               {PRESETS.map(p => <option key={p.id} value={p.id}>{t(p.name)}</option>)}
            </select>
         </div>

         <div className="flex phone:flex-col items-start justify-between gap-4 phone:gap-2">
            <div>
               <label htmlFor="initial-ram" className="text-sm font-bold text-body">{t("Initial RAM")}</label>
               <p id="initial-ram-about" className="text-xs text-faint">
                  {t("What the server starts with. It grows up to the RAM above when needed. Leave it empty to start with all of it.")}
               </p>
               {problem && <p role="alert" className="text-xs text-danger mt-1">{problem}</p>}
            </div>
            <input
               id="initial-ram"
               type="text"
               aria-describedby="initial-ram-about"
               aria-invalid={!!problem}
               value={initial}
               placeholder={ram || t("Same as RAM")}
               onChange={(e) => {
                  filledInitial.current = false;
                  onChange(env => withInitialMemory(env, e.target.value));
               }}
               className={`w-24 shrink-0 bg-inset border ${problem ? "border-danger" : "border-line"} p-2 rounded text-sm font-mono text-accent-text focus:outline-none focus:border-accent-line`}
            />
         </div>

         <div className="space-y-1">
            <label htmlFor="java-arguments" className="text-sm font-bold text-body">{t("Custom Java arguments")}</label>
            <p id="java-arguments-about" className="text-xs text-faint">
               {t("Added after the preset's, separated by spaces. A wrong one can keep the server from starting; the Console tab then says which.")}
            </p>
            <textarea
               id="java-arguments"
               aria-describedby="java-arguments-about"
               rows={3}
               spellCheck={false}
               autoCapitalize="off"
               autoCorrect="off"
               value={customJavaOptions(environment)}
               placeholder={t("For example: -XX:+UseZGC")}
               onChange={(e) => onChange(env => withCustomJavaOptions(env, e.target.value))}
               className="w-full bg-sunken border border-line p-2 rounded text-xs font-mono text-body break-all focus:outline-none focus:border-accent-line"
            />
         </div>
      </section>
   );
}
