import { useEffect, useState } from "react";
import { fromBackend } from "./backendTexts.ts";
import { t } from "./i18n.ts";

// One server.properties setting and the itzg env var that sets it (backend/server_properties.py, #89)
export interface ServerPropertyField {
   key: string;
   env: string;
   label: string;
   type: "text" | "number" | "boolean" | "select";
   default: string;
   help: string;
   options: string[] | null;
   min: number | null;
   max: number | null;
   max_length: number | null;
}

/** What's wrong with a value, by the limits backend/server_properties.py sends, or null. Blank means unset. */
function serverPropertyError(field: ServerPropertyField, value: string) {
   const text = value.trim();
   if (!text) return null;
   const label = fromBackend(field.label);
   if (field.type === "number" && field.min !== null && field.max !== null) {
      const limits = { label, min: field.min, max: field.max };
      if (!/^[+-]?\d+$/.test(text)) return t("{label} must be a whole number between {min} and {max}.", limits);
      if (Number(text) < field.min || Number(text) > field.max) return t("{label} must be between {min} and {max}.", limits);
   }
   // Counted in code points, as the backend does
   if (field.max_length && [...text].length > field.max_length) return t("{label} can be at most {max_length} characters.", { label, max_length: field.max_length });
   return null;
}

/** Env var -> error message, for the values the backend would reject. */
export function serverPropertyErrors(fields: ServerPropertyField[], values: Record<string, string>) {
   const errors: Record<string, string> = {};
   for (const field of fields) {
      const error = serverPropertyError(field, values[field.env] ?? "");
      if (error) errors[field.env] = error;
   }
   return errors;
}

/** The fields the create and import forms offer for a type of server. None if the user can't open those. */
export function useServerPropertyFields(serverType: string, enabled: boolean) {
   const [fields, setFields] = useState<ServerPropertyField[]>([]);
   useEffect(() => {
      if (!enabled) return;
      let cancelled = false;
      fetch(`/api/server-properties/fields?server_type=${encodeURIComponent(serverType)}`)
         .then(res => (res.ok ? res.json() : { fields: [] }))
         .then(data => { if (!cancelled) setFields(data.fields || []); })
         .catch(() => { if (!cancelled) setFields([]); });
      return () => { cancelled = true; };
   }, [serverType, enabled]);
   return fields;
}
