import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Check, NotebookPen, RefreshCw } from "lucide-react";
import { Markdown } from "./Markdown";
import type { ShowAlert } from "../lib/dialogs";
import { closeNotes, openNotes, type NotesSaver, type NotesState } from "../lib/notes";
import { msg, rich, t } from "../lib/i18n";

const MAX_LENGTH = 100_000;

const TEMPLATES = [
   {
      name: msg("Setup checklist"),
      text: msg("# Setup checklist\n\n- [ ] Forward the port on the router\n- [ ] Set the whitelist and operators\n- [ ] Turn on scheduled backups\n- [ ] Send the address to the players\n\n## Good to know\n\n- Address: \n- Where the world is from: \n"),
   },
   { name: msg("Mod changelog"), text: msg("# Mod changelog\n\n## Planned\n\n- [ ] \n\n## Done\n\n| Date | Mod | Change |\n| --- | --- | --- |\n|  |  |  |\n") },
   { name: msg("Rules"), text: msg("# Rules\n\n1. Be kind to each other.\n2. No griefing or stealing.\n3. \n\n## For operators\n\n- \n") },
];

const errorText = (e: unknown) => e instanceof Error ? e.message : t("Something went wrong. Try again.");
const smallButton = "px-3 py-1.5 rounded bg-control hover:bg-hover-strong text-body text-xs font-bold disabled:opacity-50";

export function NotesPanel({ instanceId, showAlert }: { instanceId: string; showAlert: ShowAlert }) {
   const [notes, setNotes] = useState<NotesSaver | null>(null);
   const [text, setText] = useState("");
   const [state, setState] = useState<NotesState>({ status: "saved" });
   const [writing, setWriting] = useState(true);
   const [loadError, setLoadError] = useState("");
   const [attempt, setAttempt] = useState(0);
   const [chooseError, setChooseError] = useState("");
   const box = useRef<HTMLTextAreaElement>(null);
   const alert = useRef(showAlert);
   useEffect(() => { alert.current = showAlert; });

   useEffect(() => {
      let opened: NotesSaver | null = null;
      let closed = false;
      openNotes(instanceId).then(saver => {
         if (closed) return;
         opened = saver;
         saver.onState = setState;
         setNotes(saver);
         setText(saver.text);
         setState(saver.state);
         setWriting(!saver.text || saver.unsaved);
      }, e => { if (!closed) setLoadError(errorText(e)); });
      return () => {
         closed = true;
         if (!opened) return;
         void closeNotes(opened).then(saved => {
            if (!saved) void alert.current(t("Your last changes to the notes aren't saved. Open the Notes tab of that server again to save them."), t("Notes Not Saved"));
         });
      };
   }, [instanceId, attempt]);

   const change = (value: string) => {
      setText(value);
      notes?.edit(value);
   };

   const choose = async (which: "mine" | "theirs") => {
      setChooseError("");
      try {
         await notes?.choose(which);
         if (notes) setText(notes.text);
      } catch (e) {
         setChooseError(errorText(e));
      }
   };

   return (
      <div className="flex flex-col h-full p-10 phone:p-4 overflow-auto animate-in fade-in slide-in-from-bottom-4 duration-300">
         <div className="max-w-3xl mx-auto w-full flex-1 flex flex-col gap-4">
            <div>
               <div className="flex items-center gap-3 mb-2">
                  <NotebookPen className="w-8 h-8 text-accent-text" />
                  <h3 className="text-2xl font-bold text-strong">{t("Notes")}</h3>
               </div>
               <p className="text-faint text-sm">
                  {t("For whoever looks after this server: what's planned, how it's set up, what changed. Players can't see them. Duplicates and exports of the server include them.")}
               </p>
            </div>

            {loadError ? (
               <div role="alert" className="flex flex-wrap items-center gap-3 text-sm text-danger">
                  {rich("Couldn't load the notes: {loadError}<0>Try again</0>", [<button onClick={() => { setLoadError(""); setAttempt(attempt + 1); }} className={smallButton} />], { loadError })}
               </div>
            ) : !notes ? (
               <div role="status" className="flex items-center gap-2 text-sm text-faint"><RefreshCw className="w-4 h-4 animate-spin" /> {t("Loading notes…")}</div>
            ) : (
               <>
                  <div className="flex flex-wrap items-center justify-between gap-3">
                     <div role="group" aria-label={t("Notes view")} className="flex rounded bg-control p-0.5">
                        {[{ label: t("Write"), on: writing }, { label: t("Preview"), on: !writing }].map(({ label, on }) => (
                           <button key={label} aria-pressed={on} onClick={() => setWriting(label === "Write")}
                              className={`px-3 py-1 rounded text-xs font-bold ${on ? "bg-accent text-on-solid" : "text-muted hover:text-body"}`}>
                              {label}
                           </button>
                        ))}
                     </div>
                     <div role="status" className="text-xs flex items-center gap-2">
                        {state.status === "saving" && <span className="text-faint flex items-center gap-1"><RefreshCw className="w-3 h-3 animate-spin" /> {t("Saving…")}</span>}
                        {state.status === "saved" && <span className="text-faint flex items-center gap-1"><Check className="w-3 h-3 text-ok" /> {text ? t("Saved") : t("Saves by itself")}</span>}
                        {state.status === "failed" && (
                           <>
                              <span className="text-danger flex items-center gap-1"><AlertTriangle className="w-3 h-3 shrink-0" /> {t("Not saved: {message}", { message: state.message })}</span>
                              <button onClick={() => void notes.save()} className={smallButton}>{t("Try again")}</button>
                           </>
                        )}
                     </div>
                  </div>

                  {(state.status === "changed" || state.status === "choosing") && (
                     <div role="alert" className="bg-warn/5 border border-warn/30 rounded-lg p-4 flex flex-wrap items-center gap-3 text-sm text-warn">
                        <span className="flex-1 min-w-48">{t("These notes were changed somewhere else, so yours aren't saved. Which do you want to keep? The other ones are lost.")}</span>
                        <button onClick={() => void choose("mine")} disabled={state.status === "choosing"} className={smallButton}>{t("Keep mine")}</button>
                        <button onClick={() => void choose("theirs")} disabled={state.status === "choosing"} className={smallButton}>{t("Load the others")}</button>
                        {chooseError && <span className="w-full text-danger">{chooseError}</span>}
                     </div>
                  )}

                  {writing ? (
                     <>
                        {!text && (
                           <div className="flex flex-wrap items-center gap-2 text-xs text-faint">
                              {t("Start with:")}
                              {TEMPLATES.map(({ name, text }, i) => (
                                 <button key={i} onClick={() => { change(t(text)); box.current?.focus(); }} className={smallButton}>{t(name)}</button>
                              ))}
                           </div>
                        )}
                        <textarea
                           ref={box}
                           aria-label={t("Notes")}
                           value={text}
                           maxLength={MAX_LENGTH}
                           readOnly={state.status === "choosing"}
                           onChange={e => change(e.target.value)}
                           onKeyDown={e => {
                              if (e.key.toLowerCase() !== "s" || !(e.ctrlKey || e.metaKey)) return;
                              e.preventDefault();
                              void notes.save();
                           }}
                           placeholder={t("Write anything. Markdown works too:\n\n# Heading\n- [ ] Something to do\n**bold**, `code`, [a link](https://example.com)")}
                           className="flex-1 min-h-64 w-full resize-none rounded-lg border border-line bg-surface p-4 font-mono text-sm text-body placeholder:text-faint"
                        />
                     </>
                  ) : (
                     <div data-testid="notes-preview" className="flex-1 rounded-lg border border-line bg-surface p-4">
                        {text.trim() ? <Markdown text={text} /> : <p className="text-sm text-faint">{t("Nothing written yet.")}</p>}
                     </div>
                  )}
               </>
            )}
         </div>
      </div>
   );
}
