// Helpers for the live server console (#210)

// The console keeps this many lines; older ones drop off the top
export const CONSOLE_MAX_LINES = 10000;

// Within this many pixels of the bottom counts as "at the latest output"
const BOTTOM_SLACK_PX = 24;

// Lines that mean the server accepts commands: RCON is up (Java), or the server started (Bedrock, Pumpkin)
const COMMANDS_READY = [/RCON running on/, /Thread RCON Listener started/, /Server started\./, /INFO Server is now running\. Connect using port:/];

// eslint-disable-next-line no-control-regex -- ANSI escapes start with ESC
const ANSI = /\x1B\[[0-9;?]*[A-Za-z]/g;

export const stripAnsi = (text: string) => text.replace(ANSI, "");

export const commandsReadyIn = (text: string) => COMMANDS_READY.some(p => p.test(text));

/**
 * Add a chunk of output to a console buffer, keeping at most `maxLines` lines.
 * `dropped` is how many characters fell off the front, so offsets into the old text can follow.
 */
export function appendConsole(prev: string, chunk: string, maxLines = CONSOLE_MAX_LINES): { text: string; dropped: number } {
   const added = stripAnsi(chunk);
   let text = prev ? `${prev}\n${added}` : added;
   let dropped = 0;
   let lines = 0;
   for (let i = text.length - 1; i >= 0; i--) {
      if (text[i] !== "\n") continue;
      lines++;
      if (lines >= maxLines) {
         dropped = i + 1;
         text = text.slice(dropped);
         break;
      }
   }
   // Text in prev keeps its position in the joined string, so an offset into prev moves back by `dropped`
   return { text, dropped };
}

export function isScrolledToBottom(el: { scrollHeight: number; scrollTop: number; clientHeight: number }) {
   return el.scrollHeight - el.scrollTop - el.clientHeight <= BOTTOM_SLACK_PX;
}

// How a line starts when the game itself logged it, not a mod: vanilla, Fabric, Forge and NeoForge name the
// thread (and the last two the logger), Paper and Bedrock only the level, Pumpkin uses no brackets
const GAME = String.raw`^(\[[^\]]*\] \[Server thread/INFO\]( \[[^\]]*(Minecraft|Dedicated)Server/?\])?:|\[[\d:. -]+ INFO\]:?|[\d:]+ +INFO) +`;

// Lines the Simplified console shows
const SIMPLIFIED = [
   /ERROR/, /FATAL/, /Exception/,
   // The mod list: a count, then "- name version" lines
   /Loading \d+ mods/, /^\s*- /, / -- /,
   /Done \(/,
   /issued (server )?command/i,
   /joined the game/, /left the game/,
   // Chat, in whatever format a team prefix or chat plugin gives it
   new RegExp(`${GAME}.*> `), /^> /, /Async Chat Thread/,
   /Starting minecraft server version/,
   // Boot progress, so Simplified isn't blank while a server starts (#210)
   /^\[init\]/, /RCON running on/, /Server started\./,
   // The same from Pumpkin, and what `say` writes (#88)
   /^[\d:]+ +INFO (Starting Pumpkin|Loading minecraft:|Server is now running|\[Server\])/, /\bpanicked at\b/,
   /\[Server thread\/INFO\]( \[[^\]]*(Minecraft|Dedicated)Server\/?\])?: \[(?!Rcon: Stopping)/,
   // `say` on Paper, where plugins start their lines with a [name] too
   new RegExp(`${GAME}(\\[Not Secure\\] )?\\[(Server|Rcon|@)\\] `),
   // Java refusing its launch options (#56)
   /^Error\b/, /^(Unrecognized|Improperly specified|Conflicting|Invalid|Unexpected|Missing)\b.*\b(option|heap|size|value)/,
];

// Java gives the reason on the next line
const JAVA_FAILED = /^Error occurred during initialization/;

// Errors modded servers log all the time that need no action (#443). They match from the start
// of the line, so chat that quotes one still shows.
const LOG_PREFIX = String.raw`^(\[[^\]]*\] ?)+: `;
const HARMLESS = [
   "Tried to load invalid item: ",
   "Failed to parse vibration listener for ",
   "Couldn't load advancements: ",
   String.raw`Object with ID \S+ specified in data map for registry `,
   "Unable to fill loot container in ",
   String.raw`Error \w+ registering dispenser behavior for item `,
   String.raw`\S+ is not a registered slot type`,
].map(message => new RegExp(LOG_PREFIX + message));
// The same, but with an exception on the lines below
const HARMLESS_WITH_EXCEPTION = [
   new RegExp(`${LOG_PREFIX}Parsing error loading curio`),
   /^\[[^\]]*\] \[iron431-patreon-service\/ERROR\]/,
];

// The exception under a logged error: its name, stack and causes
const EXCEPTION_LINE = /^(\s+at |\s*\.\.\. \d+ more|\s*(Caused by|Suppressed): |[\w.$]+Exception\b)/;

/** What the Simplified console keeps. Lines from the user's own commands always stay. */
export function simplifyConsole<T extends { text: string; fromCommand: boolean }>(lines: T[]): T[] {
   let underHarmless = false;
   return lines.filter(({ text, fromCommand }, i) => {
      if (fromCommand) return true;
      if (underHarmless && EXCEPTION_LINE.test(text)) return false;
      underHarmless = HARMLESS_WITH_EXCEPTION.some(p => p.test(text));
      if (underHarmless || HARMLESS.some(p => p.test(text))) return false;
      return (i > 0 && JAVA_FAILED.test(lines[i - 1].text)) || SIMPLIFIED.some(p => p.test(text));
   });
}
