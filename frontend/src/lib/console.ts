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
