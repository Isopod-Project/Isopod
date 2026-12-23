import test from "node:test";
import assert from "node:assert/strict";
import { openModHomepage, resolveModHomepageUrl, safeModHomepageUrl } from "../src/lib/modHomepage.ts";

test("safeModHomepageUrl allows parsed http and https URLs", () => {
   assert.equal(safeModHomepageUrl("https://example.com/mod"), "https://example.com/mod");
   assert.equal(safeModHomepageUrl("  http://example.org:8080/page?a=1#h  "), "http://example.org:8080/page?a=1#h");
});

test("safeModHomepageUrl rejects unsupported schemes and malformed URLs", () => {
   const invalid = [
      null,
      undefined,
      "",
      "   ",
      "javascript:alert(1)",
      "JAVASCRIPT:alert(1)",
      "java\nscript:alert(1)",
      "data:text/html,<script>alert(1)</script>",
      "file:///etc/passwd",
      "vbscript:msgbox(1)",
      "ftp://example.com/mod.jar",
      "//evil.example.com/path",
      "/relative/path",
      "https://",
      "not a url",
   ];
   for (const raw of invalid) {
      assert.equal(safeModHomepageUrl(raw), null, `expected null for ${String(raw)}`);
   }
});

test("resolveModHomepageUrl enforces policy for enabled and disabled mod metadata", () => {
   assert.equal(
      resolveModHomepageUrl({ id: "good-mod", url: "https://modrinth.com/mod/sodium", provider: "local" }),
      "https://modrinth.com/mod/sodium",
   );
   // Explicit unsupported URL (or backend url_rejected flag) never falls back to Modrinth
   assert.equal(
      resolveModHomepageUrl({ id: "sodium", url: "javascript:alert(1)", provider: "modrinth" }),
      null,
   );
   assert.equal(
      resolveModHomepageUrl({ id: "sodium", url: null, url_rejected: true, provider: "modrinth" }),
      null,
   );
   // Local disabled/enabled jar without valid URL stays disabled (null)
   assert.equal(
      resolveModHomepageUrl({ id: "local-disabled", url: null, provider: "local" }),
      null,
   );
   // Modrinth mod without explicit url constructs a safe Modrinth destination
   assert.equal(
      resolveModHomepageUrl({ id: "lithium", url: null, provider: "modrinth" }),
      "https://modrinth.com/mod/lithium",
   );
});

test("openModHomepage opens allowed URLs with noopener,noreferrer and clears opener", () => {
   const calls = [];
   const fakeWin = { opener: { dashboard: true } };
   const opened = openModHomepage(
      { id: "ok", url: "https://example.com/mod", provider: "local" },
      (url, target, features) => {
         calls.push({ url, target, features });
         return fakeWin;
      },
   );
   assert.equal(opened, true);
   assert.deepEqual(calls, [
      { url: "https://example.com/mod", target: "_blank", features: "noopener,noreferrer" },
   ]);
   assert.equal(fakeWin.opener, null);
});

test("openModHomepage refuses unsupported or malformed URLs without calling window.open", () => {
   let called = false;
   const opener = () => {
      called = true;
      return null;
   };
   assert.equal(openModHomepage("javascript:alert(1)", opener), false);
   assert.equal(openModHomepage("data:text/html,hi", opener), false);
   assert.equal(openModHomepage({ id: "bad", url: "file:///etc/passwd", provider: "local" }, opener), false);
   assert.equal(called, false);
});
