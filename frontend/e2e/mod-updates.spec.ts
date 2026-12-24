import { test, expect } from "./fixtures"
import type { Page } from "@playwright/test"

const mod = (name: string, more = {}) => ({
  filename: `${name.toLowerCase()}-1.0.jar`, id: name.toLowerCase(), name, version: "1.0", enabled: true, size: 1024, modified: 0, modified_str: "2026-10-01", source: "file", ...more,
})
const update = (name: string, more = {}) => ({
  filename: `${name.toLowerCase()}-1.0.jar`, name, provider: "modrinth", icon_url: null, enabled: true, current: "1.0", latest: "1.1", version_type: "release",
  date: "2026-10-01T00:00:00Z", changelog: `- **Faster** ${name}`, url: `https://modrinth.com/mod/${name.toLowerCase()}/version/x`, pinned: false,
  needs: [], newer: [], needs_later: [], turned_off: [], dropped: [], conflicts: [], blocked: null, ...more,
})
const finished = { running: false, step: "install", done: 2, total: 2, name: null, updated: [], added: [], failed: [], settings: { pins: {}, added: {} }, error: null }

test.describe("Updating mods", () => {
  let check: { id: string; mc_version: string; checked: number; updates: object[]; skipped: object[] }
  let applied: { check_id: string; filenames: string[] }[]
  let jobs: object[] // What each question about the update is answered with; the last one stays
  let shown: { check: object | null; job: object | null }

  test.beforeEach(async ({ page }) => {
    applied = []
    jobs = []
    shown = { check: null, job: null }
    check = {
      id: "c1", mc_version: "1.21.1", checked: 3, skipped: [{ filename: "mine.jar", name: "Mine", reason: "Modrinth doesn't have this file." }],
      updates: [update("Lithium"), update("Farm", { needs: [{ name: "Lib", version: "2.0", url: null }], version_type: "beta", newer: [{ name: "Base", version: "3.0", installed: "2.0", can_update: true }] }), update("Rival", { conflicts: ["Lithium"] }), update("Stuck", { blocked: "It needs X, which has no file for this server." })],
    }
    await page.route("**/api/instances/*/mods", (route) => route.fulfill({ json: [mod("Lithium"), mod("Farm"), mod("Rival"), mod("Stuck"), mod("Mine")] }))
    await page.route("**/api/instances/*/mods/sync", (route) => route.fulfill({ json: { downloaded: [], failed: [], reasons: {} } }))
    await page.route("**/api/instances/*/mods/updates/check", (route) => {
      shown = { check, job: null }
      return route.fulfill({ json: check })
    })
    await page.route("**/api/instances/*/mods/updates/apply", (route) => {
      applied.push(route.request().postDataJSON())
      return route.fulfill({ status: 202, json: { ...finished, running: true, step: "download", done: 0, name: "Lithium" } })
    })
    await page.route("**/api/instances/*/mods/updates", (route) => {
      const job = jobs.length > 1 ? jobs.shift() : jobs[0]
      return route.fulfill({ json: { ...shown, job: job ?? shown.job } })
    })
  })

  const openMods = async (page: Page) => {
    await page.goto("/")
    await page.getByText("Alpha Server").first().click()
    await page.getByRole("button", { name: "Edit" }).first().click()
    await page.getByRole("button", { name: "Mods", exact: true }).click()
    await expect(page.getByRole("row", { name: /Lithium/ })).toBeVisible()
  }
  const openUpdates = async (page: Page) => {
    await openMods(page)
    await page.getByRole("button", { name: "Check for Updates" }).click()
    const dialog = page.getByRole("dialog", { name: "Mod Updates" })
    await expect(dialog).toBeVisible()
    return dialog
  }

  test("shows what's new and what comes with it before anything is updated", async ({ page, errors }) => {
    const dialog = await openUpdates(page)
    await expect(dialog.getByRole("checkbox", { name: "Update Lithium" })).toBeChecked()
    await expect(dialog.getByText("Also installs Lib 2.0, which it now needs.")).toBeVisible()
    await expect(dialog.getByText("beta", { exact: true })).toBeVisible()
    await expect(dialog.getByText("Made for Base 3.0, and you have 2.0. Update Base too.")).toBeVisible()
    // One that may break something has to be picked, and one that can't be updated can't
    await expect(dialog.getByRole("checkbox", { name: "Update Rival" })).not.toBeChecked()
    await expect(dialog.getByText("Its authors say it doesn't work with Lithium")).toBeVisible()
    await expect(dialog.getByRole("checkbox", { name: "Update Stuck" })).toBeDisabled()
    await expect(dialog.getByText("It needs X, which has no file")).toBeVisible()

    await dialog.getByRole("button", { name: "What's new in Lithium 1.1" }).click()
    await expect(dialog.getByRole("listitem").filter({ hasText: "Faster Lithium" }).last()).toBeVisible()
    await expect(dialog.getByRole("link", { name: "Lithium on Modrinth" })).toHaveAttribute("href", "https://modrinth.com/mod/lithium/version/x")
    await dialog.getByText("Not checked (1)").click()
    await expect(dialog.getByText("Modrinth doesn't have this file.")).toBeVisible()
    expect(applied).toEqual([])
    expect(errors.problems).toEqual([])
  })

  test("the list says which mods have an update", async ({ page }) => {
    shown = { check, job: null }
    await openMods(page)
    // From an earlier check, without asking again
    const row = page.getByRole("row", { name: /Lithium/ })
    await expect(row.getByRole("button", { name: "Update Lithium from 1.0 to 1.1" })).toHaveText("→ 1.1")
    await expect(page.getByRole("row", { name: /Mine/ }).getByText("→")).toHaveCount(0)
    await expect(page.getByRole("button", { name: "4 Updates" })).toBeVisible()
    await row.getByRole("button", { name: "Update Lithium from 1.0 to 1.1" }).click()
    await expect(page.getByRole("dialog", { name: "Mod Updates" })).toBeVisible()
    await page.keyboard.press("Escape")
    await expect(page.getByRole("dialog", { name: "Mod Updates" })).toHaveCount(0)
    await expect(row).toBeVisible()
  })

  test("updates the chosen mods, shows progress, and says so", async ({ page }) => {
    const dialog = await openUpdates(page)
    await expect(dialog.getByRole("button", { name: "Update Selected (2)" })).toBeVisible()
    await dialog.getByRole("checkbox", { name: "Select all" }).check()
    await expect(dialog.getByRole("button", { name: "Update All (3)" })).toBeVisible()
    await dialog.getByRole("checkbox", { name: "Update Rival" }).uncheck()
    await dialog.getByRole("checkbox", { name: "Update Farm" }).uncheck()
    jobs = [{ ...finished, running: true, step: "download", done: 1, name: "Lithium" }, { ...finished, updated: [{ name: "Lithium", from: "1.0", to: "1.1" }] }]
    await dialog.getByRole("button", { name: "Update Selected (1)" }).click()
    await expect(dialog.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "1")
    await expect(dialog.getByText("Downloading Lithium (2 of 2)...")).toBeVisible()
    await expect(dialog.getByRole("checkbox", { name: "Update Farm" })).toBeDisabled()
    await expect(page.getByText("Updated Lithium to 1.1.")).toBeVisible()
    await expect(dialog).toHaveCount(0)
    expect(applied).toEqual([{ check_id: "c1", filenames: ["lithium-1.0.jar"] }])
  })

  test("says which mods failed, also if the window was hidden", async ({ page }) => {
    const dialog = await openUpdates(page)
    jobs = [{ ...finished, running: true }]
    await dialog.getByRole("button", { name: "Update Selected (2)" }).click()
    await dialog.getByRole("button", { name: "Hide" }).click()
    await expect(dialog).toHaveCount(0)
    await expect(page.getByRole("button", { name: "Updating (2 of 2)" })).toBeVisible()
    jobs = [{ ...finished, updated: [{ name: "Lithium", from: "1.0", to: "1.1" }], failed: [{ name: "Farm", reason: "The connection failed during the download." }] }]
    await expect(dialog.getByRole("alert")).toContainText("Farm: The connection failed during the download.")
    await expect(dialog.getByText("Lithium 1.0 → 1.1")).toBeVisible()
    await dialog.getByRole("button", { name: "Back to the List" }).click()
    await expect(dialog.getByRole("checkbox", { name: "Update Farm" })).toBeVisible()
  })

  test("an update that fails while the Edit window is closed is reported when it's opened again", async ({ page }) => {
    const dialog = await openUpdates(page)
    jobs = [{ ...finished, running: true }]
    await dialog.getByRole("button", { name: "Update Selected (2)" }).click()
    await dialog.getByRole("button", { name: "Hide" }).click()
    await page.keyboard.press("Escape")
    await expect(page.getByRole("button", { name: "Mods", exact: true })).toHaveCount(0)
    jobs = [{ ...finished, failed: [{ name: "Farm", reason: "The connection failed during the download." }] }]
    await page.waitForResponse(async (r) => r.url().endsWith("/mods/updates") && (await r.text()).includes("The connection failed"))
    await page.getByRole("button", { name: "Edit" }).first().click()
    const again = page.waitForResponse((r) => r.url().endsWith("/mods/updates"))
    await page.getByRole("button", { name: "Mods", exact: true }).click()
    await again
    await expect(dialog.getByRole("alert")).toContainText("Farm: The connection failed")
    await dialog.getByRole("button", { name: "Back to the List" }).click()
    await expect(dialog.getByRole("alert")).toHaveCount(0)
  })

  test("an update that ends while another server is open is reported when its server is opened again", async ({ page }) => {
    const dialog = await openUpdates(page)
    jobs = [{ ...finished, running: true }]
    await dialog.getByRole("button", { name: "Update Selected (2)" }).click()
    await dialog.getByRole("button", { name: "Hide" }).click()
    await page.keyboard.press("Escape")
    await page.getByText("Beta Server").first().click()
    jobs = [{ ...finished, failed: [{ name: "Farm", reason: "The connection failed during the download." }] }]
    await page.getByText("Alpha Server").first().click()
    await page.getByRole("button", { name: "Edit" }).first().click()
    await page.getByRole("button", { name: "Mods", exact: true }).click()
    await expect(dialog.getByRole("alert")).toContainText("Farm: The connection failed")
  })

  test("says why an update can't start or a check can't be made", async ({ page, errors }) => {
    errors.expect(/409/, /502/, /Error checking for mod updates/)
    const dialog = await openUpdates(page)
    await page.route("**/api/instances/*/mods/updates/apply", (route) => route.fulfill({ status: 409, json: { detail: "Check for updates again." } }))
    await dialog.getByRole("button", { name: "Update Selected (2)" }).click()
    await expect(dialog.getByRole("alert")).toHaveText("Check for updates again.")
    await dialog.getByRole("button", { name: "Close" }).last().click()
    await page.route("**/api/instances/*/mods/updates/check", (route) => route.fulfill({ status: 502, json: { detail: "Modrinth didn't answer. Try again later." } }))
    await page.getByRole("button", { name: "Check for Updates" }).click()
    await expect(page.getByText("Couldn't Check for Updates")).toBeVisible()
    await expect(page.getByText("Modrinth didn't answer. Try again later.")).toBeVisible()
  })

  test("says when everything is up to date", async ({ page }) => {
    check = { ...check, updates: [], skipped: [] }
    await openMods(page)
    await page.getByRole("button", { name: "Check for Updates" }).click()
    await expect(page.getByText("All mods are up to date.")).toBeVisible()
    await expect(page.getByRole("dialog", { name: "Mod Updates" })).toHaveCount(0)
  })

  test("new mods end up in the settings that are open", async ({ page }) => {
    await page.route("**/api/instances/*/config", (route) => route.request().method() === "GET" ? route.fulfill({ json: { image: "itzg/minecraft-server", environment: { TYPE: "FABRIC", VERSION: "1.21.1", MODRINTH_PROJECTS: "farm:AAAAAAAA" } } }) : route.fulfill({ json: {} }))
    // An unsaved change stays
    await openMods(page)
    await page.getByRole("button", { name: "World", exact: true }).click()
    await page.getByText("Structures", { exact: true }).locator("..").getByRole("button").click()
    await page.getByRole("button", { name: "Mods", exact: true }).click()
    await page.getByRole("button", { name: "Check for Updates" }).click()
    const dialog = page.getByRole("dialog", { name: "Mod Updates" })
    jobs = [{ ...finished, updated: [{ name: "Farm", from: "1.0", to: "1.1" }], added: ["Lib"], settings: { pins: { farm: "BBBBBBBB" }, added: { MODRINTH_PROJECTS: ["lib"] } } }]
    await dialog.getByRole("button", { name: "Update Selected (2)" }).click()
    await expect(page.getByText("Updated Farm to 1.1.")).toBeVisible()
    let saved: { environment: Record<string, string> } | null = null
    await page.route("**/api/instances/*/config", (route) => { saved = route.request().postDataJSON(); return route.fulfill({ json: {} }) })
    await page.getByRole("button", { name: "Save Changes" }).click()
    await page.getByRole("alertdialog").getByRole("button", { name: "Save" }).click()
    await expect.poll(() => saved?.environment.MODRINTH_PROJECTS).toBe("farm:BBBBBBBB,lib")
    expect(saved!.environment.GENERATE_STRUCTURES).toBe("false")
  })
})
