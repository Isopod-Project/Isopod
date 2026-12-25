import { useState } from "react";
import { Check } from "lucide-react";
import { useAuth } from "../lib/auth";
import { browserLanguage, LANGUAGES, t } from "../lib/i18n";

/** The user's language, which is saved right away and used wherever they log in. */
export function LanguageSettings() {
   const { language, chooseLanguage } = useAuth();
   const [error, setError] = useState("");
   const [busy, setBusy] = useState(false);
   // One that this version of Isopod doesn't have shows as the browser's
   const chosen = LANGUAGES.find(l => l.code === language)?.code ?? null;
   const browser = LANGUAGES.find(l => l.code === browserLanguage())!;
   const choices = [{ code: null, name: t("Same as the browser"), note: browser.name }, ...LANGUAGES.map(l => ({ ...l, note: "" }))];

   const choose = async (code: string | null) => {
      setBusy(true);
      setError("");
      try {
         await chooseLanguage(code);
      } catch (e) {
         setError((e as Error).message);
      } finally {
         setBusy(false);
      }
   };

   return (
      <div className="space-y-8 animate-in slide-in-from-bottom-2 duration-300">
         <div>
            <h3 className="text-lg font-bold mb-1">{t("Language")}</h3>
            <p className="text-sm text-faint">{t("The language of this dashboard, for your account only. It's saved right away.")}</p>
         </div>
         <div role="group" aria-label={t("Language")} className="grid grid-cols-2 phone:grid-cols-1 gap-3">
            {choices.map(({ code, name, note }) => (
               <button
                  key={code ?? "browser"}
                  type="button"
                  // Not disabled, which would take the keyboard's focus away
                  aria-disabled={busy}
                  aria-pressed={chosen === code}
                  onClick={() => { if (!busy && chosen !== code) void choose(code); }}
                  className={`flex items-center justify-between gap-3 p-4 rounded-lg border text-left transition-all ${chosen === code ? "border-accent-line bg-accent-line/10 text-strong" : "border-line bg-surface text-muted hover:border-line-strong"}`}
               >
                  <span className="min-w-0">
                     <span className="block font-bold text-sm" lang={code ?? undefined}>{name}</span>
                     {note && <span className="block text-xs text-faint" lang={browser.code}>{note}</span>}
                  </span>
                  {chosen === code && <Check className="w-4 h-4 shrink-0" />}
               </button>
            ))}
         </div>
         {error && <p role="alert" className="text-sm text-danger">{error}</p>}
         <p className="text-xs text-faint">{t("Minecraft's own output, some error messages, and the release notes stay in English.")}</p>
      </div>
   );
}
