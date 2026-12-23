import { test, expect, MOCK_SETTINGS } from "./fixtures"
import type { Page } from "@playwright/test"

// Which theme is remembered for the login page, and what happens when it can't be (#336)
const html = (page: Page) => page.locator("html")

/** A theme that's saved in Isopod but the settings take a moment to load */
async function saved(page: Page, theme: string, delay = 0) {
  await page.route("**/api/settings", async (route) => {
    if (delay) await new Promise((done) => setTimeout(done, delay))
    await route.fulfill({ json: { ...MOCK_SETTINGS, theme } }).catch(() => {})
  })
}

test("the dashboard works in a browser that blocks storage", async ({ page }) => {
  await page.addInitScript(() => Object.defineProperty(window, "localStorage", { get() { throw new DOMException("Blocked", "SecurityError") } }))
  await saved(page, "Light")
  await page.goto("/")
  await expect(page.getByRole("main").getByText("Alpha Server")).toBeVisible()
  await expect(html(page)).toHaveAttribute("data-theme", "light")
})

test("trying out a theme isn't remembered until it's saved", async ({ page }) => {
  await page.goto("/")
  await page.getByRole("button", { name: "Settings", exact: true }).click()
  await page.getByRole("button", { name: "Appearance", exact: true }).click()
  await page.getByRole("button", { name: "Light Mode" }).click()
  await expect(html(page)).toHaveAttribute("data-theme", "light")
  expect(await page.evaluate(() => localStorage.getItem("isopod_theme"))).toBe("Dark")
})

test("the theme stays the same when logging in again", async ({ page, errors }) => {
  errors.expect(/status of 401/)
  await saved(page, "Light")
  await page.goto("/")
  await expect(html(page)).toHaveAttribute("data-theme", "light")

  // The session ends, and after the next login the settings are slow
  await page.route("**/api/instances", (route) => route.fulfill({ status: 401, json: { detail: "Not logged in." } }))
  await page.evaluate(() => fetch("/api/instances"))
  await expect(page.getByRole("heading", { name: "Log in to Isopod" })).toBeVisible()
  await page.unroute("**/api/instances")
  await saved(page, "Light", 1500)
  await page.evaluate(() => {
    const seen: string[] = ((window as unknown as { seen: string[] }).seen = [])
    new MutationObserver(() => seen.push(document.documentElement.dataset.theme!)).observe(document.documentElement, { attributeFilter: ["data-theme"] })
  })
  await page.route("**/api/auth/login", (route) => route.fulfill({ json: { username: "admin" } }))
  await page.getByLabel("Username").fill("admin")
  await page.getByLabel("Password", { exact: true }).fill("correct horse")
  await page.getByRole("button", { name: "Log in" }).click()
  await expect(page.getByRole("main").getByText("Alpha Server")).toBeVisible()
  await expect(html(page)).toHaveAttribute("data-theme", "light")
  expect(await page.evaluate(() => (window as unknown as { seen: string[] }).seen)).not.toContain("dark")
})

test("an open login page takes over a theme saved in another tab", async ({ page, context }) => {
  await page.route("**/api/auth/status", (route) => route.fulfill({ json: { setup_required: false, authenticated: false, username: null } }))
  await page.goto("/")
  await expect(page.getByRole("heading", { name: "Log in to Isopod" })).toBeVisible()
  await expect(html(page)).toHaveAttribute("data-theme", "dark")
  const other = await context.newPage()
  await other.route("**/api/**", (route) => route.fulfill({ json: {} }))
  await other.goto(page.url())
  await other.evaluate(() => localStorage.setItem("isopod_theme", "Light"))
  await expect(html(page)).toHaveAttribute("data-theme", "light")
})
