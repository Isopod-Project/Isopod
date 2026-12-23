import { test, expect } from "./fixtures"
import type { Page } from "@playwright/test"

// Deleting a server says what goes with it, and it can be brought back for a while (#323)

const dialog = (page: Page) => page.getByRole("dialog")

async function askToDelete(page: Page) {
  await page.goto("/")
  await page.getByRole("main").getByText("Alpha Server").click()
  await page.getByRole("button", { name: "Delete", exact: true }).first().click()
}

/** Answers a delete of alpha and returns the address it was asked at. */
async function answerDelete(page: Page, answer: object) {
  const asked: string[] = []
  await page.route(/\/api\/instances\/alpha(\?.*)?$/, (route) => {
    if (route.request().method() !== "DELETE") return route.fallback()
    asked.push(new URL(route.request().url()).search)
    return route.fulfill(answer)
  })
  return asked
}

test.describe("Delete dialog", () => {
  for (const [backups, snapshots, text] of [
    [2, 1, "its world, files and 2 backups and 1 snapshot"],
    [1, 0, "its world, files and 1 backup."],
    [0, 0, "It has no backups"],
  ] as const) {
    test(`says what is deleted with ${backups} backups and ${snapshots} snapshots`, async ({ page }) => {
      await page.route("**/api/instances/alpha/backups", (route) =>
        route.fulfill({ json: { backups: [], snapshots: [], deleted_with_server: { backups, snapshots } } }))
      await askToDelete(page)
      await expect(dialog(page)).toContainText(text)
      await expect(dialog(page)).toContainText("You can restore it for 7 days")
    })
  }

  test("doesn't delete for good before the backups are counted", async ({ page }) => {
    let broken = true
    await page.route("**/api/instances/alpha/backups", (route) => broken
      ? route.fulfill({ json: { deleted_with_server: null } })
      : route.fulfill({ json: { deleted_with_server: { backups: 3, snapshots: 0 } } }))
    await askToDelete(page)
    await expect(dialog(page)).toContainText("its world, files and any backups")
    await expect(dialog(page).getByRole("button", { name: "Delete" })).toBeEnabled()
    await dialog(page).getByRole("checkbox").check()
    await expect(dialog(page).getByRole("button", { name: "Delete permanently" })).toBeDisabled()
    broken = false
    await dialog(page).getByRole("button", { name: "Try again" }).click()
    await expect(dialog(page)).toContainText("its world, files and 3 backups")
    await expect(dialog(page).getByRole("button", { name: "Delete permanently" })).toBeEnabled()
  })

  test("deletes for good only when that's chosen", async ({ page }) => {
    const asked = await answerDelete(page, { json: {} })
    await askToDelete(page)
    await dialog(page).getByRole("button", { name: "Delete" }).click()
    await expect(dialog(page)).toBeHidden()
    expect(asked).toEqual([""])

    await askToDelete(page)
    await dialog(page).getByRole("checkbox").check()
    await expect(dialog(page)).toContainText("It can't be undone.")
    await dialog(page).getByRole("button", { name: "Delete permanently" }).click()
    await expect(dialog(page)).toBeHidden()
    expect(asked).toEqual(["", "?permanent=true"])
  })

  test("can be read in the light theme", async ({ page }) => {
    await askToDelete(page)
    await page.evaluate(() => document.documentElement.setAttribute("data-theme", "light"))
    await dialog(page).getByRole("checkbox").check()
    await expect(dialog(page).getByRole("button", { name: "Delete permanently" })).toHaveCSS("color", "rgb(255, 255, 255)")
    await expect(dialog(page).getByText("It can't be undone.")).toHaveCSS("color", "rgb(163, 21, 21)")
  })

  test("Escape closes it without deleting", async ({ page }) => {
    const asked = await answerDelete(page, { json: {} })
    await askToDelete(page)
    await page.keyboard.press("Escape")
    await expect(dialog(page)).toBeHidden()
    expect(asked).toEqual([])
  })

  test("a partly failed delete says what is left", async ({ page, errors }) => {
    errors.expect(/500/, /some of its files are left/)
    await answerDelete(page, { status: 500, json: { detail: "The server is deleted, but some of its files are left. Couldn't remove level.dat (Operation not permitted)." } })
    await askToDelete(page)
    await dialog(page).getByRole("checkbox").check()
    await page.route("**/api/instances", (route) => route.fulfill({ json: [] }))
    await dialog(page).getByRole("button", { name: "Delete permanently" }).click()
    await expect(page.getByText(/^The server is deleted, but some of its files are left.*level.dat/)).toBeVisible()
    // The server is gone from the list behind the message
    await expect(page.getByText("Alpha Server")).toHaveCount(0)
  })
})

test.describe("Deleted Servers", () => {
  const now = Date.now() / 1000
  const server = (token: string, id: string, extra = {}) =>
    ({ token, id, name: id === "old-server" ? "Old Server" : id, deleted_at: now - 86400, removed_at: now + 6 * 86400, backups: 2, size: 3 * 1024 ** 3, error: null, restorable: true, ...extra })
  let servers: ReturnType<typeof server>[]

  async function open(page: Page) {
    await page.route("**/api/trash", (route) => route.fulfill({ json: { days: 7, servers } }))
    await page.goto("/")
    await page.getByRole("button", { name: /^Settings$/ }).click()
    await page.getByRole("button", { name: "Deleted Servers" }).click()
  }

  test("lists them, and restoring one brings it back", async ({ page }) => {
    servers = [server("a".repeat(16), "old-server")]
    await open(page)
    const row = page.getByRole("listitem").filter({ hasText: "Old Server" })
    await expect(row).toContainText("3.0 GB · 2 backups")
    await expect(row).toContainText("Removed in 6 days")
    await page.route("**/api/trash/*/restore", (route) => {
      servers = []
      return route.fulfill({ json: { id: "old-server", name: "Old Server", moved_ports: [[25565, 25566]] } })
    })
    const reloaded = page.waitForRequest("**/api/instances")
    await page.getByRole("button", { name: "Restore Old Server" }).click()
    await expect(page.getByRole("alertdialog")).toContainText("Old Server is back. Another server uses its port now, so it moved from 25565 to 25566.")
    await reloaded
    await expect(page.getByText("No deleted servers.")).toBeVisible()
  })

  test("removing asks first, and removes all of them", async ({ page }) => {
    servers = [server("a".repeat(16), "one"), server("b".repeat(16), "two")]
    await open(page)
    const removed: string[] = []
    await page.route(/\/api\/trash\/[ab]+$/, (route) => {
      removed.push(new URL(route.request().url()).pathname.slice(-1))
      servers = servers.slice(1)
      return route.fulfill({ json: {} })
    })
    await page.getByRole("button", { name: "Remove all" }).click()
    await expect(page.getByText("Remove all 2 deleted servers with all worlds and backups?")).toBeVisible()
    await page.getByRole("button", { name: "Cancel" }).last().click()
    expect(removed).toEqual([])
    await page.getByRole("button", { name: "Remove all" }).click()
    await page.getByRole("button", { name: "Remove", exact: true }).last().click()
    await expect(page.getByText("No deleted servers.")).toBeVisible()
    await expect(page.getByRole("status").getByText("Removed all 2 deleted servers.")).toBeVisible()
    expect(removed).toEqual(["a", "b"])
  })

  test("removing several names the ones that failed in a dialog", async ({ page, errors }) => {
    errors.expect(/status of 500/)
    servers = [server("a".repeat(16), "one"), server("b".repeat(16), "two")]
    await open(page)
    await page.route(/\/api\/trash\/[ab]+$/, (route) => route.request().url().includes("bbb")
      ? route.fulfill({ status: 500, json: { detail: "It's in use." } })
      : route.fulfill({ json: {} }))
    await page.getByRole("button", { name: "Remove all" }).click()
    const dialog = page.getByRole("alertdialog")
    await dialog.getByRole("button", { name: "Remove", exact: true }).click()
    await expect(dialog).toContainText("two: It's in use.")
    await expect(page.getByText(/^Removed all/)).toHaveCount(0)
  })

  test("keeps the name readable in a narrow window", async ({ page }) => {
    servers = [server("a".repeat(16), "old-server")]
    await open(page)
    await page.setViewportSize({ width: 390, height: 800 })
    // Both positions are only right once the window has finished opening
    await page.getByRole("dialog").evaluate(e => Promise.all(e.getAnimations({ subtree: true }).map(a => a.finished)))
    const name = await page.getByText("Old Server", { exact: true }).boundingBox()
    const restore = await page.getByRole("button", { name: "Restore Old Server" }).boundingBox()
    expect(name!.width).toBeGreaterThan(80)
    expect(restore!.y).toBeGreaterThan(name!.y + name!.height)
  })

  test("one that couldn't be removed says why and only offers to try again", async ({ page }) => {
    servers = [server("a".repeat(16), "stuck", { error: "Couldn't remove data/x (Operation not permitted).", restorable: false })]
    await open(page)
    const row = page.getByRole("listitem").filter({ hasText: "Stuck" })
    await expect(row).toContainText("Couldn't remove data/x")
    await expect(row.getByRole("button")).toHaveText(["Try again"])
  })

  test("one whose backups weren't moved back can be restored again", async ({ page }) => {
    servers = [server("a".repeat(16), "half", { error: "The server isn't deleted, but its backups weren't moved back yet." })]
    await open(page)
    const row = page.getByRole("listitem").filter({ hasText: "Half" })
    await expect(row).toContainText("weren't moved back yet")
    await expect(row.getByRole("button")).toHaveText(["Restore", "Remove"])
  })

  test("says so when the list can't be loaded", async ({ page, errors }) => {
    errors.expect(/Failed to load resource/)
    servers = []
    await open(page)
    await page.route("**/api/trash", (route) => route.abort())
    await page.getByRole("button", { name: "Account" }).click()
    await page.getByRole("button", { name: "Deleted Servers" }).click()
    await expect(page.getByRole("alert")).toContainText("Can't reach Isopod.")
  })
})
