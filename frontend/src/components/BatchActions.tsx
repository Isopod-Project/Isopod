import { Play, RotateCcw, Square, Tag, Trash2, X } from "lucide-react";
import { Menu } from "./Menu";
import { msg, t } from "../lib/i18n";

export type BatchAction = "start" | "stop" | "restart" | "move" | "delete";

const ACTIONS = [
   { action: "start", label: msg("Start"), icon: Play, look: "text-ok" },
   { action: "stop", label: msg("Stop"), icon: Square, look: "text-warn" },
   { action: "restart", label: msg("Restart"), icon: RotateCcw, look: "text-soft" },
   { action: "move", label: msg("Move to Group..."), icon: Tag, look: "text-info" },
   { action: "delete", label: msg("Delete..."), icon: Trash2, look: "text-danger" },
] as const;

interface BatchBarProps {
   count: number;
   /** The ones the user may do (#64) */
   allowed: BatchAction[];
   /** What's going on, while it does */
   busy: string | null;
   onAction: (action: BatchAction) => void;
   onClear: () => void;
}

/** Acts on the servers picked on the dashboard (#263). */
export function BatchBar({ count, allowed, busy, onAction, onClear }: BatchBarProps) {
   return (
      <div
         role="toolbar"
         aria-label={t("Selected servers")}
         className="sticky bottom-0 z-10 mt-6 flex flex-wrap items-center gap-2 px-4 py-2.5 rounded-lg border border-line-strong bg-raised shadow-xl"
      >
         <span role="status" className="mr-auto text-sm font-bold text-strong">{busy ?? t("{count} servers selected", { count })}</span>
         {ACTIONS.filter(({ action }) => allowed.includes(action)).map(({ action, label, icon: Icon, look }) => (
            <button
               key={action}
               type="button"
               disabled={!!busy}
               onClick={() => onAction(action)}
               className={`flex items-center gap-1.5 px-2.5 py-1.5 rounded border border-line text-xs font-bold hover:bg-hover transition-colors disabled:opacity-50 disabled:cursor-not-allowed ${look}`}
            >
               <Icon className="w-3.5 h-3.5" /> {t(label)}
            </button>
         ))}
         <button type="button" onClick={onClear} disabled={!!busy} title={t("Clear selection")} aria-label={t("Clear selection")} className="p-1.5 rounded text-muted hover:text-strong hover:bg-hover disabled:opacity-50">
            <X className="w-4 h-4" />
         </button>
      </div>
   );
}

interface BatchMenuProps {
   count: number;
   allowed: BatchAction[];
   x: number;
   y: number;
   onAction: (action: BatchAction) => void;
   onClose: () => void;
}

/** The same from a right click on one of them. */
export function BatchMenu({ count, allowed, x, y, onAction, onClose }: BatchMenuProps) {
   return (
      <Menu label={t("Actions for {count} servers", { count })} x={x} y={y} onClose={onClose} className="w-[220px] bg-raised border border-line rounded-lg shadow-2xl py-1 animate-in fade-in zoom-in duration-150">
         <div className="px-3 py-1.5 text-[11px] font-bold text-faint uppercase tracking-widest border-b border-line mb-1">{t("{count} servers selected", { count })}</div>
         {ACTIONS.filter(({ action }) => allowed.includes(action)).map(({ action, label, icon: Icon, look }) => (
            <button
               key={action}
               type="button"
               role="menuitem"
               onClick={() => { onClose(); onAction(action); }}
               className="w-full flex items-center gap-3 px-3 py-2 text-sm text-soft hover:bg-accent hover:text-on-solid transition-colors text-left"
            >
               <Icon className={`w-4 h-4 ${look}`} /> {t(label)}
            </button>
         ))}
      </Menu>
   );
}
