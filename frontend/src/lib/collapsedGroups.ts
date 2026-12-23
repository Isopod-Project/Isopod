import { useCallback, useState } from "react";
import { remember, remembered } from "./storage";

const KEY = "isopod_collapsed_groups";

const load = (): string[] => {
   try {
      const saved = JSON.parse(remembered(KEY) || "[]");
      return Array.isArray(saved) ? saved.filter(name => typeof name === "string") : [];
   } catch {
      return [];
   }
};

/** Which groups on the dashboard are folded away, remembered by this browser under their names. */
export function useCollapsedGroups() {
   const [collapsed, setCollapsed] = useState(load);
   // From what's saved, because another tab can have changed it
   const change = useCallback((next: (names: string[]) => string[]) => {
      const names = [...new Set(next(load()))];
      remember(KEY, names.length ? JSON.stringify(names) : null);
      setCollapsed(names);
   }, []);
   return {
      isCollapsed: (name: string) => collapsed.includes(name),
      toggle: (name: string) => change(names => collapsed.includes(name) ? names.filter(n => n !== name) : [...names, name]),
      expand: useCallback((name: string) => change(names => names.filter(n => n !== name)), [change]),
      rename: (from: string, to: string) => change(names => names.map(n => n === from ? to : n)),
   };
}
