import { msg, t, type Msg } from "./i18n.ts";

const NAMES: Record<string, string> = {
   VANILLA: "Vanilla", FABRIC: "Fabric", FORGE: "Forge", QUILT: "Quilt", NEOFORGE: "NeoForge",
   PAPER: "Paper", PURPUR: "Purpur", SPIGOT: "Spigot", FOLIA: "Folia",
   MOHIST: "Mohist", YOUER: "Youer", KETTING: "Ketting", PUMPKIN: "Pumpkin",
   BEDROCK: "Bedrock",
};
const PACKS: Record<string, Msg> = { MODRINTH: msg("Modrinth pack"), AUTO_CURSEFORGE: msg("CurseForge pack") };

const nameOf = (type: string) => {
   const pack = PACKS[type.toUpperCase()];
   return pack ? t(pack) : NAMES[type.toUpperCase()] ?? type;
};

// The image calls it CUSTOM, as it runs the server jar the pack brings (#44)
export const isTechnicPack = (env: Record<string, string>) => env.TYPE === "CUSTOM" && !!env.ISOPOD_TECHNIC;

// What a server runs, for people. A modpack server also says its loader, if that's known.
export const serverTypeName = (type: string, modpackLoader?: string) => {
   const isTechnic = type.toUpperCase() === "CUSTOM" && !!modpackLoader;
   const name = isTechnic ? t("Technic pack") : nameOf(type || "VANILLA");
   return (isTechnic || type.toUpperCase() === "MODRINTH") && modpackLoader ? `${nameOf(modpackLoader)} · ${name}` : name;
};

// Types whose Minecraft version comes from a modpack, or from a jar that Isopod doesn't know (#420)
const OWN_VERSION = new Set(["MODRINTH", "AUTO_CURSEFORGE", "CURSEFORGE", "FTBA", "CUSTOM"]);
export const hasOwnVersion = (type?: string) => OWN_VERSION.has((type ?? "").toUpperCase());
