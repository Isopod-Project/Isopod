import { t } from "./i18n.ts";

/** Its message can be shown as it is. There's no status if Isopod didn't answer. */
export class RequestError extends Error {
   status?: number;
   constructor(message: string, status?: number) {
      super(message);
      this.status = status;
   }
}

/** Calls Isopod, and throws a RequestError if that fails. */
export async function send(url: string, method = "GET", json?: unknown): Promise<Response> {
   let res: Response;
   try {
      const body = json === undefined ? undefined : JSON.stringify(json);
      res = await fetch(url, body === undefined ? { method } : {
         method, body, headers: { "Content-Type": "application/json" },
         // Finishes even if the page is closed. Browsers only do that for up to 64 KB.
         keepalive: body.length < 20_000,
      });
   } catch {
      throw new RequestError(t("Can't reach Isopod."));
   }
   if (res.ok) return res;
   const body = await res.json().catch(() => null);
   throw new RequestError(typeof body?.detail === "string" ? body.detail : t("Something went wrong. Try again."), res.status);
}

/** Like send, for what the answer says. */
export const request = async (url: string, method = "GET", json?: unknown) => (await send(url, method, json)).json().catch(() => null);
