// The backend's CurseForge errors that a key in Settings would fix end with this (#178)
export const CURSEFORGE_KEY_HINT = "Settings → CurseForge";
export const isCurseForgeKeyError = (message: string) => message.includes(CURSEFORGE_KEY_HINT);
