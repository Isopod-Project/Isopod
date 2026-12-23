import { useRef, type ReactNode } from "react";
import { useLayer } from "../lib/layers";

interface DialogPanelProps {
   /** Read out when the window opens. Use `labelledBy` if its title is on screen. */
   label?: string;
   labelledBy?: string;
   describedBy?: string;
   role?: "dialog" | "alertdialog";
   /** Only for windows App.tsx doesn't know about; it closes the others itself */
   onEscape?: () => void;
   className: string;
   children: ReactNode;
}

/** The window on a dimmed backdrop. Keeps the focus inside and gives it back when it closes. */
export function DialogPanel({ label, labelledBy, describedBy, role = "dialog", onEscape, className, children }: DialogPanelProps) {
   const ref = useRef<HTMLDivElement>(null);
   useLayer(ref, { onEscape });
   return (
      <div ref={ref} role={role} aria-modal="true" aria-label={label} aria-labelledby={labelledBy} aria-describedby={describedBy} tabIndex={-1} className={className}>
         {children}
      </div>
   );
}
