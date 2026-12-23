import test from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";

// e2e/contrast.spec.ts checks text on the real screens. This checks what isn't text, and that colours keep coming
// from index.css, so that both themes have them (#329).

const src = new URL("../src/", import.meta.url);
const css = readFileSync(new URL("index.css", src), "utf8");
const colours = (block) => Object.fromEntries([...block.matchAll(/--color-([\w-]+): (#[0-9A-F]{6});/gi)].map(([, name, value]) => [name, value]));
const dark = colours(css.slice(css.indexOf("@theme"), css.indexOf("\n}", css.indexOf("@theme"))));
const lightStart = css.indexOf('html[data-theme="light"] {');
const light = { ...dark, ...colours(css.slice(lightStart, css.indexOf("\n}", lightStart))) };

const luminance = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
   .map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
   .reduce((sum, c, i) => sum + c * [0.2126, 0.7152, 0.0722][i], 0);
const contrast = (a, b) => {
   const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
   return (hi + 0.05) / (lo + 0.05);
};

for (const [name, theme] of Object.entries({ dark, light })) {
   const atLeast = (min, a, b) => {
      const ratio = contrast(theme[a] ?? a, theme[b] ?? b);
      assert.ok(ratio >= min, `${a} on ${b} is ${ratio.toFixed(2)}, not ${min} in the ${name} theme`);
   };
   const backgrounds = ["sunken", "inset", "panel", "surface", "page", "raised"];

   test(`switches, dots and bars can be seen in the ${name} theme`, () => {
      for (const track of ["switch-off", "accent", "ok-solid", "warn-solid"]) atLeast(3, "#FFFFFF", track); // the knob
      for (const on of backgrounds) {
         atLeast(3, "switch-off", on);
         for (const mark of ["ok-mark", "warn-mark", "danger-mark", "info-mark", "accent-line"]) atLeast(3, mark, on);
      }
      for (const mark of ["ok-mark", "warn-mark", "danger-mark", "info-mark"]) atLeast(3, mark, "track");
      for (const on of backgrounds) atLeast(1.05, "hover-soft", on);
      for (const on of backgrounds) atLeast(1.3, "track", on);
   });

   test(`text can be read on every background of the ${name} theme`, () => {
      for (const on of [...backgrounds, "console", "control", "bar", "hover-soft", "hover"]) {
         for (const text of ["strong", "body", "soft", "muted", "faint", "accent-text", "ok", "warn", "danger", "info"]) atLeast(4.5, text, on);
      }
      const mix = (a, b, amount) => "#" + [1, 3, 5].map((i) => Math.round(parseInt(theme[a].slice(i, i + 2), 16) * amount
         + parseInt(theme[b].slice(i, i + 2), 16) * (1 - amount)).toString(16).padStart(2, "0")).join("");
      for (const tint of ["ok", "warn", "danger", "info", "violet", "teal", "accent-line"]) {
         for (const on of backgrounds) atLeast(4.5, tint === "accent-line" ? "accent-text" : tint, mix(tint, on, 0.2));
      }
      for (const solid of ["accent", "ok-solid", "warn-solid", "danger-solid", "info-solid"]) {
         atLeast(4.5, "on-solid", solid);
         atLeast(4.5, "on-solid", `${solid}-hover`);
      }
   });
}

test("components use the named colours", () => {
   const raw = /(?:bg|text|border(?:-[trblxy])?|divide|ring|from|to|via|fill|stroke|accent|outline|placeholder|shadow|caret|decoration)-(?:\[#[^\]]*\]|(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)-\d+)/g;
   const found = readdirSync(src, { recursive: true }).filter((file) => file.endsWith(".tsx"))
      .flatMap((file) => [...readFileSync(new URL(file.replaceAll("\\", "/"), src), "utf8").matchAll(raw)].map(([name]) => `${file}: ${name}`));
   assert.deepEqual(found, []);
   assert.doesNotMatch(css, /\[class\*=/);
});

test("tinted boxes and hovers aren't stronger than 20%, or text of the same colour can't be read on them", () => {
   const found = readdirSync(src, { recursive: true }).filter((file) => file.endsWith(".tsx"))
      .flatMap((file) => [...readFileSync(new URL(file.replaceAll("\\", "/"), src), "utf8").matchAll(/([\w-]+:)*bg-(ok|warn|danger|info|violet|teal|accent-line)\/(\d+)/g)]
         .filter(([name, , , amount]) => amount > 20 && !name.startsWith("selection:")).map(([name]) => `${file}: ${name}`));
   assert.deepEqual(found, []);
});
