import { useEffect, useState } from "react";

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
}

/** The fields the create and import forms offer, for Java or Bedrock. */
export function useServerPropertyFields(bedrockServer: boolean) {
   const [fields, setFields] = useState<ServerPropertyField[]>([]);
   useEffect(() => {
      let cancelled = false;
      fetch(`/api/server-properties/fields?bedrock_server=${bedrockServer}`)
         .then(res => (res.ok ? res.json() : { fields: [] }))
         .then(data => { if (!cancelled) setFields(data.fields || []); })
         .catch(() => { if (!cancelled) setFields([]); });
      return () => { cancelled = true; };
   }, [bedrockServer]);
   return fields;
}
