import { request, RequestError } from "./request";

/** "changed": someone saved other notes in the meantime, and the user has to choose. "choosing": they just did. */
export type NotesState = { status: "saved" | "saving" | "changed" | "choosing" } | { status: "failed"; message: string };

const SAVE_AFTER = 800;

const notesUrl = (id: string) => `/api/instances/${encodeURIComponent(id)}/notes`;

/** Saves a server's notes while they're being written, one request at a time. */
export class NotesSaver {
   text: string;
   state: NotesState = { status: "saved" };
   /** Set while the notes are on screen */
   onState?: (state: NotesState) => void;
   private id: string;
   /** null if a save failed: it can have arrived anyway */
   private saved: string | null;
   private revision: string;
   private timer?: ReturnType<typeof setTimeout>;
   private running?: Promise<void>;

   constructor(id: string, text: string, revision: string) {
      this.id = id;
      this.text = this.saved = text;
      this.revision = revision;
   }

   /** Also while a save is under way, whatever the notes were changed to since */
   get unsaved() {
      return !!this.running || this.text !== this.saved;
   }

   edit(text: string) {
      if (this.state.status === "choosing") return;
      this.text = text;
      if (this.state.status === "changed") return;
      clearTimeout(this.timer);
      this.timer = setTimeout(() => void this.save(), SAVE_AFTER);
      this.show({ status: "saving" });
   }

   /** Saves now what isn't saved yet, unless the user has to choose first. */
   save(): Promise<void> {
      clearTimeout(this.timer);
      if (this.state.status === "changed" || this.state.status === "choosing") return Promise.resolve();
      this.running ??= this.send().finally(() => { this.running = undefined; });
      return this.running;
   }

   private async send() {
      try {
         while (this.text !== this.saved) {
            this.show({ status: "saving" });
            const sent = this.text;
            this.revision = (await request(notesUrl(this.id), "PUT", { text: sent, revision: this.revision })).revision;
            this.saved = sent;
         }
         this.show({ status: "saved" });
      } catch (e) {
         if (e instanceof RequestError && e.status === 409) this.show({ status: "changed" });
         else {
            this.saved = null;
            this.show({ status: "failed", message: e instanceof Error ? e.message : "" });
         }
      }
   }

   /** Ends "changed", with this window's notes or the ones saved elsewhere. */
   async choose(which: "mine" | "theirs") {
      if (this.state.status !== "changed") return;
      this.show({ status: "choosing" });
      let latest: { text: string; revision: string };
      try {
         latest = await request(notesUrl(this.id));
      } catch (e) {
         this.show({ status: "changed" });
         throw e;
      }
      this.saved = latest.text;
      this.revision = latest.revision;
      if (which === "theirs") this.text = latest.text;
      this.show({ status: "saved" });
      await this.save();
   }

   /** The server got another ID. */
   moveTo(id: string) {
      this.id = id;
      if (this.unsaved) void this.save();
   }

   /** The server is gone, and its notes with it. */
   discard() {
      clearTimeout(this.timer);
      this.text = this.saved ??= "";
   }

   private show(state: NotesState) {
      this.state = state;
      this.onState?.(state);
   }
}

// Notes that are open, or couldn't be saved when their tab was closed. Those are still there when it's opened again.
let kept = new Map<string, NotesSaver>();
// A tab that's closed and opened again gets the same notes, so that an answer that comes late can't replace newer ones
let loading = new Map<string, Promise<NotesSaver>>();
const users = new Map<string, { kept: typeof kept; loading: typeof loading }>();

/** Call it when someone logs in. Others who use this window after them don't get their unsaved notes, and they get them back. */
export function notesOf(username: string) {
   if (!users.has(username)) users.set(username, { kept: new Map(), loading: new Map() });
   ({ kept, loading } = users.get(username)!);
}

window.addEventListener("beforeunload", e => {
   for (const { kept: theirs } of users.values()) {
      for (const saver of theirs.values()) {
         if (!saver.unsaved) continue;
         // Leaving the page can end a request, so the browser asks
         if (theirs === kept) void saver.save();
         e.preventDefault();
      }
   }
});

export async function openNotes(id: string): Promise<NotesSaver> {
   const saver = kept.get(id);
   if (saver?.unsaved) {
      void saver.save(); // What was wrong can be over
      return saver;
   }
   const mine = { kept, loading };
   const load = loading.get(id) ?? request(notesUrl(id)).then(({ text, revision }) => {
      const opened = new NotesSaver(id, text, revision);
      if (mine.loading.get(id) === load) mine.kept.set(id, opened);
      return opened;
   }).finally(() => { if (mine.loading.get(id) === load) mine.loading.delete(id); });
   loading.set(id, load);
   return load;
}

/** The IDs of the servers with notes that aren't saved. */
export const unsavedNotes = () => [...kept].filter(([, saver]) => saver.unsaved).map(([id]) => id);

/** Call it when a server gets another ID, or null when it's deleted. A new server can get the old one. */
export function moveNotes(id: string, newId: string | null) {
   if (id === newId) return;
   loading.delete(id);
   const saver = kept.get(id);
   kept.delete(id);
   if (!saver) return;
   if (newId === null) return saver.discard();
   kept.set(newId, saver);
   saver.moveTo(newId);
}

/** Whether everything is saved. */
export async function closeNotes(saver: NotesSaver): Promise<boolean> {
   saver.onState = undefined;
   if (saver.unsaved) await saver.save();
   return !saver.unsaved;
}
