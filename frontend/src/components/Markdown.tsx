import { createElement, useMemo, type ReactNode } from "react";
import { marked, type Token, type Tokens } from "marked";
import { t } from "../lib/i18n";

const HEADINGS = ["text-xl border-b border-line pb-1", "text-lg", "text-base", "text-sm", "text-sm", "text-sm"];
const ALIGN: Record<string, string> = { left: "text-left", center: "text-center", right: "text-right" };

const render = (tokens: Token[] | undefined, inLink = false): ReactNode[] => (tokens ?? []).map((token, i) => element(token, i, inLink));

function link(href: string, children: ReactNode, key: number) {
   // Anything else, such as javascript:, stays text
   if (!/^(https?:|mailto:)/i.test(href)) return <span key={key}>{children}</span>;
   return <a key={key} href={href} target="_blank" rel="noopener noreferrer" className="text-accent-text underline hover:text-strong">{children}</a>;
}

function element(token: Token, key: number, inLink: boolean): ReactNode {
   switch (token.type) {
      case "space":
      case "def": return null;
      case "heading":
         // Below the tab's own heading
         return createElement(`h${Math.min(token.depth + 3, 6)}`, { key, className: `font-bold text-strong ${HEADINGS[token.depth - 1]}` }, render(token.tokens));
      case "paragraph": return <p key={key}>{render(token.tokens)}</p>;
      case "strong": return <strong key={key} className="font-bold text-strong">{render(token.tokens, inLink)}</strong>;
      case "em": return <em key={key}>{render(token.tokens, inLink)}</em>;
      case "del": return <del key={key}>{render(token.tokens, inLink)}</del>;
      case "br": return <br key={key} />;
      case "hr": return <hr key={key} className="border-line" />;
      case "codespan": return <code key={key} className="px-1 py-0.5 rounded bg-control font-mono text-[0.9em]">{token.text}</code>;
      case "code": return <pre key={key} className="p-3 rounded bg-control font-mono text-xs whitespace-pre-wrap">{token.text}</pre>;
      case "blockquote": return <blockquote key={key} className="border-l-2 border-line pl-3 text-muted space-y-3">{render(token.tokens)}</blockquote>;
      case "link": return link(token.href, render(token.tokens, true), key);
      // Loading a picture would tell another site when someone reads the notes
      case "image": return inLink ? token.text || token.href : link(token.href, token.text || token.href, key);
      case "checkbox":
         return <input key={key} type="checkbox" checked={token.checked} disabled aria-label={token.checked ? t("Done") : t("Not done")} className="mr-2 align-middle" />;
      case "list": {
         const items = (token as Tokens.List).items.map((item, i) => (
            <li key={i} className={item.task ? "list-none -ml-5 [&>ul]:pl-11 [&>ol]:pl-11" : ""}>{render(item.tokens)}</li>
         ));
         return token.ordered
            ? <ol key={key} start={token.start || 1} className="list-decimal pl-6 space-y-1">{items}</ol>
            : <ul key={key} className="list-disc pl-6 space-y-1">{items}</ul>;
      }
      case "table": {
         const { header, rows } = token as Tokens.Table;
         const className = (cell: Tokens.TableCell) => `border border-line px-2 py-1 ${ALIGN[cell.align ?? "left"]}`;
         return (
            <div key={key} role="group" aria-label={t("Table")} tabIndex={0} className="overflow-x-auto [overflow-wrap:normal]"><table className="border-collapse">
               <thead><tr>{header.map((cell, i) => <th key={i} className={`${className(cell)} text-strong`}>{render(cell.tokens)}</th>)}</tr></thead>
               <tbody>{rows.map((row, r) => <tr key={r}>{row.map((cell, i) => <td key={i} className={className(cell)}>{render(cell.tokens)}</td>)}</tr>)}</tbody>
            </table></div>
         );
      }
      case "text":
         if (token.tokens) return <span key={key}>{render(token.tokens)}</span>;
         return token.text;
      // HTML and anything else: shown as it was written
      default: return "text" in token ? token.text : token.raw;
   }
}

/** Shows Markdown as React elements. HTML in it is shown as text, never used. */
export function Markdown({ text }: { text: string }) {
   const content = useMemo(() => {
      try {
         return render(marked.lexer(text, { gfm: true, breaks: true }));
      } catch {
         // Nested too deeply to follow
         return <pre className="whitespace-pre-wrap">{text}</pre>;
      }
   }, [text]);
   return <div className="space-y-3 text-sm text-body [overflow-wrap:anywhere]">{content}</div>;
}
