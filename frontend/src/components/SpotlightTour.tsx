import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Compass, X } from "lucide-react";
import type { Tour, TourActions, TourContext, TourOffer, TourStep } from "../lib/tours";

// Spotlight tour engine (#302). Dims the dashboard, rings the step's target element and shows a
// step card next to it. Steps whose target isn't on screen are skipped, so a tour never gets stuck.

const TARGET_WAIT_MS = 1500;
const PAD = 6;
const GUTTER = 16;
const CARD_WIDTH = 340;

type Rect = { top: number; left: number; width: number; height: number };

const findTarget = (name: string) => {
   const el = document.querySelector<HTMLElement>(`[data-tour="${name}"]`);
   if (!el) return null;
   const r = el.getBoundingClientRect();
   return r.width > 0 && r.height > 0 ? el : null;
};

const sameRect = (a: Rect | null, b: Rect | null) =>
   !!a && !!b && a.top === b.top && a.left === b.left && a.width === b.width && a.height === b.height;

interface SpotlightTourProps {
   tour: Tour;
   context: TourContext;
   actions: React.RefObject<TourActions>;
   /** "done" after the last step, "dismissed" when skipped or closed with Escape. */
   onFinish: (reason: "done" | "dismissed") => void;
}

export function SpotlightTour({ tour, context, actions, onFinish }: SpotlightTourProps) {
   // The steps for this run are fixed when the tour starts, so the counter doesn't jump around
   const [steps] = useState<TourStep[]>(() => tour.steps.filter((s) => !s.when || s.when(context)));
   const [index, setIndex] = useState(0);
   const [direction, setDirection] = useState<1 | -1>(1);
   // The target's position, tagged with its step so a new step starts with no spotlight
   const [placed, setPlaced] = useState<{ index: number; rect: Rect } | null>(null);
   const [viewport, setViewport] = useState({ w: window.innerWidth, h: window.innerHeight });
   const cardRef = useRef<HTMLDivElement>(null);
   const nextRef = useRef<HTMLButtonElement>(null);
   const finishRef = useRef(onFinish);
   useLayoutEffect(() => {
      finishRef.current = onFinish;
   });

   const step = steps[index];
   const rect = placed?.index === index ? placed.rect : null;

   // Put focus back where it was when the tour closes
   useEffect(() => {
      const previous = document.activeElement as HTMLElement | null;
      return () => previous?.focus?.();
   }, []);

   useEffect(() => {
      if (steps.length === 0) finishRef.current("done");
   }, [steps.length]);

   const go = useCallback((delta: 1 | -1) => {
      setDirection(delta);
      if (index + delta >= steps.length) finishRef.current("done");
      else setIndex(Math.max(0, index + delta));
   }, [index, steps.length]);

   // Prepare the step, wait for its target, then follow it as the page moves
   useEffect(() => {
      if (!step) return;
      step.prepare?.(actions.current);
      let frame = 0;
      let found: HTMLElement | null = null;
      let last: Rect | null = null;
      const started = performance.now();
      const tick = () => {
         if (!found || !found.isConnected) {
            found = findTarget(step.target);
            if (found) {
               found.scrollIntoView({ block: "nearest", inline: "nearest" });
            } else if (performance.now() - started > TARGET_WAIT_MS) {
               // Missing target: move on in the direction the user was going
               if (direction === 1 || index === 0) go(1);
               else go(-1);
               return;
            }
         }
         if (found) {
            const r = found.getBoundingClientRect();
            const next = { top: r.top, left: r.left, width: r.width, height: r.height };
            if (!sameRect(next, last)) {
               last = next;
               setPlaced({ index, rect: next });
            }
         }
         frame = requestAnimationFrame(tick);
      };
      frame = requestAnimationFrame(tick);
      return () => cancelAnimationFrame(frame);
      // Re-run only when the step changes
      // eslint-disable-next-line react-hooks/exhaustive-deps
   }, [index, step]);

   useEffect(() => {
      const onResize = () => setViewport({ w: window.innerWidth, h: window.innerHeight });
      window.addEventListener("resize", onResize);
      return () => window.removeEventListener("resize", onResize);
   }, []);

   useEffect(() => {
      if (rect) nextRef.current?.focus({ preventScroll: true });
   }, [index, rect !== null]); // eslint-disable-line react-hooks/exhaustive-deps

   // Escape closes, arrows move, and Tab stays inside the step card
   useEffect(() => {
      const onKey = (e: KeyboardEvent) => {
         if (e.key === "Escape") {
            e.preventDefault();
            e.stopPropagation();
            finishRef.current("dismissed");
         } else if (e.key === "ArrowRight") {
            e.preventDefault();
            go(1);
         } else if (e.key === "ArrowLeft") {
            e.preventDefault();
            go(-1);
         } else if (e.key === "Tab" && cardRef.current) {
            const focusable = Array.from(cardRef.current.querySelectorAll<HTMLElement>("button:not([disabled])"));
            if (focusable.length === 0) return;
            const first = focusable[0], last = focusable[focusable.length - 1];
            const active = document.activeElement;
            if (!cardRef.current.contains(active)) {
               e.preventDefault();
               first.focus();
            } else if (e.shiftKey && active === first) {
               e.preventDefault();
               last.focus();
            } else if (!e.shiftKey && active === last) {
               e.preventDefault();
               first.focus();
            }
         }
      };
      // Capture phase, so dashboard shortcuts and modals underneath don't also react
      window.addEventListener("keydown", onKey, true);
      return () => window.removeEventListener("keydown", onKey, true);
   }, [go]);

   const [cardHeight, setCardHeight] = useState(180);
   useLayoutEffect(() => {
      if (cardRef.current) setCardHeight(cardRef.current.offsetHeight);
   }, [index, rect, viewport]);

   if (!step) return null;

   const narrow = viewport.w < 640;
   const cardWidth = Math.min(CARD_WIDTH, viewport.w - GUTTER * 2);
   let cardStyle: React.CSSProperties;
   if (!rect) {
      cardStyle = { visibility: "hidden", top: 0, left: GUTTER, width: cardWidth };
   } else if (narrow) {
      // Phones: dock the card to whichever edge the target isn't near
      const targetLow = rect.top + rect.height / 2 > viewport.h / 2;
      cardStyle = targetLow
         ? { top: GUTTER, left: GUTTER, right: GUTTER }
         : { bottom: GUTTER, left: GUTTER, right: GUTTER };
   } else {
      const below = rect.top + rect.height + PAD + 12;
      const above = rect.top - PAD - 12 - cardHeight;
      const top = below + cardHeight <= viewport.h - GUTTER ? below : above >= GUTTER ? above : Math.max(GUTTER, viewport.h - cardHeight - GUTTER);
      const left = Math.min(Math.max(GUTTER, rect.left + rect.width / 2 - cardWidth / 2), viewport.w - cardWidth - GUTTER);
      cardStyle = { top, left, width: cardWidth };
   }

   const titleId = `tour-step-title-${index}`;
   const bodyId = `tour-step-body-${index}`;
   const isLast = index === steps.length - 1;

   return (
      <div className="fixed inset-0 z-[1500]" data-testid="spotlight-tour">
         {/* Swallows clicks so the dashboard can't change under the tour */}
         <div className="absolute inset-0" onMouseDown={(e) => e.preventDefault()} />
         {rect ? (
            <div
               aria-hidden="true"
               data-testid="tour-spotlight"
               className="tour-spotlight absolute rounded-lg pointer-events-none transition-all duration-200"
               style={{ top: rect.top - PAD, left: rect.left - PAD, width: rect.width + PAD * 2, height: rect.height + PAD * 2 }}
            />
         ) : (
            <div aria-hidden="true" className="absolute inset-0 bg-black/60" />
         )}
         <div
            ref={cardRef}
            role="dialog"
            aria-modal="true"
            aria-labelledby={titleId}
            aria-describedby={bodyId}
            className="tour-card absolute bg-[#242424] border border-[#3A3A3A] rounded-xl shadow-2xl p-4 text-[#E0E0E0]"
            style={cardStyle}
         >
            <div className="flex items-start justify-between gap-3 mb-1">
               <div className="min-w-0">
                  <p className="text-[10px] font-bold uppercase tracking-widest text-[#3E8ED0]">{tour.title}</p>
                  <h2 id={titleId} className="text-base font-bold text-white">{step.title}</h2>
               </div>
               <button
                  type="button"
                  onClick={() => onFinish("dismissed")}
                  title="Skip tour"
                  aria-label="Skip tour"
                  className="p-1 -mr-1 rounded-full text-neutral-400 hover:bg-[#3A3A3A] hover:text-white transition"
               >
                  <X className="w-4 h-4" />
               </button>
            </div>
            <p id={bodyId} className="text-sm text-neutral-300 leading-relaxed">{step.body}</p>
            <div className="flex items-center justify-between gap-2 mt-4">
               <span className="text-xs font-mono text-neutral-500" aria-live="polite">{index + 1} of {steps.length}</span>
               <div className="flex items-center gap-2">
                  <button
                     type="button"
                     onClick={() => onFinish("dismissed")}
                     className="px-3 py-1.5 rounded text-xs font-bold text-neutral-400 hover:bg-[#3A3A3A] hover:text-white transition"
                  >
                     Skip
                  </button>
                  <button
                     type="button"
                     onClick={() => go(-1)}
                     disabled={index === 0}
                     className="px-3 py-1.5 rounded text-xs font-bold border border-[#3A3A3A] text-neutral-200 hover:bg-[#3A3A3A] disabled:opacity-40 disabled:pointer-events-none transition"
                  >
                     Back
                  </button>
                  <button
                     ref={nextRef}
                     type="button"
                     onClick={() => go(1)}
                     className="px-3 py-1.5 rounded text-xs font-bold bg-[#3E8ED0] hover:bg-[#4B9BE0] text-white transition"
                  >
                     {isLast ? "Done" : "Next"}
                  </button>
               </div>
            </div>
         </div>
      </div>
   );
}

/** The corner card that offers a tour when the dashboard opens. It doesn't block anything, and sits
 *  bottom-left so it doesn't cover the post-update toast in the bottom-right corner. */
export function TourOfferCard({ offer, onStart, onDismiss }: { offer: TourOffer; onStart: () => void; onDismiss: () => void }) {
   const welcome = offer.kind === "welcome";
   return (
      <div
         role="dialog"
         aria-labelledby="tour-offer-title"
         aria-describedby="tour-offer-body"
         data-testid="tour-offer"
         className="tour-card fixed bottom-4 left-4 right-4 sm:right-auto sm:w-[340px] z-[95] bg-[#242424] border border-[#3A3A3A] rounded-xl shadow-2xl p-4 text-[#E0E0E0] animate-in slide-in-from-bottom-5 fade-in duration-300"
      >
         <div className="flex items-start gap-3">
            <div className="p-2 bg-[#3E8ED0]/10 rounded-lg text-[#3E8ED0] flex-shrink-0">
               <Compass className="w-5 h-5" />
            </div>
            <div className="min-w-0">
               <h2 id="tour-offer-title" className="text-sm font-bold text-white">{welcome ? "Welcome to Isopod" : offer.tour.title}</h2>
               <p id="tour-offer-body" className="text-xs text-neutral-400 mt-1 leading-relaxed">
                  {welcome
                     ? "Take a quick tour of the dashboard? It points out where everything is. You can replay it later from Settings."
                     : "This update added new controls. Take a quick tour to see where they are?"}
               </p>
            </div>
         </div>
         <div className="flex justify-end gap-2 mt-3">
            <button type="button" onClick={onDismiss} className="px-3 py-1.5 rounded text-xs font-bold text-neutral-400 hover:bg-[#3A3A3A] hover:text-white transition">
               {welcome ? "Skip" : "Dismiss"}
            </button>
            <button type="button" onClick={onStart} className="px-3 py-1.5 rounded text-xs font-bold bg-[#3E8ED0] hover:bg-[#4B9BE0] text-white transition">
               {welcome ? "Take the tour" : "Take a quick tour"}
            </button>
         </div>
      </div>
   );
}
