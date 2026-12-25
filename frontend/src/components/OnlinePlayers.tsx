import { useCallback, useEffect, useState } from "react";
import { Ban, Crown, LogOut, MessageSquare, Navigation, RefreshCw, ShieldCheck, ShieldOff, Undo2, Users } from "lucide-react";
import { HelpButton } from "./HelpButton";
import { usePlayerActions, type BannedPlayer, type PlayerDialogs } from "./usePlayerActions";
import { playerAvatarUrl, showFallbackAvatar } from "../lib/utils";
import { locale, t } from "../lib/i18n";

export interface PlayerList {
   /** False when RCON couldn't be reached, e.g. the server is still finishing startup. */
   available: boolean;
   online: number;
   max: number;
   players: string[];
   /** Bedrock only: gamertag -> XUID, taken from the server log. */
   xuids?: Record<string, string | null>;
}

interface ManagedUser {
   name: string;
   is_op: boolean;
   level: number;
   whitelisted: boolean;
}

interface OnlinePlayersProps extends PlayerDialogs {
   instanceId: string;
   list: PlayerList | undefined;
   onChanged: () => void;
   /** Names only, no actions: they're RCON commands, and Bedrock has no RCON. */
   readOnly?: boolean;
   /** Whether the user may see who's an operator. The list of them comes with the console permission (#64). */
   showOperators?: boolean;
}

const isOnline = (list: PlayerList | undefined, name: string) =>
   !!list?.players.some((p) => p.toLowerCase() === name.toLowerCase());

/** "3/20" player count for a dashboard tile; nothing until the first list arrives. */
export function PlayerCount({ list }: { list: PlayerList | undefined }) {
   if (!list?.available) return null;
   return (
      <span className="text-[11px] text-faint font-mono flex items-center gap-1" title={list.players.join(", ") || t("No players online")} data-testid="player-count">
         <Users className="w-2.5 h-2.5" /> {list.online}/{list.max}
      </span>
   );
}

/** Online players for the side panel, each with kick/ban/op/whitelist/message/teleport actions unless `readOnly`. */
export function OnlinePlayers({ instanceId, list, onChanged, readOnly, showOperators = true, ...dialogs }: OnlinePlayersProps) {
   const [expanded, setExpanded] = useState<string | null>(null);
   // Op and whitelist state lives in User Management, not in the `list` output
   const [users, setUsers] = useState<ManagedUser[]>([]);

   const fetchUsers = useCallback(() =>
      fetch(`/api/instances/${instanceId}/users`)
         .then((res) => (res.ok ? res.json() : null))
         .then((data) => { if (data) setUsers(Array.isArray(data) ? data : []); })
         .catch((e) => console.error("Failed to fetch users", e)),
      [instanceId]);

   // The parent keys this component by instance, so switching servers starts fresh
   useEffect(() => {
      if (showOperators) fetchUsers();
   }, [fetchUsers, showOperators]);

   const actions = usePlayerActions(instanceId, dialogs, (action) => {
      if (["op", "deop", "whitelist_add", "whitelist_remove"].includes(action)) fetchUsers();
      if (action === "kick" || action === "ban") setExpanded(null);
      onChanged();
   });
   const busy = actions.busy;

   if (!list?.available) return null;

   const userFor = (name: string) => users.find((u) => u.name.toLowerCase() === name.toLowerCase());

   const actionButton = "flex items-center gap-1.5 px-2 py-1 rounded text-[11px] font-medium transition-colors disabled:opacity-50 disabled:cursor-not-allowed";

   return (
      <div className="w-full mt-3 px-4" data-testid="online-players">
         <div className="w-full bg-inset border border-line p-2 rounded flex flex-col gap-1.5 shadow-inner">
            <div className="flex justify-between text-[11px] text-muted font-mono">
               <span className="flex items-center gap-1"><Users className="w-3 h-3" /> {t("Players")} <HelpButton topic="online-players" iconClassName="w-3 h-3" /></span>
               <span>{list.online}/{list.max}</span>
            </div>
            {list.players.length === 0 ? (
               <span className="text-[11px] text-faint italic">{t("Nobody online")}</span>
            ) : (
               <ul className="flex flex-col gap-0.5 max-h-56 overflow-auto">
                  {list.players.map((name) => {
                     const user = userFor(name);
                     const isOp = !!user && (user.is_op || user.level > 0);
                     const isWhitelisted = !!user?.whitelisted;
                     const isOpen = expanded === name;
                     if (readOnly) {
                        return (
                           <li key={name} className="flex items-center justify-between px-1.5 py-1 text-xs text-soft" title={list.xuids?.[name] ? t("XUID {xuid}", { xuid: list.xuids[name] }) : undefined}>
                              <span className="truncate">{name}</span>
                              {isOp && <span title={t("Operator")}><Crown className="w-3 h-3 text-warn flex-shrink-0" /></span>}
                           </li>
                        );
                     }
                     return (
                        <li key={name} className="flex flex-col">
                           <button
                              onClick={() => setExpanded(isOpen ? null : name)}
                              className={`flex items-center justify-between px-1.5 py-1 rounded text-left text-xs transition-colors ${isOpen ? "bg-control text-strong" : "text-soft hover:bg-hover-soft"}`}
                              aria-expanded={isOpen}
                           >
                              <span className="truncate">{name}</span>
                              {isOp && <span title={t("Operator")}><Crown className="w-3 h-3 text-warn flex-shrink-0" /></span>}
                           </button>
                           {isOpen && (
                              <div className="grid grid-cols-2 gap-1 p-1.5 animate-in fade-in duration-150">
                                 <button disabled={busy} onClick={() => actions.message(name)} className={`${actionButton} text-soft hover:bg-hover`}>
                                    <MessageSquare className="w-3 h-3" /> {t("Message")}
                                 </button>
                                 <button disabled={busy} onClick={() => actions.teleport(name, list.players)} className={`${actionButton} text-soft hover:bg-hover`}>
                                    <Navigation className="w-3 h-3" /> {t("Teleport")}
                                 </button>
                                 <button disabled={busy} onClick={() => actions.toggleOp(name, isOp)} className={`${actionButton} text-warn hover:bg-warn/10`}>
                                    <Crown className="w-3 h-3" /> {isOp ? t("Deop") : t("Op")}
                                 </button>
                                 <button
                                    disabled={busy}
                                    onClick={() => actions.run(name, isWhitelisted ? "whitelist_remove" : "whitelist_add")}
                                    className={`${actionButton} text-info hover:bg-info/10`}
                                    title={isWhitelisted ? t("Remove from the whitelist") : t("Add to the whitelist")}
                                 >
                                    {isWhitelisted ? <ShieldOff className="w-3 h-3" /> : <ShieldCheck className="w-3 h-3" />} {isWhitelisted ? t("Unwhitelist") : t("Whitelist")}
                                 </button>
                                 <button disabled={busy} onClick={() => actions.kick(name)} className={`${actionButton} text-danger hover:bg-danger/10`}>
                                    <LogOut className="w-3 h-3" /> {t("Kick")}
                                 </button>
                                 <button disabled={busy} onClick={() => actions.ban(name)} className={`${actionButton} text-danger hover:bg-danger/10`}>
                                    <Ban className="w-3 h-3" /> {t("Ban")}
                                 </button>
                              </div>
                           )}
                        </li>
                     );
                  })}
               </ul>
            )}
         </div>
      </div>
   );
}

interface PlayerRowActionsProps extends PlayerDialogs {
   instanceId: string;
   name: string;
   list: PlayerList | undefined;
   /** Server is Online, so RCON actions can run. */
   ready: boolean;
   banned: boolean;
   onChanged: (action: string) => void;
}

/**
 * Live actions for one User Management row: message/teleport/kick need the player online, ban
 * needs the server up. A banned player gets Unban instead, which also works while the server is stopped.
 */
export function PlayerRowActions({ instanceId, name, list, ready, banned, onChanged, ...dialogs }: PlayerRowActionsProps) {
   const actions = usePlayerActions(instanceId, dialogs, onChanged);
   const online = ready && isOnline(list, name);
   const button = "p-1.5 rounded border transition-all disabled:opacity-30 disabled:cursor-not-allowed";
   const offlineHint = ready ? t("{name} isn't online", { name }) : t("Start the server first");
   return (
      <>
         <button type="button" disabled={!online || actions.busy} onClick={() => actions.message(name)} title={online ? t("Message") : offlineHint}
            className={`${button} text-soft border-line hover:bg-hover`}>
            <MessageSquare className="w-3.5 h-3.5" />
         </button>
         <button type="button" disabled={!online || actions.busy} onClick={() => actions.teleport(name, list?.players || [])} title={online ? t("Teleport") : offlineHint}
            className={`${button} text-soft border-line hover:bg-hover`}>
            <Navigation className="w-3.5 h-3.5" />
         </button>
         <button type="button" disabled={!online || actions.busy} onClick={() => actions.kick(name)} title={online ? t("Kick") : offlineHint}
            className={`${button} text-danger border-danger/20 hover:bg-danger/20`}>
            <LogOut className="w-3.5 h-3.5" />
         </button>
         {banned ? (
            <button type="button" disabled={actions.busy} onClick={() => actions.unban(name)} title={t("Unban")}
               className={`${button} text-ok border-ok/40 hover:bg-ok/20`}>
               <Undo2 className="w-3.5 h-3.5" />
            </button>
         ) : (
            <button type="button" disabled={!ready || actions.busy} onClick={() => actions.ban(name)} title={ready ? t("Ban") : t("Start the server first")}
               className={`${button} text-danger border-danger/20 hover:bg-danger/20`}>
               <Ban className="w-3.5 h-3.5" />
            </button>
         )}
      </>
   );
}

/** "Banned" badge for a User Management row. */
export function BannedBadge({ banned }: { banned: boolean }) {
   if (!banned) return null;
   return (
      <span className="px-1.5 py-0.5 rounded text-[11px] font-bold bg-danger/15 border border-danger/40 text-danger" data-testid="user-banned">
         {t("BANNED")}
      </span>
   );
}

/** "Online" badge for a User Management row. */
export function OnlineBadge({ list, name }: { list: PlayerList | undefined; name: string }) {
   if (!isOnline(list, name)) return null;
   return (
      <span className="px-1.5 py-0.5 rounded text-[11px] font-bold bg-ok/15 border border-ok/40 text-ok" data-testid="user-online">
         {t("ONLINE")}
      </span>
   );
}

interface BannedPlayersProps extends PlayerDialogs {
   instanceId: string;
   bans: BannedPlayer[];
   loading: boolean;
   /** Re-read the ban list, e.g. after an unban. */
   refresh: () => void;
}

/** Banned players with an Unban button. Unbanning works whether or not the server is running. */
export function BannedPlayers({ instanceId, bans, loading, refresh, ...dialogs }: BannedPlayersProps) {
   const actions = usePlayerActions(instanceId, dialogs, () => refresh());

   return (
      <div className="bg-surface border border-line rounded-xl overflow-hidden shadow-xl" data-testid="banned-players">
         <div className="px-4 py-3 bg-raised border-b border-line flex justify-between items-center">
            <span className="text-xs font-bold text-body uppercase tracking-wider">{t("Banned Players ({n})", { n: bans.length })}</span>
            <button type="button" onClick={refresh} title={t("Reload ban list")} className="p-1 rounded text-faint hover:text-strong hover:bg-hover transition-colors">
               <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
            </button>
         </div>
         {bans.length === 0 ? (
            <div className="py-6 text-center text-sm text-faint italic">{t("Nobody is banned.")}</div>
         ) : (
            <ul className="divide-y divide-line-soft">
               {bans.map((b) => (
                  <li key={b.name} className="px-5 py-3 flex items-center gap-3 text-xs">
                     <img
                        src={playerAvatarUrl(b.uuid || b.name, 32)}
                        alt=""
                        className="w-7 h-7 rounded bg-sunken border border-line shrink-0"
                        onError={(e) => { showFallbackAvatar(e.currentTarget, b.name, 32); }}
                     />
                     <div className="flex flex-col min-w-0 flex-1">
                        <span className="text-sm font-bold text-body truncate" title={b.name}>{b.name}</span>
                        <span className="text-[11px] text-faint truncate">
                           {b.reason || t("No reason given")}
                           {b.created ? ` · ${new Date(b.created.replace(" ", "T").replace(/ ([+-]\d{2})(\d{2})$/, "$1:$2")).toLocaleDateString(locale())}` : ""}
                           {b.source && b.source !== "Server" && b.source !== "Rcon" ? ` · ${t("by {source}", { source: b.source })}` : ""}
                        </span>
                     </div>
                     <button
                        type="button"
                        disabled={actions.busy}
                        onClick={() => actions.unban(b.name)}
                        className="shrink-0 flex items-center gap-1.5 px-3 py-1 rounded text-[11px] font-bold border bg-ok/10 border-ok/40 text-ok hover:bg-ok/20 transition-all disabled:opacity-50"
                     >
                        <Undo2 className="w-3 h-3" /> {t("Unban")}
                     </button>
                  </li>
               ))}
            </ul>
         )}
      </div>
   );
}
