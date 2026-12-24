import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { request, RequestError } from "../lib/request";

// Matches public() in backend/mod_updates.py
export interface ModUpdate {
   filename: string;
   name: string;
   provider: "modrinth" | "curseforge";
   icon_url: string | null;
   enabled: boolean;
   current: string;
   latest: string;
   version_type: string;
   date: string | null;
   changelog: string;
   url: string | null;
   pinned: boolean;
   needs: { name: string; version: string; url: string | null }[];
   newer: { name: string; version: string; installed: string; can_update: boolean }[];
   needs_later: string[];
   turned_off: string[];
   dropped: string[];
   conflicts: string[];
   blocked: string | null;
}

export interface UpdateCheck {
   id: string;
   mc_version: string;
   checked: number;
   updates: ModUpdate[];
   skipped: { filename: string; name: string; reason: string }[];
}

/** What an update changed in the server's settings: mods held at a version by name, and new entries by list. */
export interface UpdatedSettings {
   pins: Record<string, string>;
   added: Record<string, string[]>;
}

export interface UpdateJob {
   running: boolean;
   step: "download" | "backup" | "install";
   done: number;
   total: number;
   name: string | null;
   updated: { name: string; from: string; to: string }[];
   added: string[];
   failed: { name: string; reason: string }[];
   settings: UpdatedSettings;
   error: string | null;
}

interface ServerState {
   check: UpdateCheck | null;
   job: UpdateJob | null;
   isChecking: boolean;
}

const NOTHING: ServerState = { check: null, job: null, isChecking: false };
const POLL_EVERY = 1000;

/** A mod keeps its update while it's turned on or off. */
export const updateKey = (filename: string) => filename.replace(/\.disabled$/i, "").toLowerCase();

const PIN = /^([^:/\s]+):[A-Za-z0-9]{8}$/;

/** Settings with an update's changes, like _update_env in backend/main.py. Anything else in them stays, also what isn't saved yet. */
export function withModUpdates(env: Record<string, string>, { pins, added }: UpdatedSettings): Record<string, string> {
   const next = { ...env };
   const split = (value?: string) => (value || "").split(",").map(x => x.trim()).filter(Boolean);
   const project = (entry: string) => (entry.match(PIN)?.[1] ?? entry).toLowerCase();
   if (Object.keys(pins).length > 0) for (const key of ["MODRINTH_PROJECTS", "MODRINTH_DISABLED"]) {
      if (next[key]) next[key] = split(next[key]).map(e => pins[project(e)] ? `${e.match(PIN)?.[1] ?? e}:${pins[project(e)]}` : e).join(",");
   }
   for (const [key, names] of Object.entries(added)) {
      const there = new Set(split(next[key]).map(project));
      next[key] = [...split(next[key]), ...names.filter(n => !there.has(n.toLowerCase()))].join(",");
   }
   return next;
}

/** What the last check of each server's mods found, and how the updates of them are going. onDone is called once for each
 *  update this page started or saw running, when it's over and its server is open. */
export function useModUpdates(instanceId: string | null, onDone: (id: string, job: UpdateJob) => void) {
   const [servers, setServers] = useState<Record<string, ServerState>>({});
   const latest = useRef<Record<string, number>>({});
   const unfinished = useRef(new Set<string>());
   const done = useRef(onDone);
   useEffect(() => { done.current = onDone; });
   const { check, job, isChecking } = (instanceId && servers[instanceId]) || NOTHING;

   const change = useCallback((id: string, changes: Partial<ServerState>) => {
      if (changes.job?.running) unfinished.current.add(id);
      setServers(prev => ({ ...prev, [id]: { ...NOTHING, ...prev[id], ...changes } }));
   }, []);

   const next = (id: string) => latest.current[id] = (latest.current[id] ?? 0) + 1;

   /** Whether to ask again: an update is still going. */
   const load = useCallback(async (id: string): Promise<boolean> => {
      const asked = next(id);
      const answer = await request(`/api/instances/${id}/mods/updates`) as Pick<ServerState, "check" | "job"> | null;
      // Something newer is known
      if (!answer || asked !== latest.current[id]) return true;
      const { check, job } = answer;
      if (job?.running) {
         change(id, { check, job });
         return true;
      }
      // How an update went that this page doesn't know is old news. Without a job, Isopod was restarted and forgot it.
      const over = unfinished.current.delete(id) ? job : null;
      const failed = over && (over.error || over.failed.length > 0) ? over : null;
      // One that failed while the Edit window was closed stays until it's dismissed, also when that window asks again
      setServers(prev => {
         const before = prev[id] ?? NOTHING;
         return { ...prev, [id]: { ...before, check, job: failed ?? (!over && before.job && !before.job.running ? before.job : null) } };
      });
      if (over) done.current(id, over);
      return false;
   }, [change]);

   const dismissResult = () => {
      if (instanceId && job && !job.running) change(instanceId, { job: null });
   };

   /** Throws a RequestError if that fails. */
   const runCheck = async (id: string): Promise<UpdateCheck> => {
      change(id, { isChecking: true });
      try {
         const found: UpdateCheck = await request(`/api/instances/${id}/mods/updates/check`, "POST");
         next(id);
         change(id, { check: found, job: null });
         return found;
      } finally {
         change(id, { isChecking: false });
      }
   };

   /** Throws a RequestError if it can't start. */
   const apply = async (filenames: string[]) => {
      if (!instanceId || !check) return;
      const started: UpdateJob = await request(`/api/instances/${instanceId}/mods/updates/apply`, "POST", { check_id: check.id, filenames });
      next(instanceId);
      change(instanceId, { job: started });
   };

   const running = !!job?.running;
   useEffect(() => {
      if (!running || !instanceId) return;
      let stopped = false;
      let timer = 0;
      const poll = async () => {
         let again: boolean;
         try {
            again = await load(instanceId);
         } catch (e) {
            again = (e as RequestError).status !== 404;
         }
         if (again && !stopped) timer = window.setTimeout(poll, POLL_EVERY);
      };
      timer = window.setTimeout(poll, POLL_EVERY);
      return () => { stopped = true; window.clearTimeout(timer); };
   }, [running, instanceId, load]);

   const byFile = useMemo(() => new Map((check?.updates ?? []).map(u => [updateKey(u.filename), u])), [check]);

   return { check, job, isChecking, open: load, runCheck, apply, dismissResult, byFile };
}
