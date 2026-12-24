// How a Java server's process is started, read from and written to its environment variables (#56).
// The image runs `java $JVM_XX_OPTS <Aikar's flags> $JVM_OPTS`; backend/jvm_options.py checks the result.

type Env = Record<string, string>;
export type JavaPreset = "default" | "aikar" | "low-ram";

// The simplest garbage collector: the least memory and CPU beside the heap. Told to hand memory back after a
// cleanup, which only works down to the initial RAM, so the preset lowers that too.
export const LOW_RAM_FLAGS = ["-XX:+UseSerialGC", "-XX:MinHeapFreeRatio=20", "-XX:MaxHeapFreeRatio=40"];
export const LOW_RAM_INITIAL = "512M";

// Isopod adds this to modded servers itself (ADD_OPENS in backend/curseforge_installs.py)
const ADD_OPENS = "--add-opens java.base/sun.misc=ALL-UNNAMED";

const words = (options?: string) => (options || "").split(/\s+/).filter(Boolean);
const isTrue = (value?: string) => ["true", "yes", "on", "1"].includes((value || "").toLowerCase());

/** env with key set, or without it when the value is empty. */
const withValue = (env: Env, key: string, value: string): Env => {
   if (value) return { ...env, [key]: value };
   const rest = { ...env };
   delete rest[key];
   return rest;
};

// Kept together as one block, so options the user set themselves are never taken for the preset's
const LOW_RAM_BLOCK = ` ${LOW_RAM_FLAGS.join(" ")} `;
const padded = (options?: string) => ` ${words(options).join(" ")} `;

export const javaPreset = (env: Env): JavaPreset =>
   isTrue(env.USE_AIKAR_FLAGS) ? "aikar" : padded(env.JVM_XX_OPTS).includes(LOW_RAM_BLOCK) ? "low-ram" : "default";

/** env with another preset. initialIsPresets: the initial RAM came from Low RAM and not from the user. */
export const withJavaPreset = (env: Env, preset: JavaPreset, initialIsPresets = false): Env => {
   const before = javaPreset(env);
   if (preset === before) return env;
   let next = withValue(env, "USE_AIKAR_FLAGS", preset === "aikar" ? "true" : "");
   if (padded(env.JVM_XX_OPTS).includes(LOW_RAM_BLOCK)) {
      next = withValue(next, "JVM_XX_OPTS", padded(env.JVM_XX_OPTS).replace(LOW_RAM_BLOCK, " ").trim());
      if (initialIsPresets && next.INIT_MEMORY === LOW_RAM_INITIAL) next = withValue(next, "INIT_MEMORY", "");
   }
   if (preset === "low-ram") {
      next = withValue(next, "JVM_XX_OPTS", `${next.JVM_XX_OPTS || ""}${LOW_RAM_BLOCK}`.trim());
      if (!next.INIT_MEMORY) next = withValue(next, "INIT_MEMORY", LOW_RAM_INITIAL);
   }
   return next;
};

export const withInitialMemory = (env: Env, value: string): Env => withValue(env, "INIT_MEMORY", value.trim().toUpperCase());

/** The user's own arguments, without the one Isopod adds. */
export const customJavaOptions = (env: Env): string => (env.JVM_OPTS || "").replace(ADD_OPENS, "").trimStart();

export const withCustomJavaOptions = (env: Env, value: string): Env => {
   // One line, like the other variables. The image splits it at spaces anyway.
   const typed = value.replace(/[\r\n]+/g, " ").trimStart();
   const added = (env.JVM_OPTS || "").includes(ADD_OPENS);
   return withValue(env, "JVM_OPTS", added ? (typed ? `${ADD_OPENS} ${typed}` : ADD_OPENS) : typed);
};
