import { test, expect, MOCK_INSTANCES } from "./fixtures"
import type { Page } from "@playwright/test"

// One way to say that something worked, and buttons that say what they do (#107)
const toast = (page: Page) => page.getByRole("status").filter({ has: page.getByRole("button", { name: "Dismiss message" }) })
const dialog = (page: Page) => page.getByRole("alertdialog")
const CONFIG = { image: "itzg/minecraft-server", environment: { TYPE: "PAPER", VERSION: "1.21.1", MOTD: "Hi" } }

test.beforeEach(async ({ page }) => {
  await page.route("**/api/instances", (route) => route.fulfill({ json: MOCK_INSTANCES.map((inst) => ({ ...inst, has_compose: true })) }))
  await page.route("**/api/instances/*/status", (route) => route.fulfill({ json: { instance_id: "alpha", is_running: true, is_ready: true, containers: [], type: "PAPER" } }))
  await page.route("**/api/instances/alpha/config", (route) => route.fulfill({ json: route.request().method() === "PUT" ? {} : CONFIG }))
  await page.goto("/")
  await page.getByRole("main").getByText("Alpha Server").click()
})

test("saving Settings says so without a dialog, and the message can be closed", async ({ page }) => {
  await page.route("**/api/settings", (route) => route.request().method() === "PUT" ? route.fulfill({ json: {} }) : route.fallback())
  await page.locator("header").getByRole("button", { name: "Settings" }).click()
  await page.getByLabel("LAN Address").fill("192.168.1.5")
  await page.getByRole("button", { name: "Save Settings" }).click()
  await expect(toast(page)).toContainText("Settings saved.")
  await expect(dialog(page)).toHaveCount(0)
  // The window's own buttons stay free
  const message = (await toast(page).locator("div").boundingBox())!
  const save = (await page.getByRole("button", { name: "Save Settings" }).boundingBox())!
  expect(message.y + message.height).toBeLessThan(save.y)
  await page.getByRole("button", { name: "Dismiss message" }).click()
  await expect(toast(page)).toHaveCount(0)
})

test("a message goes away by itself", async ({ page }) => {
  await page.clock.install()
  await page.route("**/api/settings", (route) => route.request().method() === "PUT" ? route.fulfill({ json: {} }) : route.fallback())
  await page.locator("header").getByRole("button", { name: "Settings" }).click()
  await page.getByLabel("LAN Address").fill("192.168.1.5")
  await page.getByRole("button", { name: "Save Settings" }).click()
  await page.clock.runFor(300)
  await expect(toast(page)).toBeVisible()
  await page.clock.runFor(6000)
  await expect(toast(page)).toHaveCount(0)
})

test("a dangerous question has a red button with its action, and Enter doesn't press it", async ({ page }) => {
  let kills = 0
  await page.route("**/api/instances/alpha/kill", (route) => { kills++; return route.fulfill({ json: {} }) })
  const kill = page.locator("aside").getByRole("button", { name: "Force Kill" })
  await kill.click()
  const button = dialog(page).getByRole("button", { name: "Force kill" })
  await expect(button).toHaveClass(/bg-danger-solid/)
  await expect(dialog(page).getByRole("button", { name: "Cancel" })).toBeFocused()
  await page.keyboard.press("Enter")
  await expect(dialog(page)).toHaveCount(0)
  expect(kills).toBe(0)

  await kill.click()
  await button.click()
  await expect.poll(() => kills).toBe(1)
})

test("a failure is still a dialog", async ({ page, errors }) => {
  errors.expect(/status of 500/, /Error: No/)
  await page.route("**/api/instances/alpha/kill", (route) => route.fulfill({ status: 500, json: { detail: "No" } }))
  await page.locator("aside").getByRole("button", { name: "Force Kill" }).click()
  await dialog(page).getByRole("button", { name: "Force kill" }).click()
  await expect(dialog(page)).toContainText("Force Kill Failed")
  await expect(dialog(page).locator("svg")).toHaveClass(/text-danger/)
  await expect(toast(page)).toHaveCount(0)
})

test("a message about another server than the one that's open names it", async ({ page }) => {
  let answer = () => {}
  const saved = new Promise<void>((resolve) => { answer = resolve })
  await page.route("**/api/instances/alpha/backups", async (route) => {
    if (route.request().method() === "POST") { await saved; return route.fulfill({ json: {} }) }
    return route.fulfill({ json: { worlds: ["world"], backups: [], settings: {}, deleted_with_server: { backups: 0, snapshots: 0 } } })
  })
  await page.locator("aside").getByRole("button", { name: "Edit" }).click()
  await page.getByRole("button", { name: "Backups", exact: true }).click()
  await page.getByRole("button", { name: /Back ?up now/i }).click()
  await page.keyboard.press("Escape")
  await page.getByRole("main").getByText("Beta Server").click()
  answer()
  await expect(toast(page)).toContainText("Alpha Server: Backup created.")
})

test("deleting a server offers to export it first", async ({ page }) => {
  await page.locator("aside").getByRole("button", { name: "Delete", exact: true }).click()
  const question = page.getByRole("dialog", { name: "Delete Alpha Server?" })
  await question.getByRole("button", { name: "Export first" }).click()
  await expect(question).toHaveCount(0)
  await expect(page.getByRole("heading", { name: "Export Instance" })).toBeVisible()
})
