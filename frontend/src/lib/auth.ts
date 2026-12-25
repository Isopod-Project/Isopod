import { createContext, useContext } from "react";

export type Role = "admin" | "operator" | "viewer";
export type Permission = "control" | "console" | "files" | "backups" | "configure";
/** What someone may do per server ID, or under "*" for all servers. */
export type Access = Record<string, Permission[]>;
export const ALL_SERVERS = "*";

export type AuthContextValue = {
   username: string | null;
   role: Role;
   isAdmin: boolean;
   /** Whether the user has all of these permissions on a server. The backend checks them too; this is for not showing what wouldn't work. */
   can: (server: string | null | undefined, ...needed: Permission[]) => boolean;
   logout: () => Promise<void>;
   /** The code of the dashboard language they chose, or null for the browser's */
   language: string | null;
   /** Saves it and shows the dashboard in it. Fails if it can't be saved. */
   chooseLanguage: (language: string | null) => Promise<void>;
};

/** Only what's really in there: a server can have an ID such as "constructor", which every object has. */
export const accessTo = (access: Access, server: string): Permission[] | undefined => Object.hasOwn(access, server) ? access[server] : undefined;

/** The same rules as User.permissions in backend/access.py. */
export function mayUse(role: Role, access: Access, server: string | null | undefined, needed: Permission[]): boolean {
   if (role === "admin") return true;
   const granted = server ? accessTo(access, server) ?? accessTo(access, ALL_SERVERS) : undefined;
   return !!granted && (role === "operator" || !needed.length) && needed.every(p => granted.includes(p));
}

export const AuthContext = createContext<AuthContextValue>({
   username: null, role: "viewer", isAdmin: false, can: () => false, logout: async () => {}, language: null, chooseLanguage: async () => {},
});

/** The logged-in user, what they may do, and a logout action, provided by AuthGate. */
export const useAuth = () => useContext(AuthContext);

export const ACCESS_CHANGED_EVENT = "isopod:access-changed";
/** Something was refused: an admin may have changed what this user can do. */
export const recheckAccess = () => window.dispatchEvent(new Event(ACCESS_CHANGED_EVENT));

const INVITE = "#invite=";
/** After the #, so that it isn't sent along when the page is loaded or written to a log. */
export const inviteLink = (code: string) => `${window.location.origin}/${INVITE}${code}`;
export const inviteCode = () => window.location.hash.startsWith(INVITE) ? window.location.hash.slice(INVITE.length) : null;
