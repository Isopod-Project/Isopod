import { test, expect, MOCK_INSTANCES } from "./fixtures"
import type { Page } from "@playwright/test"

const tile = (page: Page, name: string) => page.getByRole("main").getByRole("button", { name: new RegExp(`^${name}`) })
const bar = (page: Page) => page.getByRole("toolbar", { name: "Selected servers" })
const chosen = (page: Page) => page.getByTestId("tile-picked")
const panel = (page: Page) => page.getByRole("complementary")

test.describe("Several servers at once", () => {
  const NAMES = ["Alpha", "Bravo", "Charlie", "Delta"]
  let servers: typeof MOCK_INSTANCES
  let running: string[]
  let calls: string[]

  test.beforeEach(async ({ page }) => {
    calls = []
    running = ["alpha", "charlie"]
    // The dashboard shows the ones without a group first
    servers = NAMES.map((name, i) => ({ ...MOCK_INSTANCES[0], id: name.toLowerCase(), name, has_compose: true, group: i > 1 ? "Survival" : "No group" }))
    await page.route("**/api/instances", (route) => route.fulfill({ json: servers }))
    await page.route("**/api/groups", (route) => route.fulfill({ json: ["No group", "Survival"] }))
    await page.route("**/api/instances/*/status", (route) => {
      const id = new URL(route.request().url()).pathname.split("/")[3]
      return route.fulfill({ json: { instance_id: id, is_running: running.includes(id), is_ready: running.includes(id), containers: [], type: id === "bravo" ? "BEDROCK" : "PAPER" } })
    })
    for (const action of ["start", "stop", "restart", "group"]) {
      await page.route(`**/api/instances/*/${action}`, (route) => {
        const id = new URL(route.request().url()).pathname.split("/")[3]
        calls.push(`${action} ${id}${action === "group" ? ` ${route.request().postDataJSON().group}` : ""}`)
        return route.fulfill({ json: {} })
      })
    }
    await page.goto("/")
    await expect(tile(page, "Charlie")).toContainText("Online")
    await expect(tile(page, "Bravo")).toContainText("Offline")
  })

  test("clicks with Ctrl and Shift pick servers, a plain one opens a server as before", async ({ page, errors }) => {
    await tile(page, "Alpha").click()
    await expect(chosen(page)).toHaveCount(0)
    await tile(page, "Charlie").click({ modifiers: ["Shift"] })
    await expect(chosen(page)).toHaveCount(3)
    await expect(bar(page)).toContainText("3 servers selected")
    // Still the one that's open
    await expect(panel(page).getByText("Alpha").first()).toBeVisible()

    await tile(page, "Bravo").click({ modifiers: ["ControlOrMeta"] })
    await expect(bar(page)).toContainText("2 servers selected")
    await tile(page, "Alpha").click({ modifiers: ["ControlOrMeta"] })
    await expect(chosen(page)).toHaveCount(1)
    await expect(bar(page)).toHaveCount(0)

    await tile(page, "Delta").click()
    await expect(chosen(page)).toHaveCount(0)
    await expect(panel(page).getByText("Delta").first()).toBeVisible()

    await page.keyboard.press("ControlOrMeta+a")
    await expect(chosen(page)).toHaveCount(4)
    await page.keyboard.press("Escape")
    await expect(chosen(page)).toHaveCount(0)
    await page.keyboard.press("ControlOrMeta+a")
    const main = (await page.getByRole("main").boundingBox())!
    await page.mouse.click(main.x + main.width / 2, main.y + main.height - 100)
    await expect(chosen(page)).toHaveCount(0)
    expect(errors.problems).toEqual([])
  })

  test("servers in a collapsed group are left out", async ({ page }) => {
    await page.keyboard.press("ControlOrMeta+a")
    await page.getByRole("region", { name: "Survival" }).getByRole("button").first().click()
    await expect(bar(page)).toContainText("2 servers selected")
    await bar(page).getByRole("button", { name: "Stop" }).click()
    await expect.poll(() => calls).toEqual(["stop alpha"])
  })

  test("a batch skips what doesn't apply and says so", async ({ page }) => {
    await page.keyboard.press("ControlOrMeta+a")
    await bar(page).getByRole("button", { name: "Start", exact: true }).click()
    await expect(page.getByText("Started 2 servers. Skipped Alpha, Charlie: already running.")).toBeVisible()
    expect(calls.sort()).toEqual(["start bravo", "start delta"])
  })

  test("one that fails doesn't keep the others from it", async ({ page, errors }) => {
    errors.expect(/500/, /restart failed for alpha/)
    await page.route("**/api/instances/alpha/restart", (route) => route.fulfill({ status: 500, json: { detail: "Docker is busy" } }))
    await page.route("**/api/instances/charlie/restart", (route) => route.fulfill({ json: { warning: "No backup was made." } }))
    await page.keyboard.press("ControlOrMeta+a")
    await bar(page).getByRole("button", { name: "Restart", exact: true }).click()
    const message = page.getByRole("alertdialog")
    await expect(message).toContainText("Restarted 1 server. Skipped Bravo, Delta: not running.")
    await expect(message).toContainText("Alpha: Docker is busy")
    await expect(message).toContainText("Charlie: No backup was made.")
  })

  test("a server that was stopped before its turn isn't restarted", async ({ page }) => {
    running = ["alpha", "bravo", "charlie", "delta"]
    await page.reload()
    await expect(tile(page, "Delta")).toContainText("Online")
    const waiting: (() => void)[] = []
    await page.route("**/api/instances/*/restart", async (route) => {
      calls.push(`restart ${new URL(route.request().url()).pathname.split("/")[3]}`)
      await new Promise<void>((go) => waiting.push(go))
      await route.fulfill({ json: {} })
    })
    await page.keyboard.press("ControlOrMeta+a")
    await bar(page).getByRole("button", { name: "Restart", exact: true }).click()
    await expect.poll(() => waiting.length).toBe(3)
    await tile(page, "Delta").click()
    running = ["alpha", "bravo", "charlie"]
    await panel(page).getByRole("button", { name: "Stop", exact: true }).click()
    await expect.poll(() => calls).toContain("stop delta")
    waiting.forEach((go) => go())
    await expect(page.getByText("Restarted 3 servers. Skipped Delta: not running.")).toBeVisible()
    expect(calls).not.toContain("restart delta")
  })

  test("a server that someone else stopped isn't restarted", async ({ page }) => {
    await page.keyboard.press("ControlOrMeta+a")
    // The page still shows it as online
    running = ["alpha"]
    await bar(page).getByRole("button", { name: "Restart", exact: true }).click()
    await expect(page.getByText("Restarted 1 server. Skipped Bravo, Charlie, Delta: not running.")).toBeVisible()
    expect(calls).toEqual(["restart alpha"])
  })

  test("a server that's gone isn't picked any more when another gets its name", async ({ page }) => {
    await tile(page, "Alpha").click({ modifiers: ["ControlOrMeta"] })
    await expect(chosen(page)).toHaveCount(1)
    const all = servers
    servers = all.slice(1)
    await page.getByRole("button", { name: "Refresh" }).click()
    await expect(tile(page, "Alpha")).toHaveCount(0)
    servers = all
    await page.getByRole("button", { name: "Refresh" }).click()
    await expect(tile(page, "Alpha")).toBeVisible()
    await expect(chosen(page)).toHaveCount(0)
  })

  test("the menu of a picked server is for all of them, and moves them", async ({ page }) => {
    await tile(page, "Alpha").click({ modifiers: ["ControlOrMeta"] })
    await tile(page, "Charlie").click({ modifiers: ["ControlOrMeta"] })
    await tile(page, "Alpha").click({ button: "right" })
    const menu = page.getByRole("menu", { name: "Actions for 2 servers" })
    await expect(menu.getByRole("menuitem")).toHaveText(["Start", "Stop", "Restart", "Move to Group...", "Delete..."])
    await menu.getByRole("menuitem", { name: "Move to Group..." }).click()
    await page.locator("#dialog-select").selectOption("Survival")
    await page.getByRole("button", { name: "OK" }).click()
    await expect(page.getByText("Moved 1 server. Skipped Charlie: already there.")).toBeVisible()
    expect(calls).toEqual(["group alpha Survival"])
    // Another server's menu is its own, also with this one still open
    await tile(page, "Alpha").click({ button: "right" })
    await expect(menu).toBeVisible()
    await tile(page, "Delta").click({ button: "right" })
    await expect(menu).toHaveCount(0)
    await expect(page.getByRole("menu", { name: "Actions for Delta" })).toBeVisible()
  })

  test("servers can be picked from their menus, without a mouse", async ({ page }) => {
    for (const name of ["Alpha", "Bravo"]) {
      await page.getByRole("button", { name: `Actions for ${name}`, exact: true }).press("Enter")
      await page.getByRole("menuitem", { name: "Select", exact: true }).press("Enter")
    }
    await expect(bar(page)).toContainText("2 servers selected")
  })

  test("deleting asks once and names them", async ({ page }) => {
    const deleted: string[] = []
    await page.route(/\/api\/instances\/(alpha|bravo)$/, (route) => {
      expect(route.request().method()).toBe("DELETE")
      const id = route.request().url().split("/").pop()!
      deleted.push(id)
      servers = servers.filter((s) => s.id !== id)
      return route.fulfill({ json: {} })
    })
    await tile(page, "Alpha").click()
    await tile(page, "Bravo").click({ modifiers: ["Shift"] })
    await bar(page).getByRole("button", { name: "Delete..." }).click()
    const question = page.getByRole("alertdialog", { name: "Delete 2 Servers?" })
    await expect(question).toContainText("• Alpha\n• Bravo")
    await question.getByRole("button", { name: "Cancel" }).click()
    expect(deleted).toEqual([])
    await bar(page).getByRole("button", { name: "Delete..." }).click()
    await question.getByRole("button", { name: "Delete 2 servers" }).click()
    await expect(page.getByText("Deleted 2 servers.")).toBeVisible()
    await expect(tile(page, "Alpha")).toHaveCount(0)
    await expect(tile(page, "Charlie")).toBeVisible()
    expect(deleted.sort()).toEqual(["alpha", "bravo"])
  })
})
