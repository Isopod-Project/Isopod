import { useLayoutEffect, useRef } from "react";
import { basicSetup } from "codemirror";
import { StreamLanguage } from "@codemirror/language";
import { json } from "@codemirror/lang-json";
import { yaml } from "@codemirror/lang-yaml";
import { properties } from "@codemirror/legacy-modes/mode/properties";
import { toml } from "@codemirror/legacy-modes/mode/toml";
import { EditorState } from "@codemirror/state";
import { oneDark } from "@codemirror/theme-one-dark";
import { EditorView, keymap } from "@codemirror/view";

interface Props {
   fileName: string;
   value: string;
   readOnly: boolean;
   onChange: (value: string) => void;
   onSave?: () => void;
}

function language(fileName: string) {
   switch (fileName.toLowerCase().split(".").pop()) {
      case "json": return json();
      case "yml":
      case "yaml": return yaml();
      case "toml": return StreamLanguage.define(toml);
      case "properties":
      case "cfg":
      case "conf":
      case "env": return StreamLanguage.define(properties);
      default: return [];
   }
}

export function FileEditor({ fileName, value, readOnly, onChange, onSave }: Props) {
   const host = useRef<HTMLDivElement>(null);
   const view = useRef<EditorView | null>(null);
   const latest = useRef({ value, onChange, onSave });

   useLayoutEffect(() => {
      latest.current = { value, onChange, onSave };
   }, [value, onChange, onSave]);

   useLayoutEffect(() => {
      if (!host.current) return;
      const initial = latest.current.value;
      const editor = new EditorView({
         parent: host.current,
         doc: initial,
         extensions: [
            basicSetup, language(fileName), oneDark,
            EditorState.lineSeparator.of(initial.includes("\r\n") ? "\r\n" : "\n"),
            EditorState.readOnly.of(readOnly),
            EditorView.contentAttributes.of({ "aria-label": fileName, "aria-readonly": String(readOnly) }),
            EditorView.theme({ "&": { height: "100%", backgroundColor: "#0D0D0D" }, ".cm-scroller": { overflow: "auto" } }),
            keymap.of([{ key: "Mod-s", preventDefault: true, run: () => { latest.current.onSave?.(); return true; } }]),
            EditorView.updateListener.of(update => {
               if (update.docChanged) latest.current.onChange(update.state.sliceDoc());
            }),
         ],
      });
      view.current = editor;
      return () => { editor.destroy(); view.current = null; };
   }, [fileName, readOnly]);

   useLayoutEffect(() => {
      const editor = view.current;
      if (editor && editor.state.sliceDoc() !== value) {
         editor.dispatch({ changes: { from: 0, to: editor.state.doc.length, insert: value } });
      }
   }, [value]);

   return <div ref={host} onKeyDown={event => event.stopPropagation()} className="min-h-0 flex-1 overflow-hidden text-xs" />;
}
