import { request, RequestError } from "./request";

/** "changed": someone saved other notes in the meantime, and the user has to choose. */
export type NotesState = { status: "saved" | "saving" | "changed" } | { status: "failed"; message: string };

const SAVE_AFTER = 800;

const notesUrl = (id: string) => `/api/instances/${encodeURIComponent(id)}/notes`;

/** Saves a server's notes while they're being written, one request at a time. */
export class NotesSaver {
   text: string;
   state: NotesState = { status: "saved" };
   /** Set while the notes are on screen */
   onState?: (state: NotesState) => void;
   private readonly id: string;
   private saved: string;
   private revision: string;
   private timer?: ReturnType<typeof setTimeout>;
   private running?: Promise<void>;

   constructor(id: string, text: string, revision: string) {
      this.id = id;
      this.text = this.saved = text;
      this.revision = revision;
   }

   get unsaved() {
      return this.text !== this.saved;
   }

   edit(text: string) {
      this.text = text;
      if (this.state.status === "changed") return;
      clearTimeout(this.timer);
      this.timer = setTimeout(() => void this.save(), SAVE_AFTER);
      this.show({ status: "saving" });
   }

   /** Saves now what isn't saved yet, unless the user has to choose first. */
   save(): Promise<void> {
      clearTimeout(this.timer);
      if (this.state.status === "changed") return Promise.resolve();
      this.running ??= this.send().finally(() => { this.running = undefined; });
      return this.running;
   }

   private async send() {
      try {
         while (this.unsaved) {
            this.show({ status: "saving" });
            const sent = this.text;
            this.revision = (await request(notesUrl(this.id), "PUT", { text: sent, revision: this.revision })).revision;
            this.saved = sent;
         }
         this.show({ status: "saved" });
      } catch (e) {
         if (e instanceof RequestError && e.status === 409) this.show({ status: "changed" });
         else this.show({ status: "failed", message: e instanceof Error ? e.message : "" });
      }
   }

   /** Ends "changed", with this window's notes or the ones saved elsewhere. */
   async choose(which: "mine" | "theirs") {
      const latest = await request(notesUrl(this.id));
      this.saved = latest.text;
      this.revision = latest.revision;
      if (which === "theirs") this.text = latest.text;
      this.show({ status: "saved" });
      await this.save();
   }

   private show(state: NotesState) {
      this.state = state;
      this.onState?.(state);
   }
}

// Notes that are open, or couldn't be saved when their tab was closed. Those are still there when it's opened again.
const kept = new Map<string, NotesSaver>();

window.addEventListener("beforeunload", e => {
   for (const saver of kept.values()) {
      if (!saver.unsaved) continue;
      // Leaving the page can end a request, so the browser asks
      void saver.save();
      e.preventDefault();
   }
});

export async function openNotes(id: string): Promise<NotesSaver> {
   const saver = kept.get(id);
   if (saver?.unsaved) return saver;
   const { text, revision } = await request(notesUrl(id));
   const opened = new NotesSaver(id, text, revision);
   kept.set(id, opened);
   return opened;
}

/** Whether everything is saved. */
export async function closeNotes(saver: NotesSaver): Promise<boolean> {
   saver.onState = undefined;
   if (saver.unsaved) await saver.save();
   return !saver.unsaved;
}
