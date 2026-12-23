import { useLayoutEffect, useRef, type KeyboardEvent, type ReactNode } from "react";

const choicesIn = (group: Element | null) => Array.from(group?.querySelectorAll<HTMLElement>('[role="radio"]') ?? []);

/** A list to pick one thing from. Tab goes to the picked one, the arrow keys move through the list,
 *  and Enter or Space picks. */
export function Choices({ label, className, children }: { label: string; className?: string; children: ReactNode }) {
   const ref = useRef<HTMLDivElement>(null);

   // One stop for Tab, however long the list is
   useLayoutEffect(() => {
      const all = choicesIn(ref.current);
      const stop = all.find(c => c === document.activeElement) ?? all.find(c => c.getAttribute("aria-checked") === "true") ?? all[0];
      for (const choice of all) choice.tabIndex = choice === stop ? 0 : -1;
   });

   const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
      const current = e.target as HTMLElement;
      if (current.getAttribute("role") !== "radio") return;
      if (e.key === "Enter" || e.key === " ") {
         e.preventDefault();
         current.click();
         return;
      }
      const all = choicesIn(ref.current);
      const at = all.indexOf(current);
      const next = e.key === "ArrowDown" || e.key === "ArrowRight" ? Math.min(at + 1, all.length - 1)
         : e.key === "ArrowUp" || e.key === "ArrowLeft" ? Math.max(at - 1, 0)
         : e.key === "Home" ? 0
         : e.key === "End" ? all.length - 1
         : null;
      if (next === null) return;
      e.preventDefault();
      current.tabIndex = -1;
      all[next].tabIndex = 0;
      all[next].focus();
   };

   return <div ref={ref} role="radiogroup" aria-label={label} className={className} onKeyDown={onKeyDown}>{children}</div>;
}
