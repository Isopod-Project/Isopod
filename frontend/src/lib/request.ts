/** Calls Isopod, and throws an error that can be shown as it is if that fails. */
export async function send(url: string, method = "GET"): Promise<Response> {
   let res: Response;
   try {
      res = await fetch(url, { method });
   } catch {
      throw new Error("Can't reach Isopod.");
   }
   if (res.ok) return res;
   const body = await res.json().catch(() => null);
   throw new Error(typeof body?.detail === "string" ? body.detail : "Something went wrong. Try again.");
}

/** Like send, for what the answer says. */
export const request = async (url: string, method = "GET") => (await send(url, method)).json().catch(() => null);
