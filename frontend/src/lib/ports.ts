import { t } from "./i18n.ts";

/** What to add to a message about a restored server whose ports others have now. */
export const movedPorts = (moved?: [number, number][]) =>
   moved?.length ? ` ${t("Its port was taken, so it moved from {ports}.", { ports: moved.map(([from, to]) => t("{from} to {to}", { from, to })).join(", ") })}` : ""
