import { useCallback, useEffect, useRef, useState } from "react";
import { isTourState, pickOffer, type Tour, type TourOffer, type TourState } from "../lib/tours";
import { t } from "../lib/i18n";

async function saveTourState(update: { seen?: string[]; last_version?: string }) {
   try {
      const res = await fetch("/api/tours", {
         method: "PUT",
         headers: { "Content-Type": "application/json" },
         body: JSON.stringify(update),
      });
      if (!res.ok) throw new Error(t("status {status}", { status: res.status }));
   } catch (e) {
      // Not worth bothering the user: at worst the offer shows again next time
      console.warn("Couldn't save tour progress", e);
   }
}

/**
 * Loads tour state once the dashboard is ready and works out what to offer.
 * Taking or skipping an offer saves it right away, so it doesn't come back on reload.
 */
export function useTours(ready: boolean) {
   const [state, setState] = useState<TourState | null>(null);
   const [offer, setOffer] = useState<TourOffer | null>(null);
   const [active, setActive] = useState<Tour | null>(null);
   const loaded = useRef(false);

   useEffect(() => {
      if (!ready || loaded.current) return;
      loaded.current = true;
      (async () => {
         try {
            const res = await fetch("/api/tours");
            if (!res.ok) return;
            const data = await res.json();
            if (!isTourState(data)) return;
            setState(data);
            const next = pickOffer(data);
            setOffer(next);
            // An upgrade with no tours for it: just remember the version
            if (!next && data.last_version !== null && data.last_version !== data.current_version) {
               saveTourState({ last_version: data.current_version });
            }
         } catch {
            // Tours are optional; the dashboard works the same without them
         }
      })();
   }, [ready]);

   const resolveOffer = useCallback(() => {
      if (!offer || !state) return;
      const ids = offer.kind === "welcome" ? [offer.tour.id] : offer.ids;
      saveTourState({ seen: ids, last_version: state.current_version });
      setOffer(null);
   }, [offer, state]);

   const acceptOffer = useCallback(() => {
      if (!offer) return;
      resolveOffer();
      setActive(offer.tour);
   }, [offer, resolveOffer]);

   return {
      offer,
      active,
      acceptOffer,
      dismissOffer: resolveOffer,
      start: (tour: Tour) => {
         // Starting a tour by hand settles any pending offer too, so they don't overlap
         if (offer) resolveOffer();
         setActive(tour);
      },
      finish: () => setActive(null),
   };
}
