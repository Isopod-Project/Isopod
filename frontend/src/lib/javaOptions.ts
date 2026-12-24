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

export const javaPreset = (env: Env): JavaPreset => {
   if (isTrue(env.USE_AIKAR_FLAGS)) return "aikar";
   const set = words(env.JVM_XX_OPTS);
   return LOW_RAM_FLAGS.every(flag => set.includes(flag)) ? "low-ram" : "default";
};

export const withJavaPreset = (env: Env, preset: JavaPreset): Env => {
   const before = javaPreset(env);
   if (preset === before) return env;
   const others = words(env.JVM_XX_OPTS).filter(flag => !LOW_RAM_FLAGS.includes(flag));
   let next = withValue(env, "JVM_XX_OPTS", [...others, ...(preset === "low-ram" ? LOW_RAM_FLAGS : [])].join(" "));
   next = withValue(next, "USE_AIKAR_FLAGS", preset === "aikar" ? "true" : "");
   if (preset === "low-ram" && !next.INIT_MEMORY) next = withValue(next, "INIT_MEMORY", LOW_RAM_INITIAL);
   if (before === "low-ram" && next.INIT_MEMORY === LOW_RAM_INITIAL) next = withValue(next, "INIT_MEMORY", "");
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
