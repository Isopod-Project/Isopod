const NAMES: Record<string, string> = {
   VANILLA: "Vanilla", FABRIC: "Fabric", FORGE: "Forge", QUILT: "Quilt", NEOFORGE: "NeoForge",
   PAPER: "Paper", PURPUR: "Purpur", SPIGOT: "Spigot", FOLIA: "Folia",
   MOHIST: "Mohist", YOUER: "Youer", KETTING: "Ketting",
   BEDROCK: "Bedrock", MODRINTH: "Modrinth pack", AUTO_CURSEFORGE: "CurseForge pack",
};

const nameOf = (type: string) => NAMES[type.toUpperCase()] ?? type;

// The image calls it CUSTOM, as it runs the server jar the pack brings (#44)
export const isTechnicPack = (env: Record<string, string>) => env.TYPE === "CUSTOM" && !!env.ISOPOD_TECHNIC;

// What a server runs, for people. A modpack server also says its loader, if that's known.
export const serverTypeName = (type: string, modpackLoader?: string) => {
   const isTechnic = type.toUpperCase() === "CUSTOM" && !!modpackLoader;
   const name = isTechnic ? "Technic pack" : nameOf(type || "VANILLA");
   return (isTechnic || type.toUpperCase() === "MODRINTH") && modpackLoader ? `${nameOf(modpackLoader)} · ${name}` : name;
};
