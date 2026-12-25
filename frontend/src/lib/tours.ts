import { msg, type Msg } from "./i18n.ts";

// Dashboard spotlight tours (#302): the first-time walkthrough and per-release "What's New" tours.
// Steps point at elements by their data-tour attribute, so restyling a control doesn't break a tour.
// The backend (/api/tours) only stores which tours this install has seen and the last version the
// dashboard was opened on; deciding what to offer happens here.

export type TourStep = {
   /** Matches a data-tour="..." attribute on the element to highlight. */
   target: string;
   title: Msg;
   body: Msg;
   /** Sets up the dashboard so the target shows, e.g. opens a modal. Runs before every visit. */
   prepare?: (actions: TourActions) => void;
   /** Leaves the step out of this run when false, e.g. server controls when there are no servers. */
   when?: (context: TourContext) => boolean;
};

export type Tour = { id: string; title: Msg; steps: TourStep[] };

/** A release's "What's New" tour, shown once to installs that upgrade to that version or later. */
export type UpdateTour = Tour & { version: string };

/** What the dashboard lets tour steps do. App passes the current functions on each render. */
export type TourActions = {
   closeOverlays: () => void;
   selectFirstServer: () => void;
   openSettings: (tab: string) => void;
};

export type TourContext = { serverCount: number };

export type TourState = { seen: string[]; last_version: string | null; current_version: string };

/** The first-time walkthrough. Also replayable from Settings > General. */
export const WELCOME_TOUR: Tour = {
   id: "welcome",
   title: msg("Dashboard walkthrough"),
   steps: [
      {
         target: "add-instance",
         title: msg("Add a server"),
         body: msg("Start here. Create a Java or Bedrock server, import a Modrinth or CurseForge modpack, or bring in an existing server."),
         prepare: (a) => a.closeOverlays(),
      },
      {
         target: "server-list",
         title: msg("Your servers"),
         body: msg("Every server shows up here with its status light. Click one to select it, or right-click it for quick actions like moving it into a group."),
         prepare: (a) => a.closeOverlays(),
      },
      {
         target: "server-power",
         title: msg("Start and stop"),
         body: msg("The selected server's controls. Start it, stop it safely, or restart it. The address players join with is listed below."),
         prepare: (a) => { a.closeOverlays(); a.selectFirstServer(); },
         when: (c) => c.serverCount > 0,
      },
      {
         target: "server-edit",
         title: msg("Edit a server"),
         body: msg("Edit opens the console, players, version and loader, files, world, server settings, backups and mods, each in its own tab."),
         prepare: (a) => { a.closeOverlays(); a.selectFirstServer(); },
         when: (c) => c.serverCount > 0,
      },
      {
         target: "settings-button",
         title: msg("Settings"),
         body: msg("Defaults for new servers, theme, Isopod updates, your CurseForge API key and your account. You can replay this walkthrough from Settings > General."),
         prepare: (a) => a.closeOverlays(),
      },
      {
         target: "help-button",
         title: msg("Help"),
         body: msg("Opens the Isopod wiki. Most panels have their own ? button that jumps to the matching wiki section."),
         prepare: (a) => a.closeOverlays(),
      },
   ],
};

/**
 * "What's New" tours, keyed by the release that introduced the controls they point at.
 * A release with no user-facing UI changes adds nothing here. Keep each tour to 2-5 steps.
 */
export const UPDATE_TOURS: UpdateTour[] = [
   {
      id: "whats-new-v0.6.0",
      version: "v0.6.0",
      title: msg("What's new in v0.6.0"),
      steps: [
         {
            target: "settings-button",
            title: msg("Dashboard walkthrough"),
            body: msg("Isopod now has a guided walkthrough of the dashboard. It lives in Settings."),
            prepare: (a) => a.closeOverlays(),
         },
         {
            target: "replay-walkthrough",
            title: msg("Replay it any time"),
            body: msg("Settings > General has a Replay button that runs the walkthrough again."),
            prepare: (a) => a.openSettings("general"),
         },
      ],
   },
];

/** Compares "v1.2.3" style versions. Pre-release suffixes (v1.2.3-rc1) sort before the release. */
export function compareVersions(a: string, b: string): number {
   const parse = (v: string) => {
      const m = /^v?(\d+)\.(\d+)\.(\d+)(.*)$/.exec(v.trim());
      return m ? { nums: [Number(m[1]), Number(m[2]), Number(m[3])], pre: m[4] } : { nums: [0, 0, 0], pre: v };
   };
   const pa = parse(a), pb = parse(b);
   for (let i = 0; i < 3; i++) if (pa.nums[i] !== pb.nums[i]) return pa.nums[i] - pb.nums[i];
   if (pa.pre === pb.pre) return 0;
   if (!pa.pre) return 1;
   if (!pb.pre) return -1;
   return pa.pre < pb.pre ? -1 : 1;
}

export function isTourState(data: unknown): data is TourState {
   const d = data as TourState;
   return !!d && typeof d === "object" && Array.isArray(d.seen) && typeof d.current_version === "string"
      && (d.last_version === null || typeof d.last_version === "string");
}

/** What to offer when the dashboard opens. */
export type TourOffer =
   | { kind: "welcome"; tour: Tour }
   | { kind: "update"; tour: Tour; ids: string[] };

/**
 * Decide what to offer from the saved state.
 * - No last version means a new install: offer the walkthrough until it's taken or skipped.
 *   Update tours are never shown to it, so it doesn't see tours for releases it never ran.
 * - An older last version means an upgrade: offer the update tours for every release after it,
 *   up to the running one, that haven't been seen. Several releases' tours run as one tour.
 */
export function pickOffer(state: TourState, updateTours: UpdateTour[] = UPDATE_TOURS): TourOffer | null {
   if (state.last_version === null) {
      return state.seen.includes(WELCOME_TOUR.id) ? null : { kind: "welcome", tour: WELCOME_TOUR };
   }
   if (compareVersions(state.last_version, state.current_version) >= 0) return null;
   const pending = updateTours
      .filter((t) => compareVersions(t.version, state.last_version!) > 0
         && compareVersions(t.version, state.current_version) <= 0
         && !state.seen.includes(t.id))
      .sort((a, b) => compareVersions(a.version, b.version));
   if (pending.length === 0) return null;
   const newest = pending[pending.length - 1];
   return {
      kind: "update",
      ids: pending.map((t) => t.id),
      tour: { id: newest.id, title: newest.title, steps: pending.flatMap((t) => t.steps) },
   };
}
