import React, { useCallback, useEffect, useMemo, useState } from "react";
import { AlertCircle, Lock, LogOut, MonitorSmartphone, RefreshCw } from "lucide-react";
import { ACCESS_CHANGED_EVENT, AuthContext, inviteCode, mayUse, recheckAccess, useAuth, type Access, type Role } from "../lib/auth";
import { request, RequestError } from "../lib/request";
import { followSavedTheme } from "../lib/theme";
import { IsopodLogo } from "./IsopodLogo";
import { locale, msg, rich, setLanguage, t, useLanguage, type Msg } from "../lib/i18n";
import { fromBackend } from "../lib/backendTexts";

// Dashboard login (#143). The backend answers every /api call without a session with 401,
// so the gate checks /api/auth/status first and shows setup or login until there is one.

type AuthStatus = { setup_required: boolean; authenticated: boolean; username: string | null; role?: Role; access?: Access; language?: string | null };
type AuthState = { kind: "loading" } | { kind: "error" } | { kind: "ready"; status: AuthStatus };

const UNAUTHORIZED_EVENT = "isopod:unauthorized";

// Any API call that comes back 401 means the session expired or was revoked elsewhere
// (e.g. a password change). Send the user back to the login screen instead of letting
// every panel fail on its own.
let fetchPatched = false;
function watchForExpiredSessions() {
   if (fetchPatched) return;
   fetchPatched = true;
   const originalFetch = window.fetch.bind(window);
   window.fetch = async (input, init) => {
      const res = await originalFetch(input, init);
      if (res.status === 401 || res.status === 403) {
         const url = new URL(input instanceof Request ? input.url : String(input), window.location.href);
         if (url.origin === window.location.origin && url.pathname.startsWith("/api/") && !url.pathname.startsWith("/api/auth/")) {
            if (res.status === 403) recheckAccess();
            else window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
         }
      }
      return res;
   };
}

async function errorDetail(res: Response, fallback: string) {
   try {
      const body = await res.json();
      if (typeof body?.detail === "string") return body.detail;
   } catch { /* not JSON */ }
   return fallback;
}

export function AuthGate({ children }: { children: React.ReactNode }) {
   const [state, setState] = useState<AuthState>({ kind: "loading" });
   const [invite, setInvite] = useState(inviteCode);

   const [language, setChosenLanguage] = useState<string | null>(null);
   useLanguage();

   const showLanguageOf = useCallback(async (status: AuthStatus) => {
      if (!status.authenticated) return;
      setChosenLanguage(status.language ?? null);
      await setLanguage(status.language);
   }, []);

   const refresh = useCallback(async () => {
      try {
         const res = await fetch("/api/auth/status");
         if (!res.ok) throw new Error(`status ${res.status}`);
         const status: AuthStatus = await res.json();
         // First, so that the dashboard doesn't open in another one
         await showLanguageOf(status);
         setState({ kind: "ready", status });
      } catch {
         setState({ kind: "error" });
      }
   }, [showLanguageOf]);

   useEffect(() => {
      watchForExpiredSessions();
      refresh();
      const onUnauthorized = () =>
         setState((s) => (s.kind === "ready" && s.status.authenticated ? { kind: "ready", status: { ...s.status, authenticated: false, username: null } } : s));
      // Not refresh: if this fails, the dashboard stays as it is
      let checking = false;
      const onAccessChanged = async () => {
         if (checking) return;
         checking = true;
         try {
            const res = await fetch("/api/auth/status");
            const status: AuthStatus | null = res.ok ? await res.json() : null;
            if (status) {
               await showLanguageOf(status);
               setState((s) => (s.kind === "ready" && s.status.authenticated && JSON.stringify(s.status) !== JSON.stringify(status) ? { kind: "ready", status } : s));
            }
         } catch { /* The dashboard notices a lost connection by itself */ }
         // A page that keeps getting refusals mustn't ask after each
         setTimeout(() => { checking = false; }, 5000);
      };
      // An invite link opened in a tab that already shows Isopod only changes what's after the #
      const onHashChange = () => setInvite(inviteCode());
      window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
      window.addEventListener(ACCESS_CHANGED_EVENT, onAccessChanged);
      window.addEventListener("hashchange", onHashChange);
      return () => {
         window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
         window.removeEventListener(ACCESS_CHANGED_EVENT, onAccessChanged);
         window.removeEventListener("hashchange", onHashChange);
      };
   }, [refresh, showLanguageOf]);

   const logout = useCallback(async () => {
      await fetch("/api/auth/logout", { method: "POST" }).catch(() => {});
      setState({ kind: "ready", status: { setup_required: false, authenticated: false, username: null } });
   }, []);

   const status = state.kind === "ready" ? state.status : null;
   // The dashboard takes a new one for a change of what the user may do, so it's not made again for a language
   const can = useCallback((server: string | null | undefined, ...needed: Parameters<typeof mayUse>[3]) =>
      mayUse(status?.role ?? "viewer", status?.access ?? {}, server, needed), [status]);
   const chooseLanguage = useCallback(async (language: string | null) => {
      await request("/api/auth/language", "PUT", { language });
      setChosenLanguage(language);
      await setLanguage(language);
   }, []);
   const context = useMemo(() => {
      const role = status?.role ?? "viewer";
      return { username: status?.username ?? null, role, isAdmin: role === "admin", logout, can, language, chooseLanguage };
   }, [status, logout, can, language, chooseLanguage]);

   if (state.kind === "loading") {
      return (
         <Screen>
            <div className="flex items-center justify-center gap-2 text-muted">
               <RefreshCw className="w-5 h-5 animate-spin" /> {t("Loading...")}
            </div>
         </Screen>
      );
   }
   if (state.kind === "error") {
      return (
         <Screen>
            <div role="alert" className="flex flex-col items-center text-center gap-3 text-muted">
               <AlertCircle className="w-12 h-12 opacity-50" />
               <p className="font-bold text-body">{t("Can't reach Isopod")}</p>
               <p className="text-sm">{t("The dashboard can't connect to the Isopod backend. Check that it's running.")}</p>
               <button onClick={refresh} className="px-4 py-1.5 rounded bg-accent hover:bg-accent-hover text-on-solid font-bold text-sm">{t("Retry")}</button>
            </div>
         </Screen>
      );
   }
   if (invite !== null && !state.status.setup_required) {
      const leave = () => {
         window.history.replaceState(null, "", window.location.pathname + window.location.search);
         setInvite(null);
      };
      return <InviteForm key={invite} code={invite} loggedInAs={state.status.username} onDone={async () => { await refresh(); leave(); }} onLeave={leave} />;
   }
   if (!state.status.authenticated) {
      return <LoginForm setup={state.status.setup_required} onDone={refresh} />;
   }
   // Another user in the same browser starts with a dashboard of their own
   return <AuthContext.Provider key={state.status.username} value={context}>{children}</AuthContext.Provider>;
}

function Screen({ children }: { children: React.ReactNode }) {
   useEffect(followSavedTheme, []);
   return (
      <div className="min-h-screen flex items-center justify-center bg-inset text-body p-4">
         <div className="w-full max-w-sm bg-surface border border-line rounded-xl shadow-2xl p-8">{children}</div>
      </div>
   );
}

const inputClass = "w-full bg-inset border border-line rounded-lg px-3 py-2 text-sm focus:outline-none focus:border-accent-line";

function LoginForm({ setup, onDone }: { setup: boolean; onDone: () => void }) {
   const [setupCode, setSetupCode] = useState("");
   const [username, setUsername] = useState("");
   const [password, setPassword] = useState("");
   const [confirm, setConfirm] = useState("");
   const [error, setError] = useState("");
   const [busy, setBusy] = useState(false);

   const submit = async (e: React.FormEvent) => {
      e.preventDefault();
      setError("");
      if (setup && password !== confirm) {
         setError(t("Passwords don't match."));
         return;
      }
      setBusy(true);
      try {
         const res = await fetch(setup ? "/api/auth/setup" : "/api/auth/login", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(setup ? { username, password, setup_code: setupCode.trim() } : { username, password }),
         });
         if (!res.ok) {
            setError(await errorDetail(res, setup ? t("Couldn't create the account.") : t("Couldn't log in.")));
            return;
         }
         onDone();
      } catch {
         setError(t("Can't reach Isopod. Check that it's running."));
      } finally {
         setBusy(false);
      }
   };

   return (
      <Screen>
         <form onSubmit={submit} className="flex flex-col gap-4">
            <div className="flex flex-col items-center gap-2 mb-2 text-center">
               <IsopodLogo />
               <h1 className="text-xl font-bold text-strong">{setup ? t("Set up Isopod") : t("Log in to Isopod")}</h1>
               {setup && <p className="text-sm text-muted">{t("Enter the setup code, then create the admin account. You'll use it to log in to this dashboard.")}</p>}
            </div>
            {setup && (
               <div className="flex flex-col gap-1">
                  <label className="flex flex-col gap-1 text-sm">
                     <span className="font-bold text-soft">{t("Setup code")}</span>
                     <input className={inputClass} type="text" required autoFocus autoComplete="off" spellCheck={false} autoCapitalize="characters"
                        placeholder={t("XXXX-XXXX-XXXX")} aria-describedby="setup-code-help" value={setupCode} onChange={(e) => setSetupCode(e.target.value)} />
                  </label>
                  <p id="setup-code-help" className="text-sm text-muted">
                     {rich("Isopod printed a one-time setup code when it started. On the machine running Isopod, run <0>docker logs isopod</0> to see it, or open the <1>.isopod_setup_code</1> file in Isopod's servers folder.", [<code />, <code />])}
                  </p>
               </div>
            )}
            <label className="flex flex-col gap-1 text-sm">
               <span className="font-bold text-soft">{t("Username")}</span>
               <input className={inputClass} autoComplete="username" autoFocus={!setup} required value={username} onChange={(e) => setUsername(e.target.value)} />
            </label>
            <label className="flex flex-col gap-1 text-sm">
               <span className="font-bold text-soft">{t("Password")}</span>
               <input className={inputClass} type="password" autoComplete={setup ? "new-password" : "current-password"} required minLength={setup ? 8 : undefined} value={password} onChange={(e) => setPassword(e.target.value)} />
            </label>
            {setup && (
               <label className="flex flex-col gap-1 text-sm">
                  <span className="font-bold text-soft">{t("Confirm password")}</span>
                  <input className={inputClass} type="password" autoComplete="new-password" required value={confirm} onChange={(e) => setConfirm(e.target.value)} />
               </label>
            )}
            {error && <p role="alert" className="text-sm text-danger">{error}</p>}
            <button type="submit" disabled={busy} className="flex items-center justify-center gap-2 px-4 py-2 rounded-lg bg-accent hover:bg-accent-hover text-on-solid font-bold text-sm disabled:opacity-50">
               <Lock className="w-4 h-4" /> {setup ? t("Create account") : t("Log in")}
            </button>
         </form>
      </Screen>
   );
}

/** Where an invite link leads: the invited user chooses a password (#64). */
function InviteForm({ code, loggedInAs, onDone, onLeave }: { code: string; loggedInAs: string | null; onDone: () => Promise<void>; onLeave: () => void }) {
   const [username, setUsername] = useState<string | null>(null);
   const [gone, setGone] = useState("");
   const [password, setPassword] = useState("");
   const [confirm, setConfirm] = useState("");
   const [error, setError] = useState("");
   const [busy, setBusy] = useState(false);

   useEffect(() => {
      request("/api/auth/invite", "POST", { code }).then((invite) => setUsername(invite.username), (e) => setGone((e as Error).message));
   }, [code]);

   const submit = async (e: React.FormEvent) => {
      e.preventDefault();
      if (password !== confirm) return setError(t("Passwords don't match."));
      setBusy(true);
      setError("");
      try {
         await request("/api/auth/invite/accept", "POST", { code, password });
         await onDone();
      } catch (e) {
         if (e instanceof RequestError && e.status === 404) setGone(e.message);
         else setError((e as Error).message);
         setBusy(false);
      }
   };

   const leave = <button type="button" onClick={onLeave} className="text-sm text-muted hover:text-strong underline">{loggedInAs ? t("Back to the dashboard") : t("Go to login")}</button>;
   if (gone) return (
      <Screen>
         <div className="flex flex-col items-center text-center gap-4">
            <IsopodLogo />
            <p role="alert" className="text-sm text-soft">{gone}</p>
            {leave}
         </div>
      </Screen>
   );
   if (username === null) return <Screen><div className="flex items-center justify-center gap-2 text-muted"><RefreshCw className="w-5 h-5 animate-spin" /> {t("Loading...")}</div></Screen>;
   return (
      <Screen>
         <form onSubmit={submit} className="flex flex-col gap-4">
            <div className="flex flex-col items-center gap-2 mb-2 text-center">
               <IsopodLogo />
               <h1 className="text-xl font-bold text-strong">{t("Welcome to Isopod")}</h1>
               <p className="text-sm text-muted">{rich("Choose a password for your account. You log in as <0>{username}</0>.", [<strong className="text-body break-all" />], { username })}</p>
               {loggedInAs && <p className="text-sm text-warn">{t("This browser is logged in as {loggedInAs}. Going on logs it in as {username} instead.", { loggedInAs, username })}</p>}
            </div>
            {/* So that a password manager knows what the password is for */}
            <input type="text" autoComplete="username" value={username} readOnly hidden />
            <label className="flex flex-col gap-1 text-sm">
               <span className="font-bold text-soft">{t("Password")}</span>
               <input className={inputClass} type="password" autoFocus autoComplete="new-password" required minLength={8} value={password} onChange={(e) => setPassword(e.target.value)} />
            </label>
            <label className="flex flex-col gap-1 text-sm">
               <span className="font-bold text-soft">{t("Confirm password")}</span>
               <input className={inputClass} type="password" autoComplete="new-password" required value={confirm} onChange={(e) => setConfirm(e.target.value)} />
            </label>
            {error && <p role="alert" className="text-sm text-danger">{error}</p>}
            <button type="submit" disabled={busy} className="flex items-center justify-center gap-2 px-4 py-2 rounded-lg bg-accent hover:bg-accent-hover text-on-solid font-bold text-sm disabled:opacity-50">
               <Lock className="w-4 h-4" /> {t("Set password and log in")}
            </button>
            <div className="text-center">{leave}</div>
         </form>
      </Screen>
   );
}

type Login = { id: string; device: string; created: number; last_used: number | null; current: boolean };

const when = (seconds: number) => new Date(seconds * 1000).toLocaleString(locale(), { dateStyle: "medium", timeStyle: "short" });

function ActiveLogins({ version }: { version: number }) {
   const [logins, setLogins] = useState<Login[] | null>(null);
   const [error, setError] = useState("");
   const [busy, setBusy] = useState(false);

   const load = useCallback(async () => {
      try {
         const res = await fetch("/api/auth/sessions");
         if (res.status === 401) return window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
         if (!res.ok) throw new Error(await errorDetail(res, t("Couldn't load the list of logins.")));
         setLogins(await res.json());
         setError("");
      } catch (e) {
         setError(e instanceof TypeError ? t("Can't reach Isopod.") : (e as Error).message);
      }
   }, []);

   useEffect(() => { load(); }, [load, version]);

   const signOut = async (path: string, method: string) => {
      setBusy(true);
      try {
         const res = await fetch(`/api/auth/sessions/${path}`, { method });
         if (res.status === 401) return window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
         // 404: that login has ended already, which the new list shows
         if (!res.ok && res.status !== 404) throw new Error(await errorDetail(res, t("Couldn't sign out.")));
         // Also when loading the new list fails
         setLogins((prev) => prev && prev.filter((login) => login.current || (path !== "end-others" && login.id !== path)));
         await load();
      } catch (e) {
         setError(e instanceof TypeError ? t("Can't reach Isopod.") : (e as Error).message);
      } finally {
         setBusy(false);
      }
   };

   const others = (logins || []).filter((login) => !login.current);
   const buttonClass = "max-w-full px-3 py-1.5 rounded-lg border border-line hover:bg-hover text-sm font-bold disabled:opacity-50";
   return (
      <section aria-labelledby="active-logins" className="space-y-3 p-4 bg-surface rounded-lg border border-line">
         <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-col flex-1 basis-40 min-w-0">
               <h4 id="active-logins" className="font-bold text-sm">{t("Active logins")}</h4>
               <span className="text-xs text-faint">{t("Browsers that are logged in to this dashboard. If you don't know one, sign it out and change your password.")}</span>
            </div>
            {others.length > 0 && (
               <button type="button" disabled={busy} onClick={() => signOut("end-others", "POST")} className={buttonClass}>{t("Sign out everywhere else")}</button>
            )}
         </div>
         {error && (
            <div role="alert" className="flex items-center justify-between gap-3 text-sm text-danger">
               {error}
               <button type="button" onClick={load} className={buttonClass}>{t("Retry")}</button>
            </div>
         )}
         {!logins && !error && <p className="text-sm text-faint">{t("Loading...")}</p>}
         {logins && (
            <ul className="divide-y divide-line-soft">
               {logins.map((login) => (
                  <li key={login.id} className="flex flex-wrap items-center gap-3 py-2">
                     <MonitorSmartphone className="w-4 h-4 shrink-0 text-faint" />
                     <div className="flex flex-col flex-1 basis-24 min-w-0">
                        <span className="text-sm">{fromBackend(login.device)}{login.current && <span className="ml-2 text-xs font-bold text-accent-text">{t("This browser")}</span>}</span>
                        <span className="text-xs text-faint">
                           {!login.current && `${login.last_used ? t("Last used {time}", { time: when(login.last_used) }) : t("Not used since the last update")} · `}{t("Logged in {time}", { time: when(login.created) })}
                        </span>
                     </div>
                     {!login.current && (
                        <button type="button" disabled={busy} aria-label={t("Sign out {device}", { device: fromBackend(login.device) })} onClick={() => signOut(login.id, "DELETE")} className={buttonClass}>{t("Sign out")}</button>
                     )}
                  </li>
               ))}
            </ul>
         )}
      </section>
   );
}

const ACCOUNT_KINDS: Record<Role, Msg> = {
   admin: msg("Your account is an admin's. It can do everything in this dashboard."),
   operator: msg("Your account can use the servers an admin has chosen for you."),
   viewer: msg("Your account can see the servers an admin has chosen for you, but not change them."),
};

export function AccountSettings() {
   const { username, role, logout } = useAuth();
   const [current, setCurrent] = useState("");
   const [next, setNext] = useState("");
   const [confirm, setConfirm] = useState("");
   const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
   const [busy, setBusy] = useState(false);
   const [passwordChanges, setPasswordChanges] = useState(0);

   const changePassword = async (e: React.FormEvent) => {
      e.preventDefault();
      if (next !== confirm) {
         setMessage({ ok: false, text: t("New passwords don't match.") });
         return;
      }
      setBusy(true);
      try {
         const res = await fetch("/api/auth/password", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ current_password: current, new_password: next }),
         });
         if (!res.ok) {
            setMessage({ ok: false, text: await errorDetail(res, t("Couldn't change the password.")) });
            return;
         }
         setCurrent(""); setNext(""); setConfirm("");
         setPasswordChanges((n) => n + 1);
         setMessage({ ok: true, text: t("Password changed. Other browsers have been logged out.") });
      } catch {
         setMessage({ ok: false, text: t("Can't reach Isopod.") });
      } finally {
         setBusy(false);
      }
   };

   return (
      <div className="space-y-8 animate-in slide-in-from-bottom-2 duration-300">
         <div>
            <h3 className="text-lg font-bold mb-1">{t("Account")}</h3>
            <p className="text-sm text-faint">{t(ACCOUNT_KINDS[role])}</p>
         </div>
         <div className="flex items-center justify-between p-4 bg-surface rounded-lg border border-line">
            <div className="flex flex-col">
               <span className="font-bold text-sm">{t("Logged in as {username}", { username })}</span>
               <span className="text-xs text-faint">{t("Sessions last 30 days.")}</span>
            </div>
            <button onClick={logout} className="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-line hover:bg-hover text-sm font-bold">
               <LogOut className="w-4 h-4" /> {t("Log out")}
            </button>
         </div>
         <ActiveLogins version={passwordChanges} />
         <form onSubmit={changePassword} className="space-y-3 p-4 bg-surface rounded-lg border border-line">
            <span className="font-bold text-sm">{t("Change password")}</span>
            <input className={inputClass} type="password" aria-label={t("Current password")} placeholder={t("Current password")} autoComplete="current-password" required value={current} onChange={(e) => setCurrent(e.target.value)} />
            <input className={inputClass} type="password" aria-label={t("New password")} placeholder={t("New password (at least 8 characters)")} autoComplete="new-password" required minLength={8} value={next} onChange={(e) => setNext(e.target.value)} />
            <input className={inputClass} type="password" aria-label={t("Confirm new password")} placeholder={t("Confirm new password")} autoComplete="new-password" required value={confirm} onChange={(e) => setConfirm(e.target.value)} />
            {message && <p role="alert" className={`text-sm ${message.ok ? "text-ok" : "text-danger"}`}>{message.text}</p>}
            <button type="submit" disabled={busy} className="px-4 py-1.5 rounded-lg bg-accent hover:bg-accent-hover text-on-solid font-bold text-sm disabled:opacity-50">{t("Change password")}</button>
         </form>
      </div>
   );
}
