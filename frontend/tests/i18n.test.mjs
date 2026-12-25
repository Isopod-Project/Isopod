import assert from "node:assert/strict"
import fs from "node:fs"
import test from "node:test"
import { readLocales, readTexts } from "../scripts/i18n.mjs"
import { LANGUAGES } from "../src/lib/i18n.ts"
import { BACKEND_TEXTS, fromBackend, PATTERNS } from "../src/lib/backendTexts.ts"

const { texts, bare } = readTexts()
const locales = readLocales()

test("every text on the page can be translated", () => {
  assert.deepEqual(bare, [], "Put these in t(), see the development guide")
  assert.deepEqual([...texts.keys()].filter((text) => text.startsWith("not a plain text")), [])
})

test("every language has a file, and every file a language", () => {
  assert.deepEqual(locales.map((l) => l.code).sort(), LANGUAGES.map((l) => l.code).filter((code) => code !== "en").sort())
})

const placeholders = (text) => [...new Set(text.match(/\{\w+\}/g))].sort()
const tags = (text) => (text.match(/<\/?\d+\/?>/g) ?? []).sort()

for (const { code, texts: translations } of locales) {
  // What has no translation yet shows in English, which is fine: npm run i18n lists it
  test(`${code} only has texts that are in the code`, () => {
    assert.deepEqual(Object.keys(translations).filter((text) => !texts.has(text)), [])
  })

  test(`${code} keeps the placeholders and tags, and has the plural forms it needs`, () => {
    const needed = new Intl.PluralRules(code).resolvedOptions().pluralCategories
    for (const [text, translation] of Object.entries(translations)) {
      const plural = texts.get(text)?.plural
      assert.equal(typeof translation, plural ? "object" : "string", text)
      if (plural) {
        assert.ok(translation.other, `${text} needs "other"`)
        assert.deepEqual(Object.keys(translation).filter((form) => !needed.includes(form)), [], text)
      }
      for (const form of plural ? Object.values(translation) : [translation]) {
        assert.ok(form.trim(), `${text} is empty`)
        assert.deepEqual(tags(form), tags(text), text)
        // "one" may leave the number out
        const without = (list) => plural ? list.filter((name) => name !== "{n}") : list
        assert.deepEqual(without(placeholders(form)), without(placeholders(text)), text)
      }
    }
  })
}

test("the backend still says what's translated for it", () => {
  const folder = new URL("../../backend/", import.meta.url)
  const code = fs.readdirSync(folder).filter((name) => name.endsWith(".py"))
    .map((name) => fs.readFileSync(new URL(name, folder), "utf8")).join("\n")
    // One text on several lines
    .replace(/"\s*\n\s*f?"/g, "").replaceAll('\\"', '"')
  // Those that it puts together from pieces
  const pieces = {
    "Before changing mods": ["Before changing {kind}"],
    "Before updating mods": ['"Before updating"'],
    "Before updating plugins": ['"Before updating"'],
    "Before changing {what} {from} → {to}": ["{old} → {new}"],
    "It failed to start, with exit code {code}.": ["failed to start, with exit code {code}"],
    "It stopped unexpectedly with exit code {code}.": ["stopped unexpectedly with exit code {code}"],
    "That happened {count} times in a row, so Isopod stopped restarting it.": ["That happened {count}, so Isopod stopped restarting it.", '"times in a row"'],
    "That happened {count} times within 2 minutes, so Isopod stopped restarting it.": ['"times within 2 minutes"'],
    "The disk with your servers is almost full: {free} of {total} is free.": ["The disk with {what} is almost full: {free} of {total} is free.", '"your servers"'],
    "The disk with your backups is almost full: {free} of {total} is free.": ['"your backups"'],
  }
  const anything = (text) => new RegExp(text.replace(/[.*+?^$()|[\]\\]/g, "\\$&").replace(/\{\w+\}/g, "[^\\n]+?"), "i")
  const gone = [...BACKEND_TEXTS, ...PATTERNS.map(([, text]) => text)].flatMap((text) => pieces[text] ?? [text]).filter((text) => !anything(text).test(code))
  assert.deepEqual(gone, [])
})

test("a text of the backend without a translation stays whole", () => {
  assert.equal(fromBackend("Something new."), "Something new.")
  assert.equal(fromBackend(null), "")
})

test("a text without a translation shows in English, filled in, with its number", async () => {
  const { setLanguage, t, tn } = await import("../src/lib/i18n.ts")
  await setLanguage("es")
  assert.equal(t("Settings"), "Ajustes")
  assert.equal(t("Nobody translated {this}", { this: "text" }), "Nobody translated text")
  assert.equal(tn(1, "{n} odd thing", "{n} odd things"), "1 odd thing")
  assert.equal(tn(2, "{n} odd thing", "{n} odd things"), "2 odd things")
})
