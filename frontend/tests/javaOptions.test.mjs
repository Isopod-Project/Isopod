import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
   customJavaOptions, javaPreset, withCustomJavaOptions, withInitialMemory, withJavaPreset, LOW_RAM_FLAGS,
} from "../src/lib/javaOptions.ts";

const ADD_OPENS = "--add-opens java.base/sun.misc=ALL-UNNAMED";
const EXIT_ON_OOM = "-XX:+ExitOnOutOfMemoryError";

test("a preset can be picked and taken back without touching other options", () => {
   const start = { MEMORY: "4G", JVM_XX_OPTS: EXIT_ON_OOM };
   assert.equal(javaPreset(start), "default");
   const aikar = withJavaPreset(start, "aikar");
   assert.deepEqual(aikar, { ...start, USE_AIKAR_FLAGS: "true" });
   const low = withJavaPreset(aikar, "low-ram");
   assert.equal(javaPreset(low), "low-ram");
   assert.deepEqual(low, { MEMORY: "4G", JVM_XX_OPTS: [EXIT_ON_OOM, ...LOW_RAM_FLAGS].join(" "), INIT_MEMORY: "512M" });
   assert.deepEqual(withJavaPreset(low, "default", true), start);
});

test("the Low RAM preset keeps an initial RAM the user chose", () => {
   for (const INIT_MEMORY of ["1G", "512M"]) {
      const low = withJavaPreset({ MEMORY: "4G", INIT_MEMORY }, "low-ram");
      assert.equal(low.INIT_MEMORY, INIT_MEMORY);
      assert.equal(withJavaPreset(low, "default").INIT_MEMORY, INIT_MEMORY);
   }
});

test("options the user set themselves survive every preset, also ones Low RAM has too", () => {
   const start = { MEMORY: "4G", INIT_MEMORY: "1G", JVM_XX_OPTS: `-XX:MinHeapFreeRatio=20 ${EXIT_ON_OOM}` };
   assert.equal(withJavaPreset(start, "aikar").JVM_XX_OPTS, start.JVM_XX_OPTS);
   assert.deepEqual(withJavaPreset(withJavaPreset(start, "low-ram"), "default"), start);
});

test("presets set by hand are recognised", () => {
   for (const value of ["TRUE", "yes", "1"]) assert.equal(javaPreset({ USE_AIKAR_FLAGS: value }), "aikar");
   assert.equal(javaPreset({ USE_AIKAR_FLAGS: "false" }), "default");
});

test("Isopod's own argument is hidden, and kept when the user's change", () => {
   const python = readFileSync(new URL("../../backend/curseforge_installs.py", import.meta.url), "utf8");
   assert.ok(python.includes(`ADD_OPENS = "${ADD_OPENS}"`));
   const start = { JVM_OPTS: ADD_OPENS };
   assert.equal(customJavaOptions(start), "");
   const typed = withCustomJavaOptions(start, "-Da=1 ");
   assert.equal(typed.JVM_OPTS, `${ADD_OPENS} -Da=1 `);
   assert.equal(customJavaOptions(typed), "-Da=1 ");
   assert.deepEqual(withCustomJavaOptions(typed, ""), start);
});

test("lines become one, and a dollar sign stays as typed", () => {
   const env = withCustomJavaOptions({}, "-Da=1\r\n-Db=$HOME");
   assert.equal(env.JVM_OPTS, "-Da=1 -Db=$HOME");
   assert.equal(customJavaOptions(env), "-Da=1 -Db=$HOME");
   assert.deepEqual(withCustomJavaOptions(env, ""), {});
});

test("an empty initial RAM goes back to the server's RAM", () => {
   assert.deepEqual(withInitialMemory({ MEMORY: "4G" }, " 1g "), { MEMORY: "4G", INIT_MEMORY: "1G" });
   assert.deepEqual(withInitialMemory({ MEMORY: "4G", INIT_MEMORY: "1G" }, ""), { MEMORY: "4G" });
});
