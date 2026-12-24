import type { Page } from "@playwright/test"
import { expect, test } from "./fixtures"

// API tokens in Settings (#68)
const token = (id: string, name: string, extra = {}) => ({ id, name, scopes: ["read"], created: 1766000000, last_used: null, ...extra })

async function serve(page: Page, tokens: ReturnType<typeof token>[]) {
  const calls: { method: string; path: string; body: unknown }[] = []
  await page.route(/\/api\/auth\/tokens/, async (route) => {
    const req = route.request(), path = new URL(req.url()).pathname
    if (req.method() === "GET") return route.fulfill({ json: tokens })
    calls.push({ method: req.method(), path, body: req.postDataJSON() })
    if (req.method() === "DELETE") {
      tokens = tokens.filter((t) => t.id !== path.split("/").pop())
      return route.fulfill({ json: { ok: true } })
    }
    const made = token("new", req.postDataJSON().name, { scopes: req.postDataJSON().scopes })
    tokens = [made, ...tokens]
    return route.fulfill({ json: { ...made, token: "isopod_aaaaaaaaaa" } })
  })
  return calls
}

async function open(page: Page) {
  await page.goto("/")
  await page.getByRole("button", { name: "Settings", exact: true }).click()
  await page.getByTestId("settings-tabs").getByRole("button", { name: "API Tokens" }).click()
}

test("a new token is shown once, with only the chosen permissions", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"])
  const calls = await serve(page, [])
  await open(page)
  await expect(page.getByText("There are no tokens yet.")).toBeVisible()
  const create = page.getByRole("button", { name: "Create Token" })
  await expect(create).toBeDisabled()
  await page.getByLabel("Name", { exact: true }).fill("Discord bot")
  await page.getByRole("checkbox", { name: /Read status/ }).uncheck()
  await expect(create).toBeDisabled()
  await page.getByRole("checkbox", { name: /Start and stop/ }).check()
  await create.click()

  const shown = page.getByRole("region", { name: "New token" })
  await expect(shown.getByLabel("Token", { exact: true })).toHaveValue("isopod_aaaaaaaaaa")
  await expect(shown.getByLabel("Token", { exact: true })).toBeFocused()
  // Another one would replace it before it's copied
  await expect(create).toHaveCount(0)
  expect(calls).toEqual([{ method: "POST", path: "/api/auth/tokens", body: { name: "Discord bot", scopes: ["control"] } }])
  await shown.getByRole("button", { name: "Copy" }).click()
  await expect(shown.getByRole("status")).toHaveText("Copied.")
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe("isopod_aaaaaaaaaa")
  await shown.getByRole("button", { name: "Done" }).click()
  await expect(shown).toHaveCount(0)
  await expect(page.getByLabel("Name", { exact: true })).toBeFocused()
  const row = page.getByRole("region", { name: "Your tokens" }).getByRole("listitem")
  await expect(row).toContainText("Discord bot")
  await expect(row).toContainText("Start and stop")
  await expect(row).toContainText("Never used")
})

test("a token is only revoked after a confirmation", async ({ page }) => {
  const calls = await serve(page, [token("a1", "Home Assistant", { last_used: 1766300000 }), token("b2", "Old script")])
  await open(page)
  const list = page.getByRole("region", { name: "Your tokens" })
  await list.getByRole("button", { name: "Revoke Old script" }).click()
  await page.getByRole("button", { name: "Cancel" }).last().click()
  await expect(list.getByRole("listitem")).toHaveCount(2)
  expect(calls).toEqual([])
  await list.getByRole("button", { name: "Revoke Old script" }).click()
  await page.getByRole("button", { name: "Revoke", exact: true }).click()
  await expect(list.getByRole("listitem")).toHaveCount(1)
  await expect(list).toContainText("Home Assistant")
  await expect(list.getByRole("heading")).toBeFocused()
  expect(calls.map((c) => `${c.method} ${c.path}`)).toEqual(["DELETE /api/auth/tokens/b2"])
})

test("a list that arrives late doesn't hide a new token", async ({ page }) => {
  const made = token("new", "Bot")
  let answerFirst = () => {}, isMade = false
  const waiting = new Promise<void>((resolve) => { answerFirst = resolve })
  await page.route("**/api/auth/tokens", async (route) => {
    if (route.request().method() === "POST") {
      isMade = true
      return route.fulfill({ json: { ...made, token: "isopod_aaaaaaaaaa" } })
    }
    if (isMade) return route.fulfill({ json: [made] })
    await waiting
    return route.fulfill({ json: [] })
  })
  await open(page)
  await page.getByLabel("Name", { exact: true }).fill("Bot")
  await page.getByRole("button", { name: "Create Token" }).click()
  await expect(page.getByRole("button", { name: "Revoke Bot" })).toBeVisible()
  const late = page.waitForResponse(async (r) => r.url().endsWith("/api/auth/tokens") && (await r.text()) === "[]")
  answerFirst()
  await late
  await page.waitForTimeout(100)
  await expect(page.getByRole("button", { name: "Revoke Bot" })).toBeVisible()
})

test("a refused name keeps what was typed, and a failed list can be retried", async ({ page, errors }) => {
  errors.expect(/status of (409|503)/)
  let broken = true
  await page.route("**/api/auth/tokens", (route) => route.request().method() === "POST"
    ? route.fulfill({ status: 409, json: { detail: "There's already a token with this name." } })
    : broken ? route.fulfill({ status: 503, json: { detail: "Isopod's login file is unreadable." } }) : route.fulfill({ json: [token("a1", "Bot")] }))
  await open(page)
  await expect(page.getByText("Isopod's login file is unreadable.")).toBeVisible()
  broken = false
  await page.getByRole("button", { name: "Retry" }).click()
  await expect(page.getByRole("button", { name: "Revoke Bot" })).toBeVisible()
  await expect(page.getByText("Isopod's login file is unreadable.")).toHaveCount(0)
  await page.getByLabel("Name", { exact: true }).fill("bot")
  await page.getByRole("button", { name: "Create Token" }).click()
  await expect(page.getByText("There's already a token with this name.")).toBeVisible()
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("bot")
  await expect(page.getByLabel("Name", { exact: true })).toBeFocused()
})
