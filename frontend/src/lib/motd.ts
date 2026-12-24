// The server's message in Minecraft's multiplayer list, with its formatting codes (#65).
// In the MOTD variable a second line starts after a typed-out \n, which the server image turns into a line break.

/** Minecraft's own colours by code. They're the game's, so they're the same in both themes. */
export const COLOURS: { code: string; name: string; hex: string }[] = [
   { code: "0", name: "Black", hex: "#000000" }, { code: "1", name: "Dark blue", hex: "#0000AA" },
   { code: "2", name: "Dark green", hex: "#00AA00" }, { code: "3", name: "Dark aqua", hex: "#00AAAA" },
   { code: "4", name: "Dark red", hex: "#AA0000" }, { code: "5", name: "Dark purple", hex: "#AA00AA" },
   { code: "6", name: "Gold", hex: "#FFAA00" }, { code: "7", name: "Gray", hex: "#AAAAAA" },
   { code: "8", name: "Dark gray", hex: "#555555" }, { code: "9", name: "Blue", hex: "#5555FF" },
   { code: "a", name: "Green", hex: "#55FF55" }, { code: "b", name: "Aqua", hex: "#55FFFF" },
   { code: "c", name: "Red", hex: "#FF5555" }, { code: "d", name: "Light purple", hex: "#FF55FF" },
   { code: "e", name: "Yellow", hex: "#FFFF55" }, { code: "f", name: "White", hex: "#FFFFFF" },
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

/** The visible characters with their looks and their place in `text`. hex: whether the server knows hex colours;
    without it the game reads their digits as six colour codes. */
export function parseMotd(text: string, hex = true): Char[] {
   const chars: Char[] = [];
   let style: Style = {};
   for (let at = 0; at < text.length;) {
      if (text[at] === "§" && at + 1 < text.length) {
         const long = hex && HEX.exec(text.slice(at, at + 14));
         const code = text[at + 1].toLowerCase();
         const format = FORMAT_NAMES.find(name => FORMATS[name] === code);
         if (long) style = { colour: `#${long[1].replaceAll("§", "").toUpperCase()}` };
         else if (COLOURS.some(c => c.code === code)) style = { colour: code };
         else if (format) style = { ...style, [format]: true };
         else if (code === "r") style = {};
         at += long ? long[0].length : 2;
         continue;
      }
      const char = String.fromCodePoint(text.codePointAt(at)!);
      chars.push({ text: char, style, at });
      at += char.length;
   }
   return chars;
}

export const colourCode = (colour: string) => colour.startsWith("#") ? `§x${[...colour.slice(1).toLowerCase()].map(d => `§${d}`).join("")}` : `§${colour}`;

/** The codes that lead from one look to another. A colour or §r also ends all formats. */
function codesBetween(from: Style, to: Style) {
   const wanted = FORMAT_NAMES.filter(name => to[name]);
   const restart = from.colour !== to.colour || FORMAT_NAMES.some(name => from[name] && !to[name]);
   if (!restart) return wanted.filter(name => !from[name]).map(name => `§${FORMATS[name]}`).join("");
   return (to.colour ? colourCode(to.colour) : "§r") + wanted.map(name => `§${FORMATS[name]}`).join("");
}

export type Change = { colour: string } | { format: Format } | "clear";

/** Changes the look of the text between two places. A format that all of it has already is taken away.
    Gives the new text, and where the same characters are now. */
export function restyle(text: string, start: number, end: number, change: Change): { text: string; start: number; end: number } {
   const chars = parseMotd(text);
   const picked = chars.filter(c => c.at >= start && c.at < end);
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
   let out = "", style: Style = {}, from = -1, to = 0;
   for (const char of chars) {
      const isPicked = picked.includes(char);
      const next = isPicked ? restyled(char.style) : char.style;
      out += codesBetween(style, next);
      style = next;
      if (isPicked && from < 0) from = out.length;
      out += char.text;
      if (isPicked) to = out.length;
   }
   return { text: out, start: from, end: to };
}

/** The variable's value as text with real line breaks. */
export const motdText = (value: string) => value.replace(/\\n|\r\n?/g, "\n");

/** Text as the variable's value. The game shows two lines, so further line breaks become spaces. */
export const motdValue = (text: string) => {
   const [first, ...rest] = text.replace(/\r\n?/g, "\n").split("\n");
   return rest.length ? `${first}\\n${rest.join(" ")}` : first;
};

/** Whether a server turns §x codes into hex colours. Vanilla and the mod loaders send them on as they are. */
export const hasHexColours = (type: string | undefined, version: string | undefined) => {
   if (!["PAPER", "PURPUR", "FOLIA"].includes((type || "").toUpperCase())) return false;
   const old = /^1\.(\d+)/.exec(version || "");
   return !old || Number(old[1]) >= 16;
};
