const LINE = "resource-pack-id";

/** The environment to save, with what the server image needs to forget an old resource pack (Java), or
 *  without any of that (Bedrock, #140). */
export function resourcePackEnv(environment: Record<string, string>, noPacks: boolean): Record<string, string> {
   const env = { ...environment };
   const custom = (env.CUSTOM_SERVER_PROPERTIES || "").split("\n").filter(line => line.trim() && !line.trim().startsWith(LINE));
   // Not a setting of the image
   delete env.REQUIRE_RESOURCE_PACK;

   if (noPacks) {
      // Earlier versions saved these for Bedrock too
      delete env.RESOURCE_PACK_ID;
      if (custom.length) env.CUSTOM_SERVER_PROPERTIES = custom.join("\n");
      else delete env.CUSTOM_SERVER_PROPERTIES;
      return env;
   }

   // The image only changes server.properties for variables that are there, so without these the ID of
   // an old pack would stay in it. It has no variable for the ID itself.
   env.RESOURCE_PACK_ID = "";
   env.CUSTOM_SERVER_PROPERTIES = [`${LINE}=`, ...custom].join("\n");
   if (env.RESOURCE_PACK_ENFORCE === "true") env.RESOURCE_PACK_ENFORCE = "TRUE";
   if (env.RESOURCE_PACK_PROMPT && !env.RESOURCE_PACK_PROMPT.trim().startsWith("{")) {
      env.RESOURCE_PACK_PROMPT = JSON.stringify({ text: env.RESOURCE_PACK_PROMPT });
   }
   return env;
}
