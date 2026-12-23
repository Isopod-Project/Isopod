import { remember, remembered } from "./storage";

/** The theme setting, on this device. It's an Isopod setting, but the login page can't read those yet: that
    uses the last saved one seen in this browser (#336). */
const KEY = "isopod_theme";
const deviceIsLight = window.matchMedia("(prefers-color-scheme: light)");

let saved = remembered(KEY) || "Dark";
let shown = saved;

const show = () => {
   const light = shown === "System" ? deviceIsLight.matches : shown === "Light";
   document.documentElement.setAttribute("data-theme", light ? "light" : "dark");
};

/** "Dark", "Light", or "System" for whatever the device uses, also when that changes later. */
export const setTheme = (name: string) => {
   shown = name || "Dark";
   show();
};

export const savedTheme = () => saved;

/** Only for a theme that is saved, not one that is being tried out in Settings */
export const rememberTheme = (name: string) => {
   saved = name || "Dark";
   remember(KEY, saved);
};

/** For the login page, which has no settings of its own: a theme saved in another tab applies here too.
    Returns what stops it. */
export const followSavedTheme = () => {
   const onStorage = (e: StorageEvent) => {
      if (e.key !== KEY) return;
      saved = e.newValue || "Dark";
      setTheme(saved);
   };
   window.addEventListener("storage", onStorage);
   return () => window.removeEventListener("storage", onStorage);
};

deviceIsLight.addEventListener("change", show);
show();
