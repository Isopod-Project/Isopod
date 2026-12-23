import type { RefObject } from "react";
import { useLayer } from "../lib/layers";

/** While this is rendered, the element is on top of the page like a window: Tab stays inside, Escape
 *  closes it, and the focus goes back afterwards. For something that is only that at some sizes. */
export function CoveringLayer({ of, onEscape }: { of: RefObject<HTMLElement | null>; onEscape: () => void }) {
   useLayer(of, { onEscape, underWindows: true });
   return null;
}
