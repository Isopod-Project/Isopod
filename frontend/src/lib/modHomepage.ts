export interface ModHomepageSource {
   url?: string | null;
   url_rejected?: boolean;
   id?: string | null;
   provider?: string | null;
}

const SAFE_MODRINTH_ID = /^[A-Za-z0-9._-]+$/;

/**
 * Validate an external mod homepage destination.
 * Accepts only parsed http:// or https:// URLs with a non-empty hostname;
 * rejects javascript:, data:, file:, relative URLs, control characters, and malformed URLs.
 */
export function safeModHomepageUrl(raw: string | null | undefined): string | null {
   if (typeof raw !== "string") return null;
   const trimmed = raw.trim();
   if (!trimmed) return null;
   for (let i = 0; i < trimmed.length; i++) {
      const code = trimmed.charCodeAt(i);
      if (code < 0x20 || code === 0x7f) return null;
   }
   try {
      const parsed = new URL(trimmed);
      if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return null;
      if (!parsed.hostname) return null;
      return parsed.href;
   } catch {
      return null;
   }
}

/**
 * Resolve the validated homepage URL for a selected mod (enabled or disabled).
 * Explicit metadata URLs must pass HTTP/HTTPS validation and never fall back to another destination
 * when malformed or using an unsupported scheme. When no explicit URL is present, Modrinth mods
 * fall back to their Modrinth project page.
 */
export function resolveModHomepageUrl(mod: ModHomepageSource | null | undefined): string | null {
   if (!mod) return null;
   if (mod.url_rejected) return null;
   if (typeof mod.url === "string" && mod.url.trim().length > 0) {
      return safeModHomepageUrl(mod.url);
   }
   if (mod.provider === "modrinth" && typeof mod.id === "string") {
      const id = mod.id.trim();
      if (SAFE_MODRINTH_ID.test(id)) {
         return safeModHomepageUrl(`https://modrinth.com/mod/${encodeURIComponent(id)}`);
      }
   }
   return null;
}

/**
 * Open a validated mod homepage URL in a new browsing context isolated from the dashboard.
 * Returns true if an allowed HTTP/HTTPS URL was opened, or false if rejected.
 */
export function openModHomepage(
   rawOrMod: string | ModHomepageSource | null | undefined,
   opener: (url?: string | URL, target?: string, features?: string) => Window | null = (u, t, f) => window.open(u, t, f),
): boolean {
   const target = typeof rawOrMod === "string" ? safeModHomepageUrl(rawOrMod) : resolveModHomepageUrl(rawOrMod);
   if (!target) return false;
   const win = opener(target, "_blank", "noopener,noreferrer");
   if (win) {
      try {
         win.opener = null;
      } catch {
         // Cross-origin windows may disallow setting opener; noopener already isolates them.
      }
   }
   return true;
}
