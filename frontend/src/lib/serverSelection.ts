import { useCallback, useState, type MouseEvent } from "react";

/** Which servers on the dashboard are picked to act on together (#263). That isn't the one that's open in the
 *  side panel. `visible` has their ids in the order shown: a server that isn't on screen is never picked. */
export function useServerSelection(visible: string[]) {
   const [ids, setIds] = useState<string[]>([]);
   // Where Shift + click starts from: the last server that was clicked
   const [anchor, setAnchor] = useState<string | null>(null);

   const toggle = (id: string) => {
      setIds(now => now.includes(id) ? now.filter(i => i !== id) : [...now, id]);
      setAnchor(id);
   };
   return {
      ids: visible.filter(id => ids.includes(id)),
      toggle,
      clear: () => setIds([]),
      /** Forgets servers that are gone, so a new one with the same id isn't picked */
      keepOnly: useCallback((existing: string[]) => setIds(now => now.every(id => existing.includes(id)) ? now : now.filter(id => existing.includes(id))), []),
      selectAll: () => setIds(visible),
      /** Handles a click on a server, and returns false if that's a plain one that should open it */
      click: (e: MouseEvent, id: string): boolean => {
         const adds = e.ctrlKey || e.metaKey;
         if (e.shiftKey) {
            const from = visible.indexOf(anchor ?? id), to = visible.indexOf(id);
            const range = visible.slice(Math.min(from < 0 ? to : from, to), Math.max(from, to) + 1);
            setIds(now => adds ? [...new Set([...now, ...range])] : range);
            if (from < 0) setAnchor(id);
            return true;
         }
         if (adds) {
            toggle(id);
            return true;
         }
         setIds([]);
         setAnchor(id);
         return false;
      },
   };
}

export type BatchResult = { name: string; outcome: "done" | "skipped" | "failed"; reason?: string };

/** Runs `act` for each server, a few at a time: the browser only has six connections, and the dashboard needs some. */
export async function runForEach<T>(items: T[], act: (item: T) => Promise<BatchResult>, atOnce = 3): Promise<BatchResult[]> {
   const results: BatchResult[] = [];
   const queue = items.map((item, i) => ({ item, i }));
   const work = async () => {
      for (let next = queue.shift(); next; next = queue.shift()) results[next.i] = await act(next.item);
   };
   await Promise.all(Array.from({ length: atOnce }, work));
   return results;
}

const servers = (n: number) => `${n} server${n === 1 ? "" : "s"}`;

/** What happened, e.g. "Stopped 2 servers. Skipped Alpha: not running." */
export const summarize = (did: string, results: BatchResult[]) => {
   const named = (outcome: BatchResult["outcome"]) => results.filter(r => r.outcome === outcome);
   const done = named("done"), skipped = named("skipped"), failed = named("failed");
   const lines = [`${did} ${done.length ? servers(done.length) : "no servers"}.`];
   for (const reason of new Set(skipped.map(r => r.reason))) {
      lines.push(`Skipped ${skipped.filter(r => r.reason === reason).map(r => r.name).join(", ")}: ${reason}.`);
   }
   const notes = done.filter(r => r.reason);
   return {
      message: [lines.join(" "), ...[...failed, ...notes].map(r => `${r.name}: ${r.reason}`)].join("\n"),
      failed: failed.length > 0,
      notes: notes.length > 0,
   };
};
