import { cloneElement, createElement, Fragment, isValidElement, useSyncExternalStore, type ReactNode } from "react";
import { remember, remembered } from "./storage.ts";

// The dashboard's languages (#189). The English text in the code is also the key of its translation, so whatever
// has no translation shows in English. The translations are in src/locales, one file per language.

/** Every language but English has a file in src/locales, named after its code. */
export const LANGUAGES = [
   { code: "en", name: "English" },
   { code: "es", name: "Español" },
] as const;
type Code = (typeof LANGUAGES)[number]["code"];

/** A text, or the forms of one with a number, by what Intl.PluralRules calls them */
type Translations = Record<string, string | Partial<Record<Intl.LDMLPluralRule, string>>>;
type Vars = Record<string, unknown>;

const FILES: Record<Exclude<Code, "en">, () => Promise<{ default: Translations }>> = {
   es: () => import("../locales/es.json", { with: { type: "json" } }),
};

const KEY = "isopod_language";
const listeners = new Set<() => void>();
let current: { code: Code; texts: Translations } = { code: "en", texts: {} };
let latest = 0;

const find = (code: string | null | undefined) => LANGUAGES.find(l => l.code === code)?.code;
/** Like "es-MX", which is close enough to "es" */
const browserLanguages = () => typeof navigator === "undefined" ? [] : navigator.languages ?? [navigator.language];

/** What the browser asks for, or English if Isopod has none of those. */
export const browserLanguage = (): Code => browserLanguages().map(l => find(l.split("-")[0])).find(Boolean) ?? "en";

const show = async (code: Code) => {
   const mine = ++latest;
   let texts: Translations = {};
   if (code !== "en") {
      try {
         texts = (await FILES[code]()).default;
      } catch (e) {
         console.error("Couldn't load the translations", e);
         code = "en";
      }
   }
   // Someone chose another one meanwhile
   if (mine !== latest) return;
   current = { code, texts };
   if (typeof document !== "undefined") document.documentElement.lang = code;
   listeners.forEach(changed => changed());
};

/** Show a user's language, or the browser's if they chose none. Done when its texts are there. */
export const setLanguage = (choice: string | null | undefined) => {
   // The login page can't know who's coming, so it uses the last one seen in this browser
   remember(KEY, find(choice) ?? null);
   return show(find(choice) ?? browserLanguage());
};

/** Before anyone has logged in */
export const startLanguage = () => show(find(remembered(KEY)) ?? browserLanguage());

const subscribe = (changed: () => void) => {
   listeners.add(changed);
   return () => { listeners.delete(changed); };
};
/** The language shown. Whatever isn't rendered by a component that calls this stays as it was after a change. */
export const useLanguage = () => useSyncExternalStore(subscribe, () => current.code);

/** For dates and numbers: the browser's own variant of the language, such as en-GB, if it has one. */
export const locale = () => browserLanguages().find(l => l.split("-")[0] === current.code) ?? current.code;

/** A number with this many decimals: 1.5 in English, 1,5 in Spanish */
export const decimal = (n: number, digits = 1) =>
   n.toLocaleString(locale(), { minimumFractionDigits: digits, maximumFractionDigits: digits, useGrouping: false });

const shown = (value: unknown) =>
   value === null || value === undefined || typeof value === "boolean" ? "" : String(value);
const fill = (text: string, vars?: Vars) =>
   vars ? text.replace(/\{(\w+)\}/g, (all, name) => Object.hasOwn(vars, name) ? shown(vars[name]) : all) : text;

const textFor = (text: string) => {
   const found = Object.hasOwn(current.texts, text) ? current.texts[text] : undefined;
   return typeof found === "string" ? found : text;
};

/** A text in the user's language. {name} in it is replaced by vars.name. */
export const t = (text: string | Msg, vars?: Vars) => fill(textFor(text as string), vars);

/** A text that says how many: tn(2, "{n} backup", "{n} backups"). The second one is the key of the translation. */
export const tn = (n: number, one: string, other: string, vars?: Vars) => {
   const forms = Object.hasOwn(current.texts, other) ? current.texts[other] : undefined;
   const all = { n: n.toLocaleString(locale()), ...vars };
   if (typeof forms !== "object") return fill(n === 1 ? one : other, all);
   return fill(forms[new Intl.PluralRules(current.code).select(n)] ?? forms.other ?? other, all);
};

/** A text that still has to go through t(). It isn't a string to TypeScript, so that forgetting t() is an error. */
export type Msg = { readonly needsT: unique symbol };
/** Marks a text that is translated where it's shown, with t(). For what's defined before a language is known. */
export const msg = (text: string) => text as unknown as Msg;

const TAG = /<(\d+)>([\s\S]*?)<\/\1>|<(\d+)\/>/g;
const withParts = (text: string, parts: ReactNode[]): ReactNode[] => {
   const out: ReactNode[] = [];
   let end = 0;
   for (const match of text.matchAll(TAG)) {
      if (match.index > end) out.push(text.slice(end, match.index));
      const part = parts[Number(match[1] ?? match[3])];
      const inside = match[1] !== undefined && isValidElement(part) ? cloneElement(part, {}, ...withParts(match[2], parts)) : part;
      out.push(createElement(Fragment, { key: out.length }, inside));
      end = match.index + match[0].length;
   }
   if (end < text.length) out.push(text.slice(end));
   return out;
};

/** A text with elements in it: rich("Open <0>Settings</0>", [<b />]). <0/> stands for a whole element. A translation may order them differently. */
export const rich = (text: string | Msg, parts: ReactNode[], vars?: Vars): ReactNode => {
   // The values go in last, so that nothing in them is taken for a tag
   const values: ReactNode[] = [...parts];
   const marked = textFor(text as string).replace(/\{(\w+)\}/g, (all, name) =>
      vars && Object.hasOwn(vars, name) ? `<${values.push(shown(vars[name])) - 1}/>` : all);
   return createElement(Fragment, null, ...withParts(marked, values));
};
