import { msg } from "./i18n.ts";

// Pumpkin servers (TYPE=PUMPKIN, #88). Matches backend/pumpkin.py.
export const isPumpkinType = (type?: string) => (type || "").toUpperCase() === "PUMPKIN";

// Edit window tabs for what Pumpkin can't do: it runs no mods or plugins from here, and stays a Pumpkin server
export const PUMPKIN_HIDDEN_TABS = ["loader", "mods", "resource-pack"];

export const PUMPKIN_NOTE = msg("Pumpkin is a new Minecraft server written in Rust. It starts in a second and uses little memory, but it's unfinished: parts of the game are missing or work differently, and an update can break a world. Keep backups, and don't use it for a world you can't lose. It can't run mods, plugins or modpacks for Java servers, and can't be changed to another server type later.");
