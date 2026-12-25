import { msg, t, type Msg } from "./i18n.ts";

// The server's message in Minecraft's multiplayer list, with its formatting codes (#65).
// In the MOTD variable a second line starts after a typed-out \n, which the server image turns into a line break.

/** Minecraft's own colours by code. They're the game's, so they're the same in both themes. */
export const COLOURS: { code: string; name: Msg; hex: string }[] = [
   { code: "0", name: msg("Black"), hex: "#000000" }, { code: "1", name: msg("Dark blue"), hex: "#0000AA" },
   { code: "2", name: msg("Dark green"), hex: "#00AA00" }, { code: "3", name: msg("Dark aqua"), hex: "#00AAAA" },
   { code: "4", name: msg("Dark red"), hex: "#AA0000" }, { code: "5", name: msg("Dark purple"), hex: "#AA00AA" },
   { code: "6", name: msg("Gold"), hex: "#FFAA00" }, { code: "7", name: msg("Gray"), hex: "#AAAAAA" },
   { code: "8", name: msg("Dark gray"), hex: "#555555" }, { code: "9", name: msg("Blue"), hex: "#5555FF" },
   { code: "a", name: msg("Green"), hex: "#55FF55" }, { code: "b", name: msg("Aqua"), hex: "#55FFFF" },
   { code: "c", name: msg("Red"), hex: "#FF5555" }, { code: "d", name: msg("Light purple"), hex: "#FF55FF" },
   { code: "e", name: msg("Yellow"), hex: "#FFFF55" }, { code: "f", name: msg("White"), hex: "#FFFFFF" },
];
/** What the game uses for text without a colour. */
export const PLAIN_COLOUR = "#808080";

export const FORMATS = { bold: "l", italic: "o", underline: "n", strikethrough: "m", obfuscated: "k" } as const;
export type Format = keyof typeof FORMATS;
const FORMAT_NAMES = Object.keys(FORMATS) as Format[];

/** colour is a code from COLOURS, or #RRGGBB. */
export type Style = { colour?: string } & Partial<Record<Format, true>>;
export interface Char { text: string; style: Style; at: number }

const HEX = /^§x((?:§[0-9a-f]){6})/i;

/** A code with the look it leads to (known: the game does something with it), or a visible character. */
type Token = Char & { code: boolean; known: boolean };

/** hex: whether the server knows hex colours; without it the game reads their digits as six colour codes. */
function tokens(text: string, hex: boolean): Token[] {
   const found: Token[] = [];
   let style: Style = {};
   for (let at = 0; at < text.length;) {
      const char = String.fromCodePoint(text.codePointAt(at)!);
      const code = char === "§" && at + 1 < text.length ? String.fromCodePoint(text.codePointAt(at + 1)!) : "";
      const long = hex && code && HEX.exec(text.slice(at, at + 14));
      let known = false;
      if (code) {
         const letter = code.toLowerCase();
         const format = FORMAT_NAMES.find(name => FORMATS[name] === letter);
         known = true;
         if (long) style = { colour: `#${long[1].replaceAll("§", "").toUpperCase()}` };
         else if (COLOURS.some(c => c.code === letter)) style = { colour: letter };
         else if (format) style = { ...style, [format]: true };
         else if (letter === "r") style = {};
         else known = false;
      }
      const source = long ? long[0] : char + code;
      found.push({ text: source, style, at, code: !!code, known });
      at += source.length;
   }
   return found;
}

/** The visible characters with their looks and their place in `text`. */
export const parseMotd = (text: string, hex = true): Char[] =>
   tokens(text, hex).filter(t => !t.code).map(({ text, style, at }) => ({ text, style, at }));

export const colourCode = (colour: string) => colour.startsWith("#") ? `§x${[...colour.slice(1).toLowerCase()].map(d => `§${d}`).join("")}` : `§${colour}`;

/** The codes that lead from one look to another. A colour or §r also ends all formats. */
function codesBetween(from: Style, to: Style) {
   const wanted = FORMAT_NAMES.filter(name => to[name]);
   const restart = from.colour !== to.colour || FORMAT_NAMES.some(name => from[name] && !to[name]);
   if (!restart) return wanted.filter(name => !from[name]).map(name => `§${FORMATS[name]}`).join("");
   return (to.colour ? colourCode(to.colour) : "§r") + wanted.map(name => `§${FORMATS[name]}`).join("");
}

const sameLook = (a: Style, b: Style) => a.colour === b.colour && FORMAT_NAMES.every(name => a[name] === b[name]);

export type Change = { colour: string } | { format: Format } | "clear";

/** Changes the look of the text between two places. A format that all of it has already is taken away.
    What's outside keeps its codes as they are written, apart from those needed where the selection ends.
    Gives the new text, and where the same characters are now. */
export function restyle(text: string, start: number, end: number, change: Change): { text: string; start: number; end: number } {
   const all = tokens(text, true);
   const isPicked = (t: Token) => !t.code && t.at >= start && t.at < end;
   const picked = all.filter(isPicked);
   if (!picked.length) return { text, start, end };
   const on = typeof change === "object" && "format" in change && picked.every(c => c.style[change.format]);
   const restyled = (style: Style): Style => {
      if (change === "clear") return {};
      if ("colour" in change) return { ...style, colour: change.colour };
      const next = { ...style };
      if (on) delete next[change.format];
      else next[change.format] = true;
      return next;
   };
   // before: the look the text had here. now: the look the new text has here.
   let out = "", before: Style = {}, now: Style = {}, codes: Token[] = [], from = -1, to = 0;
   const addCodes = (next: Style, asWritten: boolean) => {
      out += codes.filter(t => asWritten || !t.known).map(t => t.text).join("");
      if (!asWritten) out += codesBetween(now, next);
      codes = [];
   };
   for (const token of all) {
      if (token.code) {
         // Clearing also takes away selected codes that do nothing
         if (change !== "clear" || token.known || token.at < start || token.at >= end) codes.push(token);
         continue;
      }
      const isIn = isPicked(token);
      const next = isIn ? restyled(token.style) : token.style;
      addCodes(next, !isIn && sameLook(before, now));
      before = token.style;
      now = next;
      if (isIn && from < 0) from = out.length;
      out += token.text;
      if (isIn) to = out.length;
   }
   // Codes at the very end count for what's typed there next
   if (change === "clear") codes = codes.filter(t => t.at < start || t.at >= end);
   if (codes.length) addCodes(codes.some(t => t.known) ? codes[codes.length - 1].style : now, sameLook(before, now));
   return { text: out, start: from, end: to };
}

/** The variable's value as text with real line breaks. */
export const motdText = (value: string) => value.replace(/\\n|\r\n?/g, "\n");

/** Text as the variable's value. The game shows two lines, so further line breaks become spaces.
    A message that already had more lines in `previous` keeps them. */
export const motdValue = (text: string, previous = "") => {
   const lines = motdText(text).split("\n");
   const kept = Math.max(2, motdText(previous).split("\n").length);
   return [...lines.slice(0, kept - 1), ...(lines.length >= kept ? [lines.slice(kept - 1).join(" ")] : [])].join("\\n");
};

/** What the backend sets for a new Java server without a message (MOTD_SUFFIX in main.py). */
export const newServerMotd = (name: string) => t("{name} Hosted by Isopod", { name });

/** Whether a server turns §x codes into hex colours. Vanilla and the mod loaders send them on as they are. */
export const hasHexColours = (type: string | undefined, version: string | undefined) => {
   if (!["PAPER", "PURPUR", "SPIGOT", "FOLIA"].includes((type || "").toUpperCase())) return false;
   const old = /^1\.(\d+)/.exec(version || "");
   return !old || Number(old[1]) >= 16;
};
