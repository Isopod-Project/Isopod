import { locale, msg, t, tn } from "./i18n.ts";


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
   if (crash.state === "halted") return crash.oom_killed ? t("Out of memory · Crash loop stopped") : t("Crash loop stopped");
   if (crash.state === "restarting") return t("Restarting after crash");
   if (crash.state === "recovered") return t("Recovered from crash");
   if (crash.state === "isopod") return t("Stopped with Isopod");
   if (crash.failed_start && !crash.exit_code && !crash.oom_killed) return t("Failed to start");
   return crash.oom_killed ? t("Out of memory") : t("Crashed (Code: {code})", { code: crash.exit_code ?? "?" });
};

// Where the RAM setting lives, for crashes caused by running out of memory (#284)
const RAM_HINT = msg("Give it more RAM under Edit → Configuration or run fewer servers at once.");

/** What happened, in a sentence, for the sidebar banner. */
export const crashSummary = (crash: CrashInfo) => {
   const time = crash.time ? new Date(crash.time * 1000).toLocaleTimeString(locale()) : "";
   const code = crash.exit_code ?? t("unknown");
   const happened = crash.oom_killed ? time ? t("The server ran out of memory at {time}.", { time }) : t("The server ran out of memory.")
      : crash.failed_start ? time ? t("The server failed to start (exit code {code}) at {time}.", { code, time }) : t("The server failed to start (exit code {code}).", { code })
      : time ? t("The server stopped unexpectedly (exit code {code}) at {time}.", { code, time }) : t("The server stopped unexpectedly (exit code {code}).", { code });
   const sentences = (...parts: (string | false | undefined)[]) => parts.filter(Boolean).join(" ");
   const hint = crash.oom_killed && t(RAM_HINT);
   if (crash.state === "isopod") {
      return sentences(time ? t("The server stopped at {time} because Isopod restarted.", { time }) : t("The server stopped because Isopod restarted."),
         t("To have it start again by itself, set Restart automatically to Always under Edit → Configuration."));
   }
   if (crash.manual_downloads === 0) return t("The mods you downloaded by hand are in place. Start the server to go on with the install.");
   if (crash.manual_downloads) {
      return tn(crash.manual_downloads,
         "The server can't start yet: {n} mod of this pack must be downloaded by hand, because the author doesn't allow automated downloads. Open the crash report for the links and to add the files.",
         "The server can't start yet: {n} mods of this pack must be downloaded by hand, because the author doesn't allow automated downloads. Open the crash report for the links and to add the files.");
   }
   if (crash.state === "halted") {
      const count = crash.count ?? t("several");
      if (crash.oom_killed) {
         return sentences(t("The server ran out of memory."), crash.failed_starts
            ? t("Isopod stopped restarting it after {count} crashes in a row.", { count })
            : t("Isopod stopped restarting it after {count} crashes within 2 minutes.", { count }), hint);
      }
      return sentences(crash.failed_starts
         ? t("The server failed to start {count} times in a row, so Isopod stopped restarting it.", { count })
         : t("The server crashed {count} times within 2 minutes, so Isopod stopped restarting it.", { count }),
         t("Check the crash report, then start it again when it's fixed."));
   }
   return sentences(happened, crash.state === "recovered" && t("It was restarted automatically."), crash.state === "restarting" && t("Docker is restarting it."), hint);
};
