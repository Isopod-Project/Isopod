import React, { useEffect, useState } from "react";
import { ExternalLink, KeyRound, RefreshCw, Trash2 } from "lucide-react";

// The CurseForge API key (#178). The backend checks a key with CurseForge before saving it and
// never sends it back, so this only ever shows where the current key comes from.

type KeyStatus = {
   configured: boolean;
   source: "saved" | "environment" | null;
   environment_key: boolean;
   console_url: string;
};

const CONSOLE_URL = "https://console.curseforge.com/#/api-keys";

const inputClass = "w-full bg-inset border border-line rounded-lg px-3 py-2 text-sm font-mono focus:outline-none focus:border-accent-line";

async function errorDetail(res: Response, fallback: string) {
   try {
      const body = await res.json();
      if (typeof body?.detail === "string") return body.detail;
   } catch { /* not JSON */ }
   return fallback;
}

function describe(status: KeyStatus | null) {
   if (!status) return "Checking…";
   if (status.source === "saved") return "A key saved here is in use.";
   if (status.source === "environment") return "Using the key from the CURSEFORGE_API_KEY environment variable.";
   return "No key yet. CurseForge modpacks and mods won't load until you add one.";
}

export function CurseForgeSettings() {
   const [status, setStatus] = useState<KeyStatus | null>(null);
   const [key, setKey] = useState("");
   const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
   const [busy, setBusy] = useState<"save" | "remove" | null>(null);

   useEffect(() => {
      fetch("/api/settings/curseforge")
         .then(async (res) => {
            if (!res.ok) throw new Error(await errorDetail(res, "Couldn't load the CurseForge key status."));
            setStatus(await res.json());
         })
         .catch((e) => setMessage({ ok: false, text: e instanceof Error ? e.message : "Can't reach Isopod." }));
   }, []);

   const send = async (method: "PUT" | "DELETE") => {
      setBusy(method === "PUT" ? "save" : "remove");
      setMessage(null);
      try {
         const res = await fetch("/api/settings/curseforge", {
            method,
            headers: method === "PUT" ? { "Content-Type": "application/json" } : undefined,
            body: method === "PUT" ? JSON.stringify({ key }) : undefined,
         });
         if (!res.ok) {
            setMessage({ ok: false, text: await errorDetail(res, method === "PUT" ? "Couldn't save the key." : "Couldn't remove the key.") });
            return;
         }
         const next: KeyStatus = await res.json();
         setStatus(next);
         setKey("");
         setMessage(method === "PUT"
            ? { ok: true, text: "Key saved. CurseForge works now, including for servers you start from here on." }
            : { ok: true, text: next.environment_key ? "Key removed. Isopod is back to the CURSEFORGE_API_KEY environment variable." : "Key removed." });
      } catch {
         setMessage({ ok: false, text: "Can't reach Isopod." });
      } finally {
         setBusy(null);
      }
   };

   const save = (e: React.FormEvent) => {
      e.preventDefault();
      send("PUT");
   };

   return (
      <div className="space-y-8 animate-in slide-in-from-bottom-2 duration-300">
         <div>
            <h3 className="text-lg font-bold mb-1">CurseForge</h3>
            <p className="text-sm text-faint">CurseForge modpacks and mods need a free API key from CurseForge.</p>
         </div>

         <div className="flex items-center justify-between gap-4 p-4 bg-surface rounded-lg border border-line">
            <div className="flex items-center gap-3">
               <KeyRound className={`w-5 h-5 shrink-0 ${status?.configured ? "text-ok" : "text-faint"}`} />
               <span className="text-sm" data-testid="curseforge-key-status">{describe(status)}</span>
            </div>
            {status?.source === "saved" && (
               <button
                  type="button"
                  onClick={() => send("DELETE")}
                  disabled={busy !== null}
                  className="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-line hover:bg-hover text-sm font-bold shrink-0 disabled:opacity-50"
               >
                  {busy === "remove" ? <RefreshCw className="w-4 h-4 animate-spin" /> : <Trash2 className="w-4 h-4" />} Remove
               </button>
            )}
         </div>

         <form onSubmit={save} className="space-y-3 p-4 bg-surface rounded-lg border border-line">
            <div className="flex items-center justify-between gap-4">
               <label htmlFor="curseforge-key" className="font-bold text-sm">{status?.configured ? "Replace the API key" : "API key"}</label>
               <a
                  href={status?.console_url || CONSOLE_URL}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex items-center gap-1 text-xs text-accent-text hover:underline"
               >
                  Get a key from the CurseForge console <ExternalLink className="w-3 h-3" />
               </a>
            </div>
            <input
               id="curseforge-key"
               className={inputClass}
               type="password"
               placeholder="$2a$10$…"
               autoComplete="off"
               spellCheck={false}
               required
               value={key}
               onChange={(e) => setKey(e.target.value)}
            />
            <p className="text-xs text-faint">
               Isopod checks the key with CurseForge before saving it. It's kept on this machine, is never shown again, and is used instead of the CURSEFORGE_API_KEY environment variable.
            </p>
            {message && <p role="alert" className={`text-sm ${message.ok ? "text-ok" : "text-danger"}`}>{message.text}</p>}
            <button
               type="submit"
               disabled={busy !== null || !key.trim()}
               className="flex items-center gap-2 px-4 py-1.5 rounded-lg bg-accent hover:bg-accent-hover text-on-solid font-bold text-sm disabled:opacity-50"
            >
               {busy === "save" && <RefreshCw className="w-4 h-4 animate-spin" />}
               {busy === "save" ? "Checking key…" : "Save"}
            </button>
         </form>
      </div>
   );
}
