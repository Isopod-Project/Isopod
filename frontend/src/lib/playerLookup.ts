import { t } from "./i18n.ts";

export type Player = { name: string; uuid: string };
/** Why a typed name shows no player: there's none, or nobody could tell. */
export type LookupProblem = "" | "missing" | "unverified";

/** The Java account with this name, or null if there's none. Throws if that couldn't be found out. */
export async function lookupPlayer(name: string): Promise<Player | null> {
   const res = await fetch(`https://playerdb.co/api/player/minecraft/${encodeURIComponent(name)}`, { signal: AbortSignal.timeout(10_000) });
   const data = await res.json();
   const player = data.data?.player;
   if (data.success && player) return { name: player.username, uuid: player.id };
   // It also answers "no success" when Mojang can't be reached
   if (data.code === "minecraft.invalid_username") return null;
   throw new Error(data.message || t("playerdb.co answered {status}", { status: res.status }));
}

export const lookupMessage = (problem: LookupProblem) => problem === "missing"
   ? t("There's no Java account with this name. Check the spelling.")
   : t("Couldn't check this name, so make sure it's spelled right. You can still add it.");
