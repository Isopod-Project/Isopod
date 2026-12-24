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

export interface UpdateJob {
   running: boolean;
   step: "download" | "backup" | "install";
   done: number;
   total: number;
   name: string | null;
   updated: { name: string; from: string; to: string }[];
   added: string[];
   failed: { name: string; reason: string }[];
   environment: Record<string, string>;
   error: string | null;
}

interface State {
   id: string | null;
   check: UpdateCheck | null;
   job: UpdateJob | null;
}

const NOTHING: State = { id: null, check: null, job: null };
const POLL_EVERY = 1000;

/** A mod keeps its update while it's turned on or off. */
export const updateKey = (filename: string) => filename.replace(/\.disabled$/i, "").toLowerCase();

/** What the last check of a server's mods found, and how the update of them is going. onDone is called once an update
 *  this page saw running is over. */
export function useModUpdates(instanceId: string | null, onDone: (id: string, job: UpdateJob) => void) {
   const [state, setState] = useState<State>(NOTHING);
   const [isChecking, setIsChecking] = useState(false);
   const latest = useRef(0);
   const done = useRef(onDone);
   useEffect(() => { done.current = onDone; });
   // Another server's answers don't count
   const { check, job } = state.id === instanceId ? state : NOTHING;

   const load = useCallback(async (id: string) => {
      const asked = ++latest.current;
      const answer = await request(`/api/instances/${id}/mods/updates`) as { check: UpdateCheck | null; job: UpdateJob | null } | null;
      if (!answer || asked !== latest.current) return null;
      return answer;
   }, []);

   /** For when the Mods tab opens. How an earlier update went is old news. */
   const open = useCallback(async (id: string) => {
      const answer = await load(id);
      if (answer) setState({ id, check: answer.check, job: answer.job?.running ? answer.job : null });
   }, [load]);

   const dismissResult = () => setState(s => s.job?.running ? s : { ...s, job: null });

   /** Throws a RequestError if that fails. */
   const runCheck = async (id: string): Promise<UpdateCheck> => {
      setIsChecking(true);
      try {
         const found: UpdateCheck = await request(`/api/instances/${id}/mods/updates/check`, "POST");
         latest.current++;
         setState({ id, check: found, job: null });
         return found;
      } finally {
         setIsChecking(false);
      }
   };

   /** Throws a RequestError if it can't start. */
   const apply = async (filenames: string[]) => {
      if (!instanceId || !check) return;
      const started: UpdateJob = await request(`/api/instances/${instanceId}/mods/updates/apply`, "POST", { check_id: check.id, filenames });
      latest.current++;
      setState({ id: instanceId, check, job: started });
   };

   const running = !!job?.running;
   useEffect(() => {
      if (!running || !instanceId) return;
      let stopped = false;
      let timer = 0;
      const poll = async () => {
         try {
            const answer = await load(instanceId);
            if (stopped) return;
            if (answer) {
               const { check, job } = answer;
               const isOver = !!job && !job.running;
               // One that went well only gets a short message
               setState({ id: instanceId, check, job: isOver && !job.error && job.failed.length === 0 ? null : job });
               if (isOver) done.current(instanceId, job);
               // Without a job, Isopod was restarted and knows nothing about it anymore
               if (isOver || !job) return;
            }
         } catch (e) {
            if (stopped || (e as RequestError).status === 404) return;
         }
         timer = window.setTimeout(poll, POLL_EVERY);
      };
      timer = window.setTimeout(poll, POLL_EVERY);
      return () => { stopped = true; window.clearTimeout(timer); };
   }, [running, instanceId, load]);

   const byFile = useMemo(() => new Map((check?.updates ?? []).map(u => [updateKey(u.filename), u])), [check]);

   return { check, job, isChecking, open, runCheck, apply, dismissResult, byFile };
}
