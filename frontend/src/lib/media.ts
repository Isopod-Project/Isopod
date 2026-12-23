import { useSyncExternalStore } from "react";

/** Whether a media query applies, also when that changes */
export const useMedia = (query: string) => useSyncExternalStore((changed) => {
   const media = window.matchMedia(query);
   media.addEventListener("change", changed);
   return () => media.removeEventListener("change", changed);
}, () => window.matchMedia(query).matches);
