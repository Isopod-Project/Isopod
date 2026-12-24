import type { Page } from "@playwright/test"
import { test, expect } from "./fixtures"

// Discord notifications, for all servers and for one (#55)

const URL_TYPED = "https://discord.com/api/webhooks/123456789012345678/secret-secret-secret"
const EMPTY = { mode: "inherit", name: "", avatar_url: "", events: ["starting", "online", "offline", "crashed"], show_address: true, show_log: true, webhook: null as string | null, last: null as { time: number; error: string | null } | null }

test.beforeEach(({ errors }) => errors.expect(/status of (400|502)/))

/** Like the backend: keeps the settings without ever giving back the URL. */
async function mockDiscord(page: Page, saved: Partial<typeof EMPTY> = {}, own: Partial<typeof EMPTY> = {}) {
  const server = { shared: { ...EMPTY, ...saved }, own: { ...EMPTY, ...own }, refuse: "", sent: [] as { what: string; body: Record<string, unknown> | null }[] }
  await page.route(/\/api\/(settings|instances\/alpha)\/discord(\/test)?$/, (route) => {
    const { pathname } = new URL(route.request().url())
    const key = pathname.startsWith("/api/settings") ? "shared" : "own"
    const method = route.request().method()
    const body = route.request().postDataJSON()
    if (method !== "GET") {
      server.sent.push({ what: `${method} ${pathname}`, body })
      if (server.refuse) return route.fulfill({ status: 400, json: { detail: server.refuse } })
      if (pathname.endsWith("/test")) return route.fulfill({ json: { message: "Sent" } })
      if (method === "DELETE") server[key] = { ...EMPTY }
      else server[key] = { ...server[key], ...body, url: undefined, webhook: body.url ? "123456789012345678" : server[key].webhook }
    }
    return route.fulfill({ json: { ...server[key], shared: !!server.shared.webhook } })
  })
  return server
}

async function openSettings(page: Page) {
  await page.goto("/")
  await page.getByRole("button", { name: "Settings", exact: true }).first().click()
  await page.getByTestId("settings-tabs").getByRole("button", { name: "Notifications" }).click()
}

async function openServer(page: Page) {
  await page.goto("/")
  await page.getByText("Alpha Server").first().click()
  await page.getByRole("button", { name: "Edit" }).first().click()
  await page.getByRole("dialog").getByRole("button", { name: "Notifications", exact: true }).click()
}

test("a webhook for all servers is tested, saved and removed", async ({ page }) => {
  const server = await mockDiscord(page)
  await openSettings(page)
  await expect(page.getByRole("button", { name: "Send Test Notification" })).toBeDisabled()
  await page.getByLabel("Webhook URL").fill(URL_TYPED)
  await page.getByRole("checkbox", { name: /^Starting/ }).uncheck()
  await page.getByRole("checkbox", { name: /^Show the server's address/ }).uncheck()
  await page.getByLabel("Bot name (optional)").fill("Mine Bot")
  await page.getByRole("button", { name: "Send Test Notification" }).click()
  await expect(page.getByText("Sent. Look in the Discord channel.")).toBeVisible()
  await page.getByRole("dialog").getByRole("button", { name: "Save Notifications" }).click()
  await expect(page.getByText("Saved.", { exact: true })).toBeVisible()
  const body = { mode: "own", url: URL_TYPED, name: "Mine Bot", avatar_url: "", events: ["online", "offline", "crashed"], show_address: false, show_log: true }
  expect(server.sent).toEqual([{ what: "POST /api/settings/discord/test", body }, { what: "PUT /api/settings/discord", body }])

  // The box is empty again, and saving something else keeps the webhook
  await expect(page.getByLabel("Replace the webhook URL")).toHaveValue("")
  await expect(page.getByText("Webhook 123456789012345678 is in use.")).toBeVisible()
  await page.getByRole("button", { name: "Remove Webhook" }).click()
  await page.getByRole("alertdialog").getByRole("button", { name: "Remove" }).click()
  await expect(page.getByText("Webhook removed.")).toBeVisible()
  await expect(page.getByLabel("Webhook URL")).toBeVisible()
})

test("a mistake is shown and what was typed stays", async ({ page }) => {
  const server = await mockDiscord(page)
  server.refuse = "That isn't a Discord webhook URL."
  await openSettings(page)
  await page.getByLabel("Webhook URL").fill("https://example.com")
  await page.getByRole("dialog").getByRole("button", { name: "Save Notifications" }).click()
  await expect(page.getByRole("alert")).toHaveText("That isn't a Discord webhook URL.")
  await expect(page.getByLabel("Webhook URL")).toHaveValue("https://example.com")
})

test("a server uses the shared settings, its own, or none", async ({ page }) => {
  const server = await mockDiscord(page, { webhook: "999999" })
  await openServer(page)
  await expect(page.getByText("There is a webhook for all servers.")).toBeVisible()
  await expect(page.getByLabel("Webhook URL")).toHaveCount(0)
  const save = page.getByRole("dialog").getByRole("button", { name: "Save Notifications" })
  await page.getByLabel("Send nothing about this server").check()
  await save.click()
  await expect(page.getByText("Saved.", { exact: true })).toBeVisible()
  await page.getByLabel("Use another webhook for this server").check()
  await page.getByLabel("Webhook URL").fill(URL_TYPED)
  await save.click()
  await expect(page.getByText("Webhook 123456789012345678 is in use.")).toBeVisible()
  expect(server.sent.map((s) => s.body?.mode)).toEqual(["off", "own"])
})

test("the way to the shared settings and back", async ({ page }) => {
  await mockDiscord(page)
  await openServer(page)
  await expect(page.getByText("There is no webhook for all servers yet, so nothing is sent.")).toBeVisible()
  await page.getByRole("button", { name: "Open the settings for all servers" }).click()
  await page.getByLabel("Webhook URL").fill(URL_TYPED)
  await page.getByRole("dialog").last().getByRole("button", { name: "Save Notifications" }).click()
  await expect(page.getByText("Webhook 123456789012345678 is in use.")).toBeVisible()
  await page.keyboard.press("Escape")
  await expect(page.getByText("There is a webhook for all servers.")).toBeVisible()
})

test("a message that wasn't delivered is reported", async ({ page }) => {
  await mockDiscord(page, { webhook: "999999", last: { time: 1790000000, error: "Discord doesn't know this webhook any more." } })
  await openSettings(page)
  await expect(page.getByText(/wasn't delivered: Discord doesn't know this webhook any more\./)).toBeVisible()
})
