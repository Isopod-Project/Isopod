import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Copy, KeyRound, RefreshCw } from "lucide-react";
import { COPY_FAILED, copyText } from "../lib/clipboard";
import type { ShowConfirm } from "../lib/dialogs";
import { request, RequestError } from "../lib/request";

// API tokens for scripts, bots and home automation (#68). The backend only has a token's hash, so the token
// itself is here once, right after it's made.

type Scope = "read" | "control" | "command";
type Token = { id: string; name: string; scopes: Scope[]; created: number; last_used: number | null };

const SCOPES: { id: Scope; label: string; hint: string }[] = [
   { id: "read", label: "Read status", hint: "List servers, and see their status, players, addresses and resource usage." },
   { id: "control", label: "Start and stop", hint: "Start, stop and restart servers." },
   { id: "command", label: "Run commands", hint: "Run any console command and read the console. That includes making someone an operator." },
];
const inputClass = "w-full bg-inset border border-line rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-accent-line";
const button = "flex items-center gap-2 px-3 py-1.5 rounded-lg font-bold text-sm disabled:opacity-50";
const errorText = (e: unknown) => e instanceof Error ? e.message : "Something went wrong. Try again.";
const when = (seconds: number) => new Date(seconds * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

export function ApiTokens({ confirm }: { confirm: ShowConfirm }) {
   const [tokens, setTokens] = useState<Token[] | null>(null);
   const [listError, setListError] = useState("");
   const [name, setName] = useState("");
   const [scopes, setScopes] = useState<Scope[]>(["read"]);
   const [error, setError] = useState("");
   const [busy, setBusy] = useState(false);
   const [made, setMade] = useState<{ id: string; name: string; token: string } | null>(null);
   const [copied, setCopied] = useState("");
   const madeField = useRef<HTMLInputElement>(null);
   const nameField = useRef<HTMLInputElement>(null);
   const listTitle = useRef<HTMLHeadingElement>(null);
   // What had the focus is gone or was disabled meanwhile, and the keyboard would start at the top of the window again
   const focusNext = useRef<"name" | "list" | null>(null);
   useEffect(() => {
      if (!focusNext.current || busy) return;
      (focusNext.current === "name" ? nameField : listTitle).current?.focus();
      focusNext.current = null;
   });

   const loads = useRef(0);
   const load = useCallback(() => {
      // An answer from before a change mustn't replace a newer one
      const id = ++loads.current;
      return request("/api/auth/tokens").then(
         (list: Token[]) => { if (id === loads.current) { setTokens(list); setListError(""); } },
         (e) => { if (id === loads.current) setListError(errorText(e)); });
   }, []);
   useEffect(() => { void load(); }, [load]);
   // It can't be shown again, so it mustn't be missed below the edge of the window
   useEffect(() => { madeField.current?.focus(); madeField.current?.select(); }, [made]);

   const create = async (e: FormEvent) => {
      e.preventDefault();
      setBusy(true);
      setError("");
      try {
         const { token, ...entry }: Token & { token: string } = await request("/api/auth/tokens", "POST", { name, scopes });
         setMade({ id: entry.id, name: entry.name, token });
         setCopied("");
         // Also when loading the new list fails
         setTokens(list => [entry, ...(list || []).filter(t => t.id !== entry.id)]);
         void load();
         setName("");
         setScopes(["read"]);
      } catch (e) {
         setError(errorText(e));
         focusNext.current = "name";
      } finally {
         setBusy(false);
      }
   };

   const revoke = async (token: Token) => {
      if (!await confirm(`Revoke "${token.name}"? Anything that uses this token stops working right away.`, "Revoke Token", { confirmLabel: "Revoke", destructive: true })) return;
      setBusy(true);
      try {
         await request(`/api/auth/tokens/${token.id}`, "DELETE");
      } catch (e) {
         // 404: it was revoked in another window
         if (!(e instanceof RequestError && e.status === 404)) {
            setListError(errorText(e));
            setBusy(false);
            return;
         }
      }
      setTokens(list => list && list.filter(t => t.id !== token.id));
      setMade(m => m?.id === token.id ? null : m);
      focusNext.current = "list";
      void load();
      setBusy(false);
   };

   return (
      <div className="space-y-6">
         <div>
            <h3 className="text-lg font-bold mb-1 flex items-center gap-2"><KeyRound className="w-5 h-5 text-accent-text" /> API Tokens</h3>
            <p className="text-sm text-faint">Let scripts, bots and home automation use Isopod without your password. A token works for all servers, but only for what you allow it.</p>
         </div>

         {/* No form meanwhile: another new token would replace this one, which may not be copied yet */}
         {made ? (
            <section aria-label="New token" className="space-y-3 p-4 bg-surface rounded-lg border border-accent-line">
               <p className="text-sm break-words"><strong>Copy the token for {made.name} now.</strong> Isopod never shows it again. Keep it as safe as a password.</p>
               <div className="flex flex-wrap gap-2">
                  <input ref={madeField} readOnly aria-label="Token" className={`${inputClass} font-mono flex-1 basis-60 min-w-0`} value={made.token} onFocus={e => e.target.select()} />
                  <button type="button" onClick={() => copyText(made.token).then(() => setCopied("Copied."), () => setCopied(COPY_FAILED))} className={`${button} border border-line hover:bg-hover`}><Copy className="w-4 h-4" /> Copy</button>
                  <button type="button" onClick={() => { focusNext.current = "name"; setMade(null); }} className={`${button} border border-line hover:bg-hover`}>Done</button>
               </div>
               <p role="status" className="text-xs text-faint">{copied || <>Send it with each request as <code>Authorization: Bearer &lt;token&gt;</code>.</>}</p>
            </section>
         ) : (
            <form onSubmit={create}>
               <fieldset disabled={busy} className="space-y-4 p-4 bg-surface rounded-lg border border-line">
                  <legend className="sr-only">New token</legend>
                  <div>
                     <label htmlFor="api-token-name" className="block font-bold text-sm mb-1.5">Name</label>
                     <input ref={nameField} id="api-token-name" className={inputClass} required maxLength={50} autoComplete="off" placeholder="Home Assistant" value={name} onChange={e => { setName(e.target.value); setError(""); }} />
                  </div>
                  <div role="group" aria-label="What the token can do" className="space-y-3">
                     {SCOPES.map(({ id, label, hint }) => (
                        <label key={id} className="flex items-start gap-3 cursor-pointer">
                           <input type="checkbox" className="w-4 h-4 mt-0.5 shrink-0 accent-accent-line" checked={scopes.includes(id)}
                              onChange={e => { setScopes(e.target.checked ? [...scopes, id] : scopes.filter(s => s !== id)); setError(""); }} />
                           <span><span className="block text-sm font-bold">{label}</span><span className="block text-xs text-faint">{hint}</span></span>
                        </label>
                     ))}
                  </div>
                  {error && <p role="alert" className="text-sm text-danger">{error}</p>}
                  <button type="submit" disabled={!name.trim() || !scopes.length} className={`${button} bg-accent hover:bg-accent-hover text-on-solid`}>Create Token</button>
               </fieldset>
            </form>
         )}

         <section aria-labelledby="api-token-list" className="space-y-3 p-4 bg-surface rounded-lg border border-line">
            <div>
               <h4 ref={listTitle} tabIndex={-1} id="api-token-list" className="font-bold text-sm focus:outline-none">Your tokens</h4>
               <p className="text-xs text-faint">Revoke the ones you don't use anymore. Changing your password doesn't revoke them.</p>
            </div>
            {listError && (
               <div role="alert" className="flex items-center justify-between gap-3 text-sm text-danger">
                  {listError}
                  <button type="button" onClick={() => void load()} className={`${button} border border-line text-soft hover:bg-hover`}><RefreshCw className="w-4 h-4" /> Retry</button>
               </div>
            )}
            {!tokens && !listError && <p className="text-sm text-faint">Loading...</p>}
            {tokens?.length === 0 && <p className="text-sm text-faint">There are no tokens yet.</p>}
            {!!tokens?.length && (
               <ul className="divide-y divide-line-soft">
                  {tokens.map(token => (
                     <li key={token.id} className="flex flex-wrap items-center gap-3 py-2">
                        <div className="flex flex-col flex-1 basis-40 min-w-0">
                           <span className="text-sm font-bold break-words">{token.name}</span>
                           <span className="text-xs text-soft">{SCOPES.filter(s => token.scopes.includes(s.id)).map(s => s.label).join(", ")}</span>
                           <span className="text-xs text-faint">{token.last_used ? `Last used ${when(token.last_used)}` : "Never used"} · Created {when(token.created)}</span>
                        </div>
                        <button type="button" disabled={busy} aria-label={`Revoke ${token.name}`} onClick={() => void revoke(token)} className={`${button} border border-line hover:bg-hover`}>Revoke</button>
                     </li>
                  ))}
               </ul>
            )}
         </section>
      </div>
   );
}
