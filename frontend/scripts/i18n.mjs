// Finds the dashboard's texts in the code (#189), and what the translations in src/locales still need.
// Run it with: npm run i18n
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import ts from "typescript";
import { aboutPlugins } from "../src/lib/modText.ts";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
export const LOCALES = path.join(root, "src", "locales");

const sources = fs.readdirSync(path.join(root, "src"), { recursive: true }).map(String)
   .filter(file => /\.tsx?$/.test(file) && !/i18n\.ts$/.test(file)).sort();

/** Attributes that a user sees or a screen reader reads */
const SHOWN = new Set(["title", "placeholder", "aria-label", "alt", "label"]);
const hasWord = text => /\p{L}{2}/u.test(text);
const literal = node => node && (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node)) ? node.text : undefined;

/** `texts`: each text in the code, with where it is, and "plural" if it comes in forms by a number.
 *  `bare`: what is shown without a call to t. `dynamic`: calls with something that can't be found in the code. */
export function readTexts() {
   const texts = new Map(), bare = [];
   for (const file of sources) {
      const source = ts.createSourceFile(file, fs.readFileSync(path.join(root, "src", file), "utf8"), ts.ScriptTarget.Latest, true);
      const at = node => `${file}:${source.getLineAndCharacterOfPosition(node.getStart()).line + 1}`;
      const add = (text, node, plural = false) => texts.set(text, { at: at(node), plural });
      const visit = node => {
         if (ts.isCallExpression(node) && ts.isIdentifier(node.expression)) {
            const name = node.expression.text;
            if (name === "tn") add(literal(node.arguments[2]) ?? `not a plain text at ${at(node)}`, node, true);
            else if (["t", "msg", "rich", "modText"].includes(name)) {
               // What isn't a plain text was marked with msg() where it's defined
               const all = first => ts.isConditionalExpression(first) ? [...all(first.whenTrue), ...all(first.whenFalse)] : [literal(first)];
               for (const text of all(node.arguments[0])) {
                  if (text === undefined) continue;
                  add(text, node);
                  if (name === "modText") add(aboutPlugins(text), node);
               }
            }
         } else if (ts.isJsxText(node) && hasWord(node.text)) bare.push(`${at(node)} ${node.text.trim()}`);
         else if (ts.isJsxAttribute(node) && SHOWN.has(node.name.getText()) && node.initializer && ts.isStringLiteral(node.initializer) && hasWord(node.initializer.text))
            bare.push(`${at(node)} ${node.initializer.text}`);
         ts.forEachChild(node, visit);
      };
      visit(source);
   }
   return { texts, bare };
}

export const readLocales = () => fs.readdirSync(LOCALES).filter(f => f.endsWith(".json"))
   .map(file => ({ code: file.slice(0, -5), texts: JSON.parse(fs.readFileSync(path.join(LOCALES, file), "utf8")) }));

if (process.argv[1] === fileURLToPath(import.meta.url)) {
   const { texts, bare } = readTexts();
   for (const text of bare) console.log(`Not translatable, needs t(): ${text}`);
   for (const { code, texts: translated } of readLocales()) {
      const missing = [...texts].filter(([text]) => !Object.hasOwn(translated, text));
      const unused = Object.keys(translated).filter(text => !texts.has(text));
      console.log(`${code}: ${texts.size - missing.length} of ${texts.size} translated`);
      for (const [text, { at, plural }] of missing) console.log(`  missing${plural ? " (plural)" : ""}: ${JSON.stringify(text)}  ${at}`);
      for (const text of unused) console.log(`  not used any more: ${JSON.stringify(text)}`);
   }
}
