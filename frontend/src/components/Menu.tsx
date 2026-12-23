import { useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { focusableIn, useLayer } from "../lib/layers";

const EDGE = 8;

interface MenuProps {
   label: string;
   /** Where it opens. It moves to stay on screen. */
   x: number;
   y: number;
   onClose: () => void;
   className: string;
   children: ReactNode;
}

/** A right-click menu. Its buttons need role="menuitem". The arrow keys move between them. */
export function Menu({ label, x, y, onClose, className, children }: MenuProps) {
   const ref = useRef<HTMLDivElement>(null);
   const [position, setPosition] = useState({ left: x, top: y });
   useLayer(ref);

   useLayoutEffect(() => {
      const menu = ref.current;
      if (!menu) return;
      setPosition({
         left: Math.max(EDGE, Math.min(x, window.innerWidth - menu.offsetWidth - EDGE)),
         top: Math.max(EDGE, Math.min(y, window.innerHeight - menu.offsetHeight - EDGE)),
      });
      focusableIn(menu)[0]?.focus({ preventScroll: true });
   }, [x, y]);

   const onKeyDown = (e: KeyboardEvent) => {
      if (!ref.current) return;
      if (e.key === "Tab") {
         e.preventDefault();
         onClose();
         return;
      }
      const items = focusableIn(ref.current);
      const at = items.indexOf(document.activeElement as HTMLElement);
      const next = e.key === "ArrowDown" ? (at + 1) % items.length
         : e.key === "ArrowUp" ? (at <= 0 ? items.length : at) - 1
         : e.key === "Home" ? 0
         : e.key === "End" ? items.length - 1
         : null;
      if (next === null) return;
      e.preventDefault();
      items[next]?.focus();
   };

   return (
      <div
         ref={ref}
         role="menu"
         aria-label={label}
         tabIndex={-1}
         className={`fixed z-[1000] max-h-[calc(100vh-16px)] overflow-y-auto ${className}`}
         style={position}
         onClick={(e) => e.stopPropagation()}
         onKeyDown={onKeyDown}
      >
         {children}
      </div>
   );
}
