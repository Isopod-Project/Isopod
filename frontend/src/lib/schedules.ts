export type ScheduleAction = "restart" | "stop" | "start" | "command";
export type IntervalUnit = "minutes" | "hours" | "days";

/** When it runs: `cron` with its time zone, or `every` and `unit`. */
export interface ScheduleTimes {
   cron: string | null;
   timezone: string | null;
   every: number | null;
   unit: IntervalUnit | null;
}

export interface Schedule extends ScheduleTimes {
   id: string;
   name: string;
   action: ScheduleAction;
   command: string;
   enabled: boolean;
   next_at: number | null;
   last: { time: number; result: "done" | "skipped" | "failed"; text: string } | null;
}

/** What the form holds. Every way to say when keeps what was typed, so switching between them loses nothing. */
export interface ScheduleDraft {
   name: string;
   action: ScheduleAction;
   command: string;
   when: "clock" | "interval" | "cron";
   time: string;
   /** 0 is Sunday */
   days: number[];
   every: string;
   unit: IntervalUnit;
   cron: string;
   timezone: string;
}

export const ACTION_LABELS: Record<ScheduleAction, string> = {
   restart: "Restart the server", stop: "Stop the server", start: "Start the server", command: "Run a console command",
};
export const DAY_NAMES = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const EVERY_DAY = [0, 1, 2, 3, 4, 5, 6];

export const browserTimeZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";

export const newDraft = (): ScheduleDraft => ({
   name: "", action: "restart", command: "", when: "clock", time: "04:00", days: EVERY_DAY,
   every: "6", unit: "hours", cron: "0 4 * * *", timezone: browserTimeZone(),
});

/** The time and days of a cron expression that is no more than that, such as "30 4 * * 1,3". */
export function clockFromCron(cron: string): { time: string; days: number[] } | null {
   const match = /^(\d{1,2}) (\d{1,2}) \* \* (\*|[0-7](?:,[0-7])*)$/.exec(cron);
   if (!match || Number(match[1]) > 59 || Number(match[2]) > 23) return null;
   const days = match[3] === "*" ? EVERY_DAY : [...new Set(match[3].split(",").map(d => Number(d) % 7))].sort();
   return { time: `${match[2].padStart(2, "0")}:${match[1].padStart(2, "0")}`, days };
}

export function cronFromClock(time: string, days: number[]): string {
   const [hour, minute] = time.split(":").map(Number);
   return `${minute} ${hour} * * ${days.length === 7 ? "*" : [...days].sort().join(",")}`;
}

export function draftOf(schedule: Schedule): ScheduleDraft {
   const draft = { ...newDraft(), name: schedule.name, action: schedule.action, command: schedule.command };
   if (!schedule.cron) return { ...draft, when: "interval", every: String(schedule.every), unit: schedule.unit ?? "hours" };
   const clock = clockFromCron(schedule.cron);
   return { ...draft, cron: schedule.cron, timezone: schedule.timezone ?? "UTC", when: clock ? "clock" : "cron", ...clock };
}

/** What to send, or what is still missing. */
export function timesOf(draft: ScheduleDraft): ScheduleTimes | string {
   if (draft.when === "interval") {
      const every = Number(draft.every);
      if (!/^\d+$/.test(draft.every.trim()) || every < 1) return "Type a whole number, 1 or higher.";
      return { cron: null, timezone: null, every, unit: draft.unit };
   }
   if (draft.when === "clock") {
      if (!draft.time) return "Choose a time.";
      if (!draft.days.length) return "Choose at least one day.";
      return { cron: cronFromClock(draft.time, draft.days), timezone: draft.timezone, every: null, unit: null };
   }
   if (!draft.cron.trim()) return "Type a cron expression.";
   return { cron: draft.cron.trim(), timezone: draft.timezone, every: null, unit: null };
}

const clockText = (time: string) => {
   const [hour, minute] = time.split(":").map(Number);
   return new Date(2000, 0, 1, hour, minute).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
};

export function describeTimes(times: ScheduleTimes, here = browserTimeZone()): string {
   if (!times.cron) return times.every === 1 ? `Every ${times.unit?.slice(0, -1)}` : `Every ${times.every} ${times.unit}`;
   const clock = clockFromCron(times.cron);
   const days = clock?.days.join("");
   const when = !clock ? `Cron: ${times.cron}`
      : `${days === "0123456" ? "Every day" : days === "12345" ? "Monday to Friday" : days === "06" ? "Saturday and Sunday"
         : clock.days.map(d => clock.days.length === 1 ? `Every ${DAY_NAMES[d]}` : DAY_NAMES[d].slice(0, 3)).join(", ")} at ${clockText(clock.time)}`;
   return times.timezone && times.timezone !== here ? `${when} (${times.timezone.replaceAll("_", " ")})` : when;
}

export const timeZones = (selected: string): string[] => {
   const known = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [];
   return [...new Set([...known, "UTC", browserTimeZone(), selected])].sort();
};
