import AxeBuilder from "@axe-core/playwright"
import type { Page } from "@playwright/test"
import { test, expect, consoleStream, routeServerProperties, MOCK_INSTANCES, MOCK_SETTINGS } from "./fixtures"

// Text on the main screens can be read in both themes (#329): 4.5:1, or 3:1 if it's large (WCAG AA)

const LINES = ["[12:00:00 INFO]: Done (7.5s)! For help, type \"help\"", "[12:00:01 WARN]: Can't keep up!", "[12:00:02 ERROR]: Exception in tick",
  "[12:00:03 INFO]: Alex joined the game", "[12:00:04 INFO]: <Alex> hello", "[12:00:05 INFO]: Alex left the game"].join("\n")
const mod = (name: string, more = {}) => ({ filename: `${name}.jar`, id: name.toLowerCase(), name, version: "1.0", enabled: true, size: 1024,
  modified: 0, modified_str: "2026-10-01", source: "file", summary: "Makes things faster", ...more })

/** Fading in would be measured halfway */
const stopFading = (page: Page) =>
  page.addStyleTag({ content: "*, *::before, *::after { animation-duration: 0s !important; animation-delay: 0s !important; transition: none !important }" })

async function open(page: Page, theme: string) {
  await page.route("**/api/instances", (route) => route.fulfill({ json: MOCK_INSTANCES.map((inst) => ({ ...inst, has_compose: true })) }))
  await page.route("**/api/instances/*/status", (route) => route.fulfill({ json: route.request().url().includes("/alpha/")
    ? { instance_id: "alpha", is_running: true, is_ready: true, containers: [], version: "1.20.4", loader: "PAPER", port: 25565, uptime: "2 hours" }
    : { instance_id: "beta", is_running: false, is_ready: false, containers: [], version: "1.21.1", loader: "FABRIC", crashed: true } }))
  await page.route("**/api/meta/versions", (route) => route.fulfill({ json: { versions: [{ id: "1.21.1", type: "release" }, { id: "24w01a", type: "snapshot" }, { id: "1.20.4", type: "release" }] } }))
  await page.route("**/api/instances/*/config", (route) => route.fulfill({ json: { image: "itzg/minecraft-server", port: 25565, environment: {
    TYPE: "PAPER", VERSION: "1.20.4", MOTD: "Hello", RESOURCE_PACKS_MODRINTH: "faithful" } } }))
  await page.route("**/api/instances/*/mods", (route) => route.fulfill({ json: [mod("Lithium"), mod("Sodium", { enabled: false }), mod("Chunky", { source: "pending", modified_str: "Installing..." })] }))
  await page.route("**/api/mods/search/**", (route) => route.fulfill({ json: [
    { id: "x", name: "Example", provider: "modrinth", summary: "What it does", description: "What it does", author: "someone", downloads: 1200, icon_url: "" }] }))
  await page.route("**/api/mods/metadata**", (route) => route.fulfill({ json: [{ id: "faithful", name: "Faithful", provider: "modrinth" }] }))
  await page.route("**/api/instances/*/users", (route) => route.fulfill({ json: [
    { name: "Alex", uuid: "", level: 4, is_op: true, whitelisted: true, active: true }, { name: "Steve", uuid: "", level: 0, is_op: false, whitelisted: false, active: false }] }))
  await page.route("**/api/instances/*/files**", (route) => route.fulfill({ json: { path: ".", items: [
    { name: "world", is_dir: true, size: 0, modified: 0 }, { name: "server.properties", is_dir: false, size: 900, modified: 0, ext: ".properties" }] } }))
  await page.route("**/api/instances/*/backups", (route) => route.fulfill({ json: { settings: { interval_hours: 24, keep: 5 }, worlds: ["world"], deleted_with_server: { backups: 1, snapshots: 1 },
    backups: [{ name: "backup-1.zip", size: 1000, created: 1700000000 }], snapshots: [{ name: "snapshot-1", size: 1000, created: 1700000000, reason: "Before a change" }] } }))
  await page.route("**/api/instances/*/console/stream", (route) => route.fulfill(consoleStream("alpha", "running", LINES)))
  await routeServerProperties(page)
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.route("**/api/settings", (route) => route.fulfill({ json: route.request().method() === "GET" ? { ...MOCK_SETTINGS, theme } : {} }))
  await page.goto("/")
  await expect(page.locator("html")).toHaveAttribute("data-theme", theme.toLowerCase())
  await stopFading(page)
  await expect(page.getByRole("main").getByText("Alpha Server")).toBeVisible()
}

// Covered by an open window, which is checked when that's closed, partly scrolled out of view, or a single character
const UNDERSTOOD = ["bgOverlap", "elmPartiallyObscuring", "elmPartiallyObscured", "shortTextContent"]

/** What can't be read on the page as it is now, as "3.1 of 4.5: #777 on #333, <span>…" */
async function unreadable(page: Page, screen: string) {
  const { violations, incomplete } = await new AxeBuilder({ page }).withRules(["color-contrast"]).analyze()
  // What axe can't tell counts as unreadable, such as text on a picture
  const unknown = incomplete.flatMap((v) => v.nodes).filter((node) => !UNDERSTOOD.includes(node.any[0].data?.messageKey))
  return [...violations.flatMap((v) => v.nodes), ...unknown].map((node) => {
    const { contrastRatio, expectedContrastRatio, fgColor, bgColor, messageKey } = node.any[0].data
    return messageKey ? `${screen}: ${messageKey}, ${node.html.slice(0, 260)}` : `${screen}: ${contrastRatio} of ${expectedContrastRatio}: ${fgColor} on ${bgColor}, ${node.html.replace(/\s+/g, " ").slice(0, 260)}`
  })
}

const button = (page: Page, name: string | RegExp) => page.getByRole("button", { name, exact: true }).first()
// The side panel has a button with that name too
const filesTab = (page: Page) => page.getByRole("button", { name: "Files", exact: true }).last()

for (const theme of ["Dark", "Light"]) {
  test.describe(`${theme} theme`, () => {
    test.beforeEach(({ page }) => open(page, theme))

    test("dashboard, side panel and dialogs", async ({ page }) => {
      const found = await unreadable(page, "dashboard")
      await page.getByRole("main").getByText("Beta Server").click()
      found.push(...await unreadable(page, "crashed server"))
      await page.getByRole("main").getByText("Alpha Server").click()
      await expect(page.locator("aside").getByRole("button", { name: "Stop" })).toBeVisible()
      found.push(...await unreadable(page, "running server"))
      await page.getByRole("main").getByText("Alpha Server").click({ button: "right" })
      found.push(...await unreadable(page, "right-click menu"))
      await page.keyboard.press("Escape")
      for (const name of ["Delete", "Export"]) {
        await page.locator("aside").getByRole("button", { name }).click()
        await expect(page.getByRole("heading", { name: new RegExp(name) })).toBeVisible()
        found.push(...await unreadable(page, name))
        await page.keyboard.press("Escape")
      }
      expect(found).toEqual([])
    })

    test("Edit", async ({ page }) => {
      await page.getByRole("main").getByText("Alpha Server").click()
      await page.locator("aside").getByRole("button", { name: "Edit" }).click()
      const found: string[] = []
      for (const name of ["Versions", "Loaders", "Files", "World", "Server Settings", "Backups", "Plugins", "Resource Packs", "Configuration", "User Management", "Notes", "Console"]) {
        await (name === "Files" ? filesTab(page) : button(page, name)).click()
        await expect(page.getByText(/^Loading/)).toHaveCount(0)
        found.push(...await unreadable(page, name))
      }
      await button(page, "Plugins").click()
      await page.getByRole("button", { name: "Download Plugins" }).first().click()
      await expect(page.getByText("What it does").first()).toBeVisible()
      found.push(...await unreadable(page, "mod search"))
      await button(page, "Versions").click()
      await page.getByPlaceholder("latest", { exact: true }).fill("1.21")
      await expect(page.getByText("Unsaved Changes")).toBeVisible()
      found.push(...await unreadable(page, "unsaved changes"))
      await page.keyboard.press("Escape")
      await expect(button(page, "Discard")).toBeVisible()
      found.push(...await unreadable(page, "question"))
      expect(found).toEqual([])
    })

    test("Settings and Add Instance", async ({ page }) => {
      const found: string[] = []
      await button(page, "Settings").click()
      const tabs = await page.getByTestId("settings-tabs").getByRole("button").allInnerTexts()
      expect(tabs.length).toBeGreaterThan(4)
      for (const name of tabs) {
        await page.getByTestId("settings-tabs").getByRole("button", { name }).click()
        await expect(page.getByText(/^Loading/)).toHaveCount(0)
        found.push(...await unreadable(page, `Settings > ${name}`))
      }
      await page.keyboard.press("Escape")
      await button(page, "Add Instance").click()
      found.push(...await unreadable(page, "Add Instance"))
      await page.getByPlaceholder("e.g. My Modded World").fill("New")
      await button(page, /Next/).click()
      found.push(...await unreadable(page, "Add Instance, step 2"))
      expect(found).toEqual([])
    })

    test("login and setup", async ({ page }) => {
      const found: string[] = []
      for (const setup_required of [false, true]) {
        await page.route("**/api/auth/status", (route) => route.fulfill({ json: { setup_required, authenticated: false, username: null } }))
        await page.reload()
        await page.evaluate((t) => document.documentElement.setAttribute("data-theme", t), theme.toLowerCase())
        await expect(page.locator("input[type=password]").first()).toBeVisible()
        found.push(...await unreadable(page, setup_required ? "setup" : "login"))
      }
      expect(found).toEqual([])
    })

    test("console search, hovered buttons and the message after an update", async ({ page }) => {
      await page.evaluate(() => localStorage.setItem("isopod_just_updated", "1"))
      await page.reload()
      await stopFading(page)
      await expect(page.getByText("Isopod was updated to the latest version.")).toBeVisible()
      const found = await unreadable(page, "updated")
      await page.getByRole("main").getByText("Alpha Server").click()
      const aside = page.locator("aside").last()
      for (const name of ["Stop", "Restart", "Edit", "Delete"]) {
        await aside.getByRole("button", { name }).first().hover()
        found.push(...await unreadable(page, `hovered ${name}`))
      }
      await aside.getByRole("button", { name: "Edit" }).click()
      await filesTab(page).click()
      const file = page.locator("div.grid.grid-cols-12").filter({ hasText: "server.properties" })
      await file.click()
      await file.getByText("VIEW").hover()
      found.push(...await unreadable(page, "hovered VIEW of a selected file"))
      await button(page, "Console").click()
      await page.getByPlaceholder(/search/i).last().fill("alex")
      await expect(page.locator("mark")).toHaveCount(3)
      found.push(...await unreadable(page, "console search"))
      expect(found).toEqual([])
    })

    test("Console view", async ({ page }) => {
      await button(page, "Settings").click()
      await page.getByRole("radio", { name: /^Console view/ }).check()
      await button(page, "Save Settings").click()
      await page.keyboard.press("Escape")
      await page.getByRole("main").getByText("Alpha Server").click()
      const view = page.getByTestId("console-view")
      await expect(view.getByTestId("console-output")).toContainText("joined the game")
      const found = await unreadable(page, "Console view")
      expect(found).toEqual([])
    })
  })
}
