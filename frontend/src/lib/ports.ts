/** What to add to a message about a restored server whose ports others have now. */
export const movedPorts = (moved?: [number, number][]) =>
   moved?.length ? ` Its port was taken, so it moved from ${moved.map(([from, to]) => `${from} to ${to}`).join(", ")}.` : ""
