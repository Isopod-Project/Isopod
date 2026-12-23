/** What this browser remembers. It's only ever nice to have: browsers can block it, and then reading it throws. */
export const remembered = (key: string) => {
   try {
      return localStorage.getItem(key);
   } catch {
      return null;
   }
};

/** null forgets it */
export const remember = (key: string, value: string | null) => {
   try {
      if (value === null) localStorage.removeItem(key);
      else localStorage.setItem(key, value);
   } catch {
      // Blocked or full
   }
};
