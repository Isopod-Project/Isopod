import { msg, type Msg } from "./i18n.ts";

// Servers that run mods and plugins together. Matches HYBRIDS in backend/hybrids.py
export const HYBRIDS: Record<string, { name: string; loader: string; plugins: Msg; bestVersion: string }> = {
   MOHIST: { name: "Mohist", loader: "Forge", plugins: msg("Paper, Spigot or Bukkit"), bestVersion: "1.20.1" },
   YOUER: { name: "Youer", loader: "NeoForge", plugins: msg("Paper, Spigot or Bukkit"), bestVersion: "1.21.1" },
   KETTING: { name: "Ketting", loader: "Forge", plugins: msg("Spigot or Bukkit"), bestVersion: "1.20.1" },
};

export const hybridOf = (type?: string) => HYBRIDS[(type || "").toUpperCase()];
