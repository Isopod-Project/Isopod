// Servers that run mods and plugins together. Matches HYBRIDS in backend/hybrids.py
export const HYBRIDS: Record<string, { name: string; loader: string; bestVersion: string }> = {
   MOHIST: { name: "Mohist", loader: "Forge", bestVersion: "1.20.1" },
   YOUER: { name: "Youer", loader: "NeoForge", bestVersion: "1.21.1" },
   KETTING: { name: "Ketting", loader: "Forge", bestVersion: "1.20.1" },
};

export const hybridOf = (type?: string) => HYBRIDS[(type || "").toUpperCase()];
