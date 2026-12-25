import { useCallback, useRef, useState } from "react";
import { Check, X } from "lucide-react";
import type { ShowToast } from "../lib/dialogs";
import { t } from "../lib/i18n";

/** The message for what went well, such as a save. A new one replaces the one before. */
export function useToast() {
   const [toast, setToast] = useState<string | null>(null);
   const timer = useRef(0);
   const closeToast = useCallback(() => {
      window.clearTimeout(timer.current);
      setToast(null);
   }, []);
   const showToast: ShowToast = useCallback((message) => {
      window.clearTimeout(timer.current);
      setToast(message);
      // Long enough to read
      timer.current = window.setTimeout(() => setToast(null), Math.min(Math.max(5000, message.length * 80), 12000));
   }, []);
   return { toast, showToast, closeToast };
}

/** At the top, because the buttons of every window are at the bottom. */
export function Toast({ message, onClose }: { message: string | null; onClose: () => void }) {
   return (
      <div role="status" className="fixed top-4 inset-x-4 z-[2100] flex justify-center pointer-events-none">
         {message && (
            <div className="pointer-events-auto max-w-lg min-w-0 bg-raised border border-ok pl-4 pr-2 py-2.5 rounded-lg shadow-2xl flex items-center gap-3 animate-in slide-in-from-top-5 fade-in duration-300">
               <Check className="w-4 h-4 text-ok shrink-0" />
               <span className="text-sm text-body break-words min-w-0 line-clamp-4">{message}</span>
               <button onClick={onClose} aria-label={t("Dismiss message")} className="p-1 hover:bg-hover rounded text-muted hover:text-strong transition shrink-0">
                  <X className="w-4 h-4" />
               </button>
            </div>
         )}
      </div>
   );
}
