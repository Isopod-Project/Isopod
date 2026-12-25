import { Copy } from "lucide-react";
import { serverAddresses, type ServerAddressInfo } from "../lib/addresses";
import { HelpButton } from "./HelpButton";
import { msg, t } from "../lib/i18n";

interface ServerAddressesProps {
   info: ServerAddressInfo;
   // The side panel has a line for each address, the status bar a pill
   variant: "lines" | "pills";
   copiedId: string | null;
   onCopy: (text: string, id: string) => void;
   /** Not for users who can't change settings */
   onSetLan?: () => void;
}

const UNAVAILABLE = msg("Isopod couldn't look up your public address. It tries again after 5 minutes.");

/** The addresses players connect to, each with a click to copy it. */
export function ServerAddresses({ info, variant, copiedId, onCopy, onSetLan }: ServerAddressesProps) {
   const lines = variant === "lines";
   const box = lines
      ? "w-full flex items-center justify-between gap-3 text-[11px] p-1.5 -mx-1.5 rounded-md"
      : "flex items-center gap-1.5 px-2.5 py-1 rounded bg-surface border border-line text-[11px] min-w-0 max-w-full";
   const label = lines ? "text-faint uppercase font-bold tracking-wider flex-shrink-0" : "text-faint uppercase font-bold text-[11px] font-mono flex-shrink-0";
   return (
      <div className={lines ? "space-y-1" : "contents"} role="group" aria-label={t("Server addresses")}>
         {lines && (
            <div className="flex items-center gap-1 text-[11px] text-faint uppercase font-bold tracking-wider">
               {t("Players connect to")}
               <HelpButton topic="networking" className="text-faint" iconClassName="w-3 h-3" />
            </div>
         )}
         {serverAddresses(info).map(({ id, label: name, address, hint }) => {
            const key = `${variant}-${id}`;
            if (id === "lan" && !address && !onSetLan) return null;
            if (id === "lan" && !address) return (
               <button key={id} type="button" onClick={onSetLan} title={t("Isopod can't tell this computer's address on your network. Enter it in Settings.")}
                  className={`${box} transition ${lines ? "hover:bg-hover" : "hover:bg-hover-soft hover:border-line-strong"}`}>
                  <span className={label}>{name}</span>
                  <span className="text-accent-text font-bold whitespace-nowrap">{t("Set address")}</span>
               </button>
            );
            if (!address) return (
               <div key={id} className={box} title={address === null ? t(UNAVAILABLE) : undefined}>
                  <span className={label}>{name}</span>
                  <span className="text-muted">{address === null ? t("Unavailable") : t("Checking...")}</span>
               </div>
            );
            const copied = copiedId === key;
            return (
               <button key={id} type="button" onClick={() => onCopy(address, key)} title={t("{hint}. Click to copy {address}", { hint: hint.replace(/\.$/, ""), address })}
                  aria-label={name === t("Address") ? t("Copy address {address}", { address }) : t("Copy {name} address {address}", { name, address })}
                  className={`${box} transition group ${lines ? "hover:bg-hover" : "hover:bg-hover-soft hover:border-line-strong"}`}>
                  <span className={label}>{name}</span>
                  <span className="flex items-center gap-1.5 min-w-0">
                     <span className={`font-mono truncate ${lines || copied ? "font-bold text-ok" : "text-soft"} ${lines && !copied ? "group-hover:underline" : ""}`}>
                        {copied ? t("COPIED!") : address}
                     </span>
                     <Copy className={`flex-shrink-0 ${lines ? "w-2.5 h-2.5" : "w-3 h-3"} ${copied ? "text-ok" : lines ? "text-faint group-hover:text-ok" : "text-faint group-hover:text-accent-text"}`} />
                  </span>
               </button>
            );
         })}
      </div>
   );
}
