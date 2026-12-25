import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { Bold, Eraser, Gamepad2, Italic, Palette, Shuffle, Signal, Strikethrough, Underline } from "lucide-react";
import { colourCode, COLOURS, FORMATS, motdText, motdValue, parseMotd, PLAIN_COLOUR, restyle, type Change, type Char, type Format } from "../lib/motd";
import { useMedia } from "../lib/media";
import { msg, t, type Msg } from "../lib/i18n";

/** What the preview shows around the message, and what can be done with the icon. */
export interface MotdContext {
   name: string;
   maxPlayers?: string;
   /** What a new server gets if the field stays empty. */
   defaultText?: string;
   placeholder?: string;
   iconUrl?: string;
   /** Whether this server turns codes into hex colours. */
   hex: boolean;
   onChangeIcon?: () => void;
   onRemoveIcon?: () => void;
}

const FORMAT_BUTTONS: { format: Format; label: Msg; icon: typeof Bold }[] = [
   { format: "bold", label: msg("Bold"), icon: Bold },
   { format: "italic", label: msg("Italic"), icon: Italic },
   { format: "underline", label: msg("Underline"), icon: Underline },
   { format: "strikethrough", label: msg("Strikethrough"), icon: Strikethrough },
   { format: "obfuscated", label: msg("Obfuscated (changing characters)"), icon: Shuffle },
];
const SCRAMBLED = "ABCDEFGHJKLMNOPQRSTUVWXYZabcdeghjmnopqrsuvwxyz0123456789#$%&?";
const button = "flex items-center justify-center w-8 h-8 pointer-coarse:w-10 pointer-coarse:h-10 rounded border border-line bg-control hover:bg-hover-strong text-soft transition-colors";

const looks = ({ style }: Char): CSSProperties => ({
   color: style.colour ? (COLOURS.find(c => c.code === style.colour)?.hex ?? style.colour) : PLAIN_COLOUR,
   fontWeight: style.bold ? 700 : undefined,
   fontStyle: style.italic ? "italic" : undefined,
   textDecoration: [style.underline && "underline", style.strikethrough && "line-through"].filter(Boolean).join(" ") || undefined,
});

/** The server as Minecraft's multiplayer list shows it. */
function ListPreview({ text, context }: { text: string; context: MotdContext }) {
   const chars = useMemo(() => parseMotd(text, context.hex), [text, context.hex]);
   const still = useMedia("(prefers-reduced-motion: reduce)");
   const scrambles = chars.some(c => c.style.obfuscated);
   const [tick, setTick] = useState(0);
   useEffect(() => {
      if (!scrambles || still) return;
      const timer = window.setInterval(() => setTick(n => n + 1), 100);
      return () => window.clearInterval(timer);
   }, [scrambles, still]);
   return (
      // Scrolls on a narrow screen: a message as narrow as that would wrap where the game doesn't, and hide its second line
      <figure aria-label={t("Preview of the server list")} tabIndex={0} className="flex gap-3 p-2 bg-game rounded border border-line font-mono text-sm leading-5 overflow-x-auto">
         {context.iconUrl
            ? <img src={context.iconUrl} alt={t("Server icon")} className="w-16 h-16 shrink-0 object-contain [image-rendering:pixelated]" />
            : <span className="w-16 h-16 shrink-0 flex items-center justify-center text-game-text"><Gamepad2 className="w-10 h-10" /></span>}
         <div className="min-w-[45ch] flex-1">
            <div className="flex justify-between gap-3 text-game-text">
               <span className="truncate">{context.name}</span>
               <span className="shrink-0 flex items-center gap-1.5" aria-hidden="true">0/{context.maxPlayers || "20"} <Signal className="w-3.5 h-3.5" /></span>
            </div>
            <div data-testid="motd-preview" className="h-10 overflow-hidden whitespace-pre-wrap [overflow-wrap:anywhere]">
               {chars.map((char) => (
                  <span key={char.at} style={looks(char)}>
                     {char.style.obfuscated && char.text.trim()
                        ? <><span className="sr-only">{char.text}</span><span aria-hidden="true">{SCRAMBLED[(char.at * 31 + tick * (17 + char.at % 5)) % SCRAMBLED.length]}</span></>
                        : char.text}
                  </span>
               ))}
            </div>
         </div>
      </figure>
   );
}

interface Props {
   id: string;
   value: string;
   placeholder?: string;
   error?: string;
   context: MotdContext;
   onChange: (value: string) => void;
   className: string;
}

/** The MOTD with buttons for Minecraft's formatting codes and a preview (#65). */
export function MotdEditor({ id, value, placeholder, error, context, onChange, className }: Props) {
   const ref = useRef<HTMLTextAreaElement>(null);
   const [picked, setPicked] = useState("#FF8800");
   const text = motdText(value);
   // What to select once React has put the new text in
   const select = useRef<[number, number] | null>(null);
   useLayoutEffect(() => {
      if (select.current) ref.current?.setSelectionRange(...select.current);
      select.current = null;
   }, [text]);
   const hexInText = /§x/i.test(text);

   const apply = (change: Change) => {
      const area = ref.current;
      if (!area) return;
      const { selectionStart: start, selectionEnd: end } = area;
      let next: { text: string; start: number; end: number };
      if (start !== end) {
         next = restyle(text, start, end, change);
      } else {
         // Nothing selected: the code goes in for what's typed next
         const code = change === "clear" ? "§r" : "colour" in change ? colourCode(change.colour) : `§${FORMATS[change.format]}`;
         next = { text: text.slice(0, start) + code + text.slice(end), start: start + code.length, end: start + code.length };
      }
      onChange(motdValue(next.text, value));
      select.current = [next.start, next.end];
      area.focus();
   };

   return (
      <div className="space-y-3">
         <div role="toolbar" aria-label={t("Text formatting")} className="flex flex-wrap items-center gap-1.5">
            {COLOURS.map(({ code, name, hex }) => (
               <button key={code} type="button" title={t(name)} aria-label={t(name)} onClick={() => apply({ colour: code })}
                  className="w-6 h-6 pointer-coarse:w-10 pointer-coarse:h-10 rounded border border-line-strong hover:scale-110 transition-transform" style={{ backgroundColor: hex }} />
            ))}
            {context.hex && (
               <span className="flex items-center gap-1">
                  <input type="color" aria-label={t("Pick a custom color")} title={t("Pick a custom color")} value={picked} onChange={(e) => setPicked(e.target.value.toUpperCase())}
                     className="w-8 h-8 pointer-coarse:w-10 pointer-coarse:h-10 rounded border border-line bg-control cursor-pointer" />
                  <button type="button" title={t("Use custom color {picked}", { picked })} aria-label={t("Use custom color {picked}", { picked })} onClick={() => apply({ colour: picked })} className={button}>
                     <Palette className="w-4 h-4" />
                  </button>
               </span>
            )}
            {FORMAT_BUTTONS.map(({ format, label, icon: Icon }) => (
               <button key={format} type="button" title={t(label)} aria-label={t(label)} onClick={() => apply({ format })} className={button}><Icon className="w-4 h-4" /></button>
            ))}
            <button type="button" title={t("Clear formatting")} aria-label={t("Clear formatting")} onClick={() => apply("clear")} className={button}><Eraser className="w-4 h-4" /></button>
         </div>
         <textarea
            id={id}
            ref={ref}
            rows={2}
            spellCheck={false}
            value={text}
            placeholder={placeholder}
            onKeyDown={(e) => { if (e.key === "Enter" && text.includes("\n")) e.preventDefault(); }}
            onChange={(e) => onChange(motdValue(e.target.value, value))}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? `${id}-error` : `${id}-hint`}
            className={`${className} font-mono resize-none phone:min-h-28`}
         />
         <p id={`${id}-hint`} className="text-[11px] text-faint pl-1">{t("Select text, then pick a color or style. Minecraft shows two lines, and wraps a line that's too long.")}</p>
         {hexInText && !context.hex && (
            <p role="status" className="text-[11px] text-warn pl-1">{t("This server doesn't know custom colors. Only Paper, Purpur, Spigot and Folia from 1.16 on do. Players see the colors in the preview.")}</p>
         )}
         <div className="flex phone:flex-col items-start gap-3">
            <div className="w-full max-w-lg min-w-0"><ListPreview text={text || context.defaultText || ""} context={context} /></div>
            {context.onChangeIcon && (
               <div className="flex flex-col phone:flex-row gap-1.5 shrink-0">
                  <button type="button" onClick={context.onChangeIcon} className="px-3 py-1.5 rounded border border-line bg-control hover:bg-hover-strong text-soft text-xs font-medium transition-colors">{t("Change Icon")}</button>
                  {context.onRemoveIcon && <button type="button" onClick={context.onRemoveIcon} className="px-3 py-1.5 rounded border border-line bg-control hover:bg-hover-strong text-soft text-xs font-medium transition-colors">{t("Remove Icon")}</button>}
               </div>
            )}
         </div>
         {context.onChangeIcon && <p className="text-[11px] text-faint pl-1">{t("The icon is saved right away. Players see a new icon after the server's next start.")}</p>}
      </div>
   );
}
