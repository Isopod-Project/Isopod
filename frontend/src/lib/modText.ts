import { t } from "./i18n.ts";


/** The same text about plugins */
export const aboutPlugins = (text: string) => text.replace(/\bmod(s?)\b/g, "plugin$1").replace(/\bMod(s?)\b/g, "Plugin$1");

/** Like t, for texts about mods: on a plugin server, says plugins instead. Both have a translation. Leaves the vars alone. */
export const modTextFor = (isPluginServer: boolean) => (text: string, vars?: Record<string, unknown>) =>
   t(isPluginServer ? aboutPlugins(text) : text, vars);
export type ModText = ReturnType<typeof modTextFor>;
