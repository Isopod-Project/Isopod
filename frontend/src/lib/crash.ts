// Crash status as reported by the backend's /status endpoint.
export interface CrashInfo {
   /** "isopod": it stopped because Isopod did, which isn't a crash */
   state: "crashed" | "restarting" | "halted" | "recovered" | "isopod";
   time?: number;
   exit_code?: number | null;
   oom_killed?: boolean;
   count?: number;
   /** It stopped before it had finished starting. Forge does that with exit code 0. */
   failed_start?: boolean;
   /** Halted for failing to start `count` times in a row, however long that took */
   failed_starts?: boolean;
   /** How many mods of a CurseForge pack still have to be downloaded by hand. 0 if they were all added since. */
   manual_downloads?: number;
}

/** Whether to show how the server stopped in place of "Offline". */
export const showsCrash = (crash?: CrashInfo | null): crash is CrashInfo => !!crash && crash.state !== "recovered";

/** Short status text for a crash, e.g. "Crashed (Code: 1)". */
export const crashLabel = (crash: CrashInfo) => {
   if (crash.state === "halted") return crash.oom_killed ? "Out of memory · Crash loop stopped" : "Crash loop stopped";
   if (crash.state === "restarting") return "Restarting after crash";
   if (crash.state === "recovered") return "Recovered from crash";
   if (crash.state === "isopod") return "Stopped with Isopod";
   if (crash.failed_start && !crash.exit_code && !crash.oom_killed) return "Failed to start";
   return crash.oom_killed ? "Out of memory" : `Crashed (Code: ${crash.exit_code ?? "?"})`;
};

// Where the RAM setting lives, for crashes caused by running out of memory (#284)
const RAM_HINT = " Give it more RAM under Edit → Configuration or run fewer servers at once.";

/** What happened, in a sentence, for the sidebar banner. */
export const crashSummary = (crash: CrashInfo) => {
   const cause = crash.oom_killed ? "ran out of memory" : crash.failed_start ? `failed to start (exit code ${crash.exit_code})` : `stopped unexpectedly (exit code ${crash.exit_code ?? "unknown"})`;
   const when = crash.time ? ` at ${new Date(crash.time * 1000).toLocaleTimeString()}` : "";
   const hint = crash.oom_killed ? RAM_HINT : "";
   if (crash.state === "isopod") {
      return `The server stopped${when} because Isopod restarted. To have it start again by itself, set Restart automatically to Always under Edit → Configuration.`;
   }
   if (crash.manual_downloads === 0) return "The mods you downloaded by hand are in place. Start the server to go on with the install.";
   if (crash.manual_downloads) {
      const mods = crash.manual_downloads === 1 ? "1 mod" : `${crash.manual_downloads} mods`;
      return `The server can't start yet: ${mods} of this pack must be downloaded by hand, because the author doesn't allow automated downloads. Open the crash report for the links and to add the files.`;
   }
   if (crash.state === "halted") {
      const often = crash.failed_starts ? "in a row" : "within 2 minutes";
      if (crash.oom_killed) {
         return `The server ran out of memory. Isopod stopped restarting it after ${crash.count ?? "several"} crashes ${often}.${RAM_HINT}`;
      }
      if (crash.failed_starts) {
         return `The server failed to start ${crash.count ?? "several"} times in a row, so Isopod stopped restarting it. Check the crash report, then start it again when it's fixed.`;
      }
      return `The server crashed ${crash.count ?? "several"} times within 2 minutes, so Isopod stopped restarting it. Check the crash report, then start it again when it's fixed.`;
   }
   if (crash.state === "recovered") return `The server ${cause}${when} and was restarted automatically.${hint}`;
   if (crash.state === "restarting") return `The server ${cause}${when}. Docker is restarting it.${hint}`;
   return `The server ${cause}${when}.${hint}`;
};
