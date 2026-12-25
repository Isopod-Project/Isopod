import type { ReactNode } from "react";
import { ChevronDown, ChevronRight, Layers } from "lucide-react";
import { t, tn } from "../lib/i18n";

interface ServerGroupProps {
   name: string;
   count: number;
   /** Only shown while it's collapsed, so that doesn't hide a server that's online or in trouble */
   running: number;
   crashed: number;
   collapsed: boolean;
   onToggle: () => void;
   /** Servers without a group have no box around them and nothing to rename */
   plain?: boolean;
   actions?: ReactNode;
   children: ReactNode;
}

/** A group of servers on the dashboard. Its header folds it away. */
export function ServerGroup({ name, count, running, crashed, collapsed, onToggle, plain, actions, children }: ServerGroupProps) {
   const Chevron = collapsed ? ChevronRight : ChevronDown;
   return (
      <section aria-label={name} className={plain ? "" : "bg-raised/30 p-4 rounded-lg border border-line/40 shadow-sm animate-in fade-in slide-in-from-bottom-2 duration-300"}>
         <div className={`flex flex-wrap items-center justify-between gap-2 group/header ${collapsed ? "" : `border-b pb-2 mb-4 ${plain ? "border-line/30" : "border-line/50"}`}`}>
            <button
               type="button"
               onClick={onToggle}
               aria-expanded={!collapsed}
               className="flex-1 min-w-0 phone:basis-full flex flex-wrap items-center gap-2 text-left rounded hover:text-strong"
            >
               <Chevron className="w-4 h-4 flex-shrink-0 text-muted" />
               <Layers className={`w-4 h-4 flex-shrink-0 ${plain ? "text-muted" : "text-warn"}`} />
               <span className={`min-w-0 truncate phone:max-w-[70%] ${plain ? "font-semibold text-soft" : "font-bold text-body tracking-wide"}`} title={name}>{name}</span>
               <span className="flex-shrink-0 text-[11px] text-faint font-mono bg-inset px-2 py-0.5 rounded-full border border-line-soft">
                  {tn(count, "{n} server", "{n} servers")}
               </span>
               {collapsed && running > 0 && <span className="flex-shrink-0 text-[11px] font-bold text-ok bg-ok/10 px-2 py-0.5 rounded-full border border-ok/30">{t("{running} running", { running })}</span>}
               {collapsed && crashed > 0 && <span className="flex-shrink-0 text-[11px] font-bold text-danger bg-danger/10 px-2 py-0.5 rounded-full border border-danger/30">{t("{crashed} crashed", { crashed })}</span>}
            </button>
            {actions && (
               <div className="flex items-center gap-2 opacity-0 group-hover/header:opacity-100 group-focus-within/header:opacity-100 pointer-coarse:opacity-100 transition-opacity duration-200">
                  {actions}
               </div>
            )}
         </div>
         {!collapsed && <div className="flex flex-wrap gap-4">{children}</div>}
      </section>
   );
}
