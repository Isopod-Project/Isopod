/** The theme setting, on this device. It's an Isopod setting, but the login page can't read those yet: that
    uses the last one seen in this browser (#336). */
const KEY = "isopod_theme";
const deviceIsLight = window.matchMedia("(prefers-color-scheme: light)");

const lastTheme = () => {
   try {
      return localStorage.getItem(KEY) || "Dark";
   } catch {
      return "Dark"; // storage is blocked
   }
};

let theme = lastTheme();
export const initialTheme = theme;

const show = () => {
   const light = theme === "System" ? deviceIsLight.matches : theme === "Light";
   document.documentElement.setAttribute("data-theme", light ? "light" : "dark");
};

/** "Dark", "Light", or "System" for whatever the device uses, also when that changes later. */
export const setTheme = (name: string) => {
   theme = name || "Dark";
   try {
      localStorage.setItem(KEY, theme);
   } catch {
      // Only the login page misses it
   }
   show();
};

deviceIsLight.addEventListener("change", show);
show();
