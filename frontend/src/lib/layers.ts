import { useLayoutEffect, useState, type RefObject } from "react";

/** A window or menu on top of the page. Tab stays inside the topmost one, and closing it puts the
 *  focus back where it was. */
interface Layer {
   element: HTMLElement;
   /** What had the focus before, usually the button that opened it */
   opener: HTMLElement | null;
   /** The layer the opener was in, for when the opener is gone by the time this one closes */
   parent?: Layer;
   onEscape?: () => void;
   /** Stays on top of windows that open later, for the tours */
   alwaysOnTop: boolean;
}

const layers: Layer[] = [];

const FOCUSABLE = 'a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]';

const isShown = (element: HTMLElement) => element.isConnected && element.getClientRects().length > 0;

export const focusableIn = (element: HTMLElement) =>
   Array.from(element.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(e => e.tabIndex >= 0 && isShown(e));

const topLayer = () => layers.findLast(l => l.alwaysOnTop) ?? layers[layers.length - 1];

/** True if the topmost window closes itself on Escape, so what's under it has to stay open. It may
 *  already be gone by the time others see the key. */
export const escapeTaken = (e: KeyboardEvent) => e.defaultPrevented || !!topLayer()?.onEscape;

/** False while a menu or window is on top of the element, or if there is none. Shortcuts for a list are
 *  only for when it's what the user is looking at. */
export const isOnTop = (element: HTMLElement | null) => {
   const top = topLayer();
   return !!element && (!top || top.element.contains(element));
};

const keepTabInside = (e: KeyboardEvent, { element }: Layer) => {
   const inside = focusableIn(element);
   if (inside.length === 0) {
      e.preventDefault();
      return;
   }
   const first = inside[0], last = inside[inside.length - 1];
   const active = document.activeElement;
   const outside = !element.contains(active) || active === element;
   if (e.shiftKey ? outside || active === first : outside || active === last) {
      e.preventDefault();
      (e.shiftKey ? last : first).focus();
   }
};

const handleKeyDown = (e: KeyboardEvent) => {
   const top = topLayer();
   if (!top) return;
   if (e.key === "Tab") keepTabInside(e, top);
   else if (e.key === "Escape" && top.onEscape) {
      e.preventDefault();
      top.onEscape();
   }
};

const returnFocus = (layer: Layer) => {
   // Something can cover the opener by now: the side panel does once the window is narrow
   const top = topLayer();
   for (let from: Layer | undefined = layer; from; from = from.parent) {
      if (from.opener && from.opener !== document.body && isShown(from.opener) && (!top || top.element.contains(from.opener))) {
         from.opener.focus({ preventScroll: true });
         return;
      }
   }
   top?.element.focus({ preventScroll: true });
};

/** Makes the element a layer for as long as it's on screen. With `underWindows`, one below every window
 *  that's already open, for a part of the page. */
export function useLayer(ref: RefObject<HTMLElement | null>, { onEscape, alwaysOnTop = false, underWindows = false }: { onEscape?: () => void; alwaysOnTop?: boolean; underWindows?: boolean } = {}) {
   // While rendering, because autoFocus moves the focus before effects run
   const [opened] = useState(() => {
      const opener = document.activeElement as HTMLElement | null;
      return { opener, parent: layers.find(l => l.element.contains(opener)), last: null as HTMLElement | null };
   });

   useLayoutEffect(() => {
      const element = ref.current;
      if (!element) return;
      const layer: Layer = { element, opener: opened.opener, parent: opened.parent, alwaysOnTop };
      if (layers.length === 0) window.addEventListener("keydown", handleKeyDown, true);
      if (underWindows) layers.unshift(layer);
      else layers.push(layer);
      // `last` is for StrictMode, which removes and adds every layer once
      if (topLayer() === layer && !element.contains(document.activeElement)) (opened.last ?? element).focus({ preventScroll: true });
      return () => {
         // Something else may have taken the focus on purpose, such as a window opened from a menu
         const active = document.activeElement;
         const hadFocus = !active || active === document.body || element.contains(active);
         opened.last = element.contains(active) ? active as HTMLElement : null;
         const wasTop = topLayer() === layer;
         layers.splice(layers.indexOf(layer), 1);
         if (layers.length === 0) window.removeEventListener("keydown", handleKeyDown, true);
         if (hadFocus && wasTop) returnFocus(layer);
      };
   }, [ref, opened, alwaysOnTop, underWindows]);

   useLayoutEffect(() => {
      const layer = layers.find(l => l.element === ref.current);
      if (layer) layer.onEscape = onEscape;
   });
}
