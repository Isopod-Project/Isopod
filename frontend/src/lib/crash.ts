// Crash status as reported by the backend's /status endpoint.
export interface CrashInfo {
   /** "isopod": it stopped because Isopod did, which isn't a crash */
   state: "crashed" | "restarting" | "halted" | "recovered" | "isopod";
   time?: number;
   exit_code?: number | null;
   oom_killed?: boolean;
   count?: number;
}

/** Whether to show how the server stopped in place of "Offline". */
export const showsCrash = (crash?: CrashInfo | null): crash is CrashInfo => !!crash && crash.state !== "recovered";

/** Short status text for a crash, e.g. "Crashed (Code: 1)". */
export const crashLabel = (crash: CrashInfo) => {
   if (crash.state === "halted") return crash.oom_killed ? "Out of memory · Crash loop stopped" : "Crash loop stopped";
   if (crash.state === "restarting") return "Restarting after crash";
   if (crash.state === "recovered") return "Recovered from crash";
   if (crash.state === "isopod") return "Stopped with Isopod";
   return crash.oom_killed ? "Out of memory" : `Crashed (Code: ${crash.exit_code ?? "?"})`;
};

// Where the RAM setting lives, for crashes caused by running out of memory (#284)
const RAM_HINT = " Give it more RAM under Edit → Configuration or run fewer servers at once.";

/** What happened, in a sentence, for the sidebar banner. */
export const crashSummary = (crash: CrashInfo) => {
   const cause = crash.oom_killed ? "ran out of memory" : `stopped unexpectedly (exit code ${crash.exit_code ?? "unknown"})`;
   const when = crash.time ? ` at ${new Date(crash.time * 1000).toLocaleTimeString()}` : "";
   const hint = crash.oom_killed ? RAM_HINT : "";
   if (crash.state === "isopod") {
      return `The server stopped${when} because Isopod restarted. To have it start again by itself, set Restart automatically to Always under Edit → Configuration.`;
   }
   if (crash.state === "halted") {
      if (crash.oom_killed) {
         return `The server ran out of memory. Isopod stopped restarting it after ${crash.count ?? "several"} crashes within 2 minutes.${RAM_HINT}`;
      }
      return `The server crashed ${crash.count ?? "several"} times within 2 minutes, so Isopod stopped restarting it. Check the crash report, then start it again when it's fixed.`;
   }
   if (crash.state === "recovered") return `The server ${cause}${when} and was restarted automatically.${hint}`;
   if (crash.state === "restarting") return `The server ${cause}${when}. Docker is restarting it.${hint}`;
   return `The server ${cause}${when}.${hint}`;
};
