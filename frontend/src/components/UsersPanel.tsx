import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";
import { Copy, RefreshCw, UserPlus, Users } from "lucide-react";
import { accessTo, ALL_SERVERS, inviteLink, type Access, type Permission, type Role } from "../lib/auth";
import { COPY_FAILED, copyText } from "../lib/clipboard";
import type { ShowConfirm } from "../lib/dialogs";
import { request, RequestError } from "../lib/request";

// Who can log in to this dashboard and what they may do (#64). The backend checks every request against it.

type User = {
   id: string; username: string; owner: boolean; you: boolean; role: Role; access: Access;
   invited: boolean; invite_expires: number | null; last_used: number | null;
};
type Server = { id: string; name: string };
type Grant = { role: Role; access: Access };

const ROLES: { id: Role; label: string; hint: string }[] = [
   { id: "viewer", label: "Viewer", hint: "Sees servers: whether they run, who's playing and how to join." },
   { id: "operator", label: "Operator", hint: "Does what you choose below, on the servers you choose." },
   { id: "admin", label: "Admin", hint: "Everything, on every server. Also creates and deletes servers, changes Isopod's settings and manages users." },
];
const PERMISSIONS: { id: Permission; label: string; hint: string }[] = [
   { id: "control", label: "Start and stop", hint: "Start, stop, restart and force kill." },
   { id: "console", label: "Console and players", hint: "Read the console, run any command, and manage operators, the whitelist and bans." },
   { id: "files", label: "Files", hint: "View, download, edit, upload and delete everything in the server's data folder." },
   { id: "backups", label: "Backups", hint: "Make, restore and delete backups. With Files, also download them." },
   { id: "configure", label: "Settings and mods", hint: "Change the version, settings, mods, icon, notes and notifications." },
];
const DEFAULT_PERMISSIONS: Permission[] = ["control", "console"];
const NEW: Grant = { role: "operator", access: { [ALL_SERVERS]: DEFAULT_PERMISSIONS } };

const inputClass = "w-full bg-inset border border-line rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-accent-line";
const button = "flex items-center gap-2 px-3 py-1.5 rounded-lg font-bold text-sm disabled:opacity-50";
const check = "w-4 h-4 mt-0.5 shrink-0 accent-accent-line";
const errorText = (e: unknown) => e instanceof Error ? e.message : "Something went wrong. Try again.";
const when = (seconds: number) => new Date(seconds * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
const labels = (granted: Permission[]) => PERMISSIONS.filter(p => granted.includes(p.id)).map(p => p.label).join(", ");

function summary({ role, access }: Grant, servers: Server[]): string[] {
   if (role === "admin") return ["Everything"];
   const entries = Object.entries(access);
   if (!entries.length) return ["No servers"];
   return entries.map(([id, granted]) => {
      const name = id === ALL_SERVERS ? "All servers" : servers.find(s => s.id === id)?.name ?? id;
      return role === "viewer" ? name : `${name}: ${labels(granted) || "only look"}`;
   });
}

function PermissionChoice({ label, granted, onChange }: { label: string; granted: Permission[]; onChange: (granted: Permission[]) => void }) {
   return (
      <div role="group" aria-label={label} className="grid sm:grid-cols-2 gap-3">
         {PERMISSIONS.map(({ id, label, hint }) => (
            <label key={id} className="flex items-start gap-3 cursor-pointer">
               <input type="checkbox" className={check} checked={granted.includes(id)}
                  onChange={e => onChange(e.target.checked ? [...granted, id] : granted.filter(p => p !== id))} />
               <span><span className="block text-sm font-bold">{label}</span><span className="block text-xs text-faint">{hint}</span></span>
            </label>
         ))}
      </div>
   );
}

/** Role, servers and permissions, for a new user or one that's being changed. */
function GrantFields({ grant, servers, onChange }: { grant: Grant; servers: Server[]; onChange: (grant: Grant) => void }) {
   const name = useId();
   const { role, access } = grant;
   const all = ALL_SERVERS in access;
   // A server's folder can be gone without Isopod having deleted it
   const gone = Object.keys(access).filter(id => id !== ALL_SERVERS && !servers.some(s => s.id === id)).map(id => ({ id, name: `${id} (gone)` }));
   // What a server starts with when it's ticked: the same as the others, or what all servers had
   const last = useRef<Permission[]>(Object.values(access)[0] ?? DEFAULT_PERMISSIONS);
   const set = (next: Access) => {
      last.current = Object.values(next).at(-1) ?? last.current;
      onChange({ role, access: next });
   };
   const without = (id: string) => Object.fromEntries(Object.entries(access).filter(([server]) => server !== id));
   return (
      <div className="space-y-4">
         <fieldset className="space-y-3">
            <legend className="font-bold text-sm mb-1.5">Role</legend>
            {ROLES.map(({ id, label, hint }) => (
               <label key={id} className="flex items-start gap-3 cursor-pointer">
                  <input type="radio" name={`${name}-role`} className={check} checked={role === id} onChange={() => onChange({ role: id, access })} />
                  <span><span className="block text-sm font-bold">{label}</span><span className="block text-xs text-faint">{hint}</span></span>
               </label>
            ))}
         </fieldset>
         {role !== "admin" && (
            <fieldset className="space-y-3">
               <legend className="font-bold text-sm mb-1.5">Servers</legend>
               <label className="flex items-start gap-3 cursor-pointer">
                  <input type="radio" name={`${name}-servers`} className={check} checked={all} onChange={() => set({ [ALL_SERVERS]: last.current })} />
                  <span className="text-sm">All servers, also ones you create later</span>
               </label>
               {all && role === "operator" && (
                  <div className="ml-7"><PermissionChoice label="What they can do on all servers" granted={access[ALL_SERVERS]} onChange={granted => set({ [ALL_SERVERS]: granted })} /></div>
               )}
               <label className="flex items-start gap-3 cursor-pointer">
                  <input type="radio" name={`${name}-servers`} className={check} checked={!all} onChange={() => onChange({ role, access: {} })} />
                  <span className="text-sm">Only these servers</span>
               </label>
               {!all && (
                  <ul className="ml-7 space-y-3">
                     {!servers.length && !gone.length && <li className="text-sm text-faint">There are no servers yet.</li>}
                     {[...servers, ...gone].map(server => (
                        <li key={server.id} className="space-y-3">
                           <label className="flex items-start gap-3 cursor-pointer">
                              <input type="checkbox" className={check} checked={!!accessTo(access, server.id)}
                                 onChange={e => set(e.target.checked ? { ...access, [server.id]: last.current } : without(server.id))} />
                              <span className="text-sm break-words min-w-0">{server.name}</span>
                           </label>
                           {role === "operator" && accessTo(access, server.id) && (
                              <div className="ml-7 pb-2"><PermissionChoice label={`What they can do on ${server.name}`} granted={access[server.id]} onChange={granted => set({ ...access, [server.id]: granted })} /></div>
                           )}
                        </li>
                     ))}
                  </ul>
               )}
               {role === "operator" && Object.values(access).some(granted => granted.includes("files") || granted.includes("configure")) && (
                  <p className="text-xs text-warn">Files and Settings and mods let someone run their own code inside the server, by adding a mod or plugin. Only give them to people you trust.</p>
               )}
            </fieldset>
         )}
      </div>
   );
}

export function UsersPanel({ confirm, servers }: { confirm: ShowConfirm; servers: Server[] }) {
   const [users, setUsers] = useState<User[] | null>(null);
   const [listError, setListError] = useState("");
   const [adding, setAdding] = useState(false);
   const [username, setUsername] = useState("");
   const [grant, setGrant] = useState<Grant>(NEW);
   const [editing, setEditing] = useState<string | null>(null);
   const [error, setError] = useState("");
   const [busy, setBusy] = useState(false);
   const [invite, setInvite] = useState<{ id: string; username: string; link: string } | null>(null);
   const [copied, setCopied] = useState("");
   const linkField = useRef<HTMLInputElement>(null);
   const nameField = useRef<HTMLInputElement>(null);
   const title = useRef<HTMLHeadingElement>(null);
   const editForm = useRef<HTMLFormElement>(null);

   const loads = useRef(0);
   const load = useCallback(() => {
      // An answer from before a change mustn't replace a newer one
      const id = ++loads.current;
      return request("/api/auth/users").then(
         (list: User[]) => { if (id === loads.current) { setUsers(list); setListError(""); } },
         (e) => { if (id === loads.current) setListError(errorText(e)); });
   }, []);
   useEffect(() => { void load(); }, [load]);
   // What had the focus is gone after each of these
   useEffect(() => { linkField.current?.focus(); linkField.current?.select(); }, [invite]);
   useEffect(() => { if (adding) nameField.current?.focus(); }, [adding]);
   useEffect(() => { if (editing) editForm.current?.querySelector<HTMLInputElement>("input:checked")?.focus(); }, [editing]);

   const showInvite = ({ code, ...user }: User & { code: string }) => {
      setInvite({ id: user.id, username: user.username, link: inviteLink(code) });
      setCopied("");
      void load();
   };
   const complete = grant.role === "admin" || Object.keys(grant.access).length > 0;

   const add = async (e: FormEvent) => {
      e.preventDefault();
      setBusy(true);
      setError("");
      try {
         showInvite(await request("/api/auth/users", "POST", { username, ...grant }));
         setAdding(false);
      } catch (e) {
         setError(errorText(e));
      } finally {
         setBusy(false);
      }
   };

   const save = async (e: FormEvent) => {
      e.preventDefault();
      setBusy(true);
      setError("");
      try {
         const changed: User = await request(`/api/auth/users/${editing}`, "PUT", grant);
         setUsers(list => list && list.map(u => u.id === changed.id ? changed : u));
         setEditing(null);
         title.current?.focus();
      } catch (e) {
         setError(errorText(e));
      } finally {
         setBusy(false);
      }
   };

   const change = async (user: User, act: () => Promise<void>) => {
      setBusy(true);
      setListError("");
      try {
         await act();
      } catch (e) {
         // 404: another admin has deleted the user meanwhile, which the new list shows
         await load();
         if (!(e instanceof RequestError && e.status === 404)) setListError(errorText(e));
      } finally {
         setBusy(false);
      }
   };

   const reset = async (user: User) => {
      if (!user.invited && !await confirm(`${user.username} is logged out everywhere and can't log in until they've chosen a new password with the link you get.`, `Reset ${user.username}'s Password?`, { confirmLabel: "Reset password", destructive: true })) return;
      await change(user, async () => showInvite(await request(`/api/auth/users/${user.id}/reset`, "POST")));
   };

   const remove = async (user: User) => {
      const tokens = user.role === "admin" ? " API tokens they made keep working. Revoke those under API Tokens." : "";
      if (!await confirm(`${user.username} is logged out and can't log in anymore.${tokens}`, `Delete ${user.username}?`, { confirmLabel: "Delete user", destructive: true })) return;
      await change(user, async () => {
         await request(`/api/auth/users/${user.id}`, "DELETE");
         setUsers(list => list && list.filter(u => u.id !== user.id));
         setInvite(i => i?.id === user.id ? null : i);
         title.current?.focus();
         void load();
      });
   };

   const formButtons = (label: string, cancel: () => void) => (
      <>
         {error && <p role="alert" className="text-sm text-danger">{error}</p>}
         <div className="flex flex-wrap gap-2">
            <button type="submit" disabled={!complete || (adding && !username.trim())} className={`${button} bg-accent hover:bg-accent-hover text-on-solid`}>{label}</button>
            <button type="button" onClick={() => { cancel(); setError(""); }} className={`${button} border border-line hover:bg-hover`}>Cancel</button>
         </div>
      </>
   );

   return (
      <div className="space-y-6">
         <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="flex-1 basis-60">
               <h3 ref={title} tabIndex={-1} className="text-lg font-bold mb-1 flex items-center gap-2 focus:outline-none"><Users className="w-5 h-5 text-accent-text" /> Users</h3>
               <p className="text-sm text-faint">Give others their own login, and choose what they can do on which servers.</p>
            </div>
            {!adding && !editing && !invite && (
               <button type="button" onClick={() => { setAdding(true); setUsername(""); setGrant(NEW); setError(""); }} className={`${button} bg-accent hover:bg-accent-hover text-on-solid`}>
                  <UserPlus className="w-4 h-4" /> Invite User
               </button>
            )}
         </div>

         {invite && (
            <section aria-label="Invite link" className="space-y-3 p-4 bg-surface rounded-lg border border-accent-line">
               <p className="text-sm break-words"><strong>Send this link to {invite.username}.</strong> They choose their password with it. It works once, for 7 days, and Isopod never shows it again. Anyone who has it can use it, so send it privately.</p>
               <div className="flex flex-wrap gap-2">
                  <input ref={linkField} readOnly aria-label="Invite link" className={`${inputClass} font-mono flex-1 basis-60 min-w-0`} value={invite.link} onFocus={e => e.target.select()} />
                  <button type="button" onClick={() => copyText(invite.link).then(() => setCopied("Copied."), () => setCopied(COPY_FAILED))} className={`${button} border border-line hover:bg-hover`}><Copy className="w-4 h-4" /> Copy</button>
                  <button type="button" onClick={() => { setInvite(null); title.current?.focus(); }} className={`${button} border border-line hover:bg-hover`}>Done</button>
               </div>
               <p role="status" className="text-xs text-faint">{copied || <>It has the address you're using now, <code>{window.location.origin}</code>. If they reach Isopod at another one, change that part of the link.</>}</p>
            </section>
         )}

         {adding && (
            <form onSubmit={add} aria-label="Invite a user">
               <fieldset disabled={busy} className="space-y-4 p-4 bg-surface rounded-lg border border-line">
                  <legend className="sr-only">New user</legend>
                  <div>
                     <label htmlFor="new-user-name" className="block font-bold text-sm mb-1.5">Username</label>
                     <input ref={nameField} id="new-user-name" className={inputClass} required maxLength={32} autoComplete="off" autoCapitalize="none" spellCheck={false} value={username}
                        onChange={e => { setUsername(e.target.value); setError(""); }} />
                  </div>
                  <GrantFields grant={grant} servers={servers} onChange={g => { setGrant(g); setError(""); }} />
                  {formButtons("Create Invite Link", () => setAdding(false))}
               </fieldset>
            </form>
         )}

         {listError && (
            <div role="alert" className="flex items-center justify-between gap-3 text-sm text-danger">
               {listError}
               <button type="button" onClick={() => void load()} className={`${button} border border-line text-soft hover:bg-hover`}><RefreshCw className="w-4 h-4" /> Retry</button>
            </div>
         )}
         {!users && !listError && <p className="text-sm text-faint">Loading...</p>}
         {users && (
            <ul aria-label="Users" className="px-4 py-2 bg-surface rounded-lg border border-line divide-y divide-line-soft">
               {users.map(user => (
                  <li key={user.id} className="py-3 space-y-3">
                     <div className="flex flex-wrap items-center gap-3">
                        <div className="flex flex-col flex-1 basis-48 min-w-0">
                           <span className="text-sm font-bold break-words">
                              {user.username} <span className="ml-1 text-xs text-accent-text">{user.owner ? "Owner" : ROLES.find(r => r.id === user.role)?.label}{user.you && " · You"}</span>
                           </span>
                           {summary(user, servers).map(line => <span key={line} className="text-xs text-soft break-words">{line}</span>)}
                           <span className="text-xs text-faint">
                              {user.invited
                                 ? user.invite_expires ? `Invited. The link works until ${when(user.invite_expires)}` : "Invited, but the link has expired"
                                 : user.last_used ? `Last here ${when(user.last_used)}` : "Not logged in"}
                           </span>
                        </div>
                        {!user.owner && !user.you && editing !== user.id && (
                           <div className="flex flex-wrap gap-2">
                              <button type="button" disabled={busy || adding || !!editing} aria-label={`Edit ${user.username}`}
                                 onClick={() => { setGrant({ role: user.role, access: Object.keys(user.access).length || user.role !== "admin" ? user.access : NEW.access }); setError(""); setEditing(user.id); }}
                                 className={`${button} border border-line hover:bg-hover`}>Edit</button>
                              <button type="button" disabled={busy || adding || !!editing} aria-label={user.invited ? `New link for ${user.username}` : `Reset ${user.username}'s password`}
                                 onClick={() => void reset(user)} className={`${button} border border-line hover:bg-hover`}>{user.invited ? "New link" : "Reset password"}</button>
                              <button type="button" disabled={busy || adding || !!editing} aria-label={`Delete ${user.username}`}
                                 onClick={() => void remove(user)} className={`${button} border border-danger/30 text-danger hover:bg-danger/10`}>Delete</button>
                           </div>
                        )}
                     </div>
                     {editing === user.id && (
                        <form ref={editForm} onSubmit={save} aria-label={`Edit ${user.username}`}>
                           <fieldset disabled={busy} className="space-y-4 p-4 bg-inset rounded-lg border border-line">
                              <legend className="sr-only">{user.username}</legend>
                              <GrantFields grant={grant} servers={servers} onChange={g => { setGrant(g); setError(""); }} />
                              {formButtons("Save", () => setEditing(null))}
                           </fieldset>
                        </form>
                     )}
                  </li>
               ))}
            </ul>
         )}
      </div>
   );
}
