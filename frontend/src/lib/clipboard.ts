import { t } from "./i18n.ts";

export const copyFailed = () => t("The browser didn't allow copying. Select the text and copy it by hand.");

/** Copies text. Browsers have navigator.clipboard only on HTTPS and localhost, not on http://<network address>. */
export async function copyText(text: string): Promise<void> {
   if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);

   const focused = document.activeElement as HTMLElement | null;
   const area = document.createElement("textarea");
   area.value = text;
   area.readOnly = true; // No keyboard on phones
   area.style.cssText = "position:fixed;left:-9999px;top:0";
   // Dialogs keep the focus inside them
   (focused?.closest("[role=dialog]") ?? document.body).appendChild(area);
   try {
      area.focus({ preventScroll: true });
      area.select();
      if (!document.execCommand("copy")) throw new Error(t("The browser refused to copy"));
   } finally {
      area.remove();
      focused?.focus({ preventScroll: true });
   }
}
