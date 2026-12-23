import type { Page } from "@playwright/test"
import { test, expect, MOCK_INSTANCES } from "./fixtures"

const BACKUP = { name: "backup-20261015-120000.zip", size: 2048, created: 1760529600 }
const SNAPSHOT = {
  name: "snapshot-20261016-090000.zip",
  size: 8192,
  created: 1760605200,
  reason: "Before changing Fabric loader version, mods",
}

test.describe("Instance backups tab", () => {
  test.beforeEach(async ({ page }) => {
    let backups = [BACKUP]
    let settings = { enabled: false, on_start: false, interval_hours: 24, keep: 7, snapshot_keep: 3 }
    await page.route("**/api/instances/*/backups", async (route) => {
      if (route.request().method() === "POST") {
        const created = { name: "backup-20261015-130000.zip", size: 4096, created: 1760533200 }
        backups = [created, ...backups]
        return route.fulfill({ json: created })
      }
      return route.fulfill({
        json: {
          settings,
          backups,
          snapshots: [SNAPSHOT],
          worlds: ["world"],
        },
      })
    })
    await page.route("**/api/instances/*/backups/settings", (route) => {
      settings = route.request().postDataJSON()
      return route.fulfill({ json: settings })
    })

    await page.goto("/")
    await page.getByText("Alpha Server").first().click()
    await page.getByRole("button", { name: "Edit" }).first().click()
    await page.getByRole("button", { name: "Backups", exact: true }).click()
  })

  test("lists existing backups and creates a new one", async ({ page }) => {
    await expect(page.getByText("World Backups")).toBeVisible()
    await expect(page.getByText(/backup-20261015-120000\.zip/)).toBeVisible()

    await page.getByRole("button", { name: "Back Up Now" }).click()
    await expect(page.getByText(/backup-20261015-130000\.zip/)).toBeVisible()
  })

  test("saves each schedule change immediately", async ({ page }) => {
    const savedSchedule = () => page.waitForRequest((req) => req.url().endsWith("/backups/settings") && req.method() === "PUT")

    let request = savedSchedule()
    await page.getByLabel("Automatic backups").check()
    expect((await request).postDataJSON()).toEqual({ enabled: true, on_start: false, interval_hours: 24, keep: 7, snapshot_keep: 3 })
    await expect(page.getByText("Saved", { exact: true })).toBeVisible()

    request = savedSchedule()
    await page.getByLabel("Frequency").selectOption({ label: "Every 6 hours" })
    expect((await request).postDataJSON()).toEqual({ enabled: true, on_start: false, interval_hours: 6, keep: 7, snapshot_keep: 3 })

    request = savedSchedule()
    await page.getByLabel("Backups to keep").fill("3")
    await page.getByLabel("Backups to keep").press("Enter")
    expect((await request).postDataJSON()).toEqual({ enabled: true, on_start: false, interval_hours: 6, keep: 3, snapshot_keep: 3 })
  })

  test("Back up on start is saved, and its backups are marked", async ({ page }) => {
    await page.route("**/api/instances/*/backups", (route) => route.fulfill({ json: {
      settings: { enabled: false, on_start: true, interval_hours: 24, keep: 7, snapshot_keep: 3 }, snapshots: [], worlds: ["world"],
      backups: [{ ...BACKUP, name: "backup-20261016-120000-start.zip", on_start: true }, { ...BACKUP, on_start: false }],
    } }))
    const request = page.waitForRequest((req) => req.url().endsWith("/backups/settings") && req.method() === "PUT")
    await page.getByLabel("Back up on start").check()
    expect((await request).postDataJSON()).toMatchObject({ enabled: false, on_start: true })
    await expect(page.getByText("Saved", { exact: true })).toBeVisible()
    const tabs = page.getByRole("dialog")
    await tabs.getByRole("button", { name: "Files", exact: true }).click()
    await tabs.getByRole("button", { name: "Backups", exact: true }).click()
    await expect(page.getByText(/backup-20261016-120000-start\.zip/)).toBeVisible()
    await expect(page.getByText("Before a start", { exact: true })).toHaveCount(1)
  })

  test("lists pre-update snapshots with their reason and saves how many to keep", async ({ page }) => {
    await expect(page.getByText("Pre-update snapshots")).toBeVisible()
    await expect(page.getByText(SNAPSHOT.reason)).toBeVisible()
    await expect(page.getByText(/snapshot-20261016-090000\.zip/)).toBeVisible()
    // Snapshots stay out of the regular backup list
    await expect(page.getByText(/backup-20261015-120000\.zip/)).toBeVisible()

    const request = page.waitForRequest((req) => req.url().endsWith("/backups/settings") && req.method() === "PUT")
    await page.getByLabel("Snapshots to keep").fill("0")
    await page.getByLabel("Snapshots to keep").press("Enter")
    expect((await request).postDataJSON()).toEqual({ enabled: false, on_start: false, interval_hours: 24, keep: 7, snapshot_keep: 0 })
    await expect(page.getByText("Snapshots are off.", { exact: false })).toBeVisible()
  })
})

test.describe("Scheduled backup results", () => {
  const SETTINGS = { enabled: true, interval_hours: 24, keep: 7, snapshot_keep: 3 }
  const FAILED = { time: 1760616000, result: "failed", error: "No space left on device" }
  const list = (extra = {}) => ({ settings: SETTINGS, backups: [BACKUP], snapshots: [SNAPSHOT], worlds: ["world"], ...extra })
  const status = (page: Page, extra = {}) =>
    page.route("**/api/instances/alpha/status", (route) =>
      route.fulfill({ json: { instance_id: "alpha", is_running: false, is_ready: false, containers: [], ...extra } }),
    )
  const openBackups = async (page: Page) => {
    await page.goto("/")
    await page.getByText("Alpha Server").first().click()
    await page.getByRole("button", { name: "Edit" }).first().click()
    await page.getByRole("button", { name: "Backups", exact: true }).click()
  }

  test("a failure shows on the dashboard and in the tab until a backup works", async ({ page }) => {
    let failed = true
    await page.route("**/api/instances/alpha/status", (route) =>
      route.fulfill({
        json: { instance_id: "alpha", is_running: false, is_ready: false, containers: [],
                backup_failure: failed ? { time: FAILED.time, error: FAILED.error } : null },
      }),
    )
    await page.route("**/api/instances/alpha/backups", (route) => {
      if (route.request().method() === "POST") {
        failed = false
        return route.fulfill({ json: BACKUP })
      }
      return route.fulfill({ json: list({ last_scheduled: { ...FAILED, settled: !failed } }) })
    })
    await page.route("**/api/instances", (route) =>
      route.fulfill({ json: MOCK_INSTANCES.map((inst) => ({ ...inst, has_compose: true })) }))
    await page.goto("/")
    const badge = page.getByText("Backup Failed", { exact: true })
    await expect(badge).toBeVisible()
    await expect(badge).toHaveAttribute("title", /No space left on device/)

    await page.getByText("Alpha Server").first().click()
    await page.getByRole("button", { name: "Edit" }).first().click()
    await page.getByRole("button", { name: "Backups", exact: true }).click()
    await expect(page.getByText(/The last scheduled backup failed on .*: No space left on device/)).toBeVisible()
    await page.getByRole("button", { name: "Back Up Now" }).click()
    await expect(badge).toHaveCount(0)
    await expect(page.getByText(/A later backup has worked/)).toBeVisible()
  })

  for (const [result, text] of [
    ["created", /Last scheduled backup: .*, saved\./],
    ["unchanged", /skipped because the world hasn't changed/],
    ["no_world", /There's no world to back up yet/],
  ] as const) {
    test(`says when the last one was: ${result}`, async ({ page }) => {
      await page.route("**/api/instances/alpha/backups", (route) =>
        route.fulfill({ json: list({ last_scheduled: { time: 1760616000, result } }) }))
      await openBackups(page)
      await expect(page.getByText(text)).toBeVisible()
    })
  }

  test("a failed load shows the error and Retry instead of an empty list", async ({ page, errors }) => {
    errors.expect(/Failed to load resource/)
    let broken = true
    await page.route("**/api/instances/alpha/backups", (route) =>
      broken ? route.fulfill({ status: 500, json: { detail: "The backup folder can't be read." } }) : route.fulfill({ json: list() }))
    await openBackups(page)
    const alert = page.getByRole("alert").filter({ hasText: "Couldn't load the backups." })
    await expect(alert).toContainText("The backup folder can't be read.")
    await expect(page.getByText("No backups yet.")).toHaveCount(0)
    // The schedule isn't known either, so it can't be overwritten with defaults
    await expect(page.getByLabel("Automatic backups")).toHaveCount(0)

    broken = false
    await alert.getByRole("button", { name: "Retry" }).click()
    await expect(page.getByText(/backup-20261015-120000\.zip/)).toBeVisible()
    await expect(alert).toHaveCount(0)
  })

  test("Restore is off with a reason while the server runs", async ({ page }) => {
    await status(page, { is_running: true, is_ready: true })
    await page.route("**/api/instances/alpha/backups", (route) => route.fulfill({ json: list() }))
    await openBackups(page)
    await expect(page.getByText("Stop the server to restore one of these.")).toHaveCount(2)
    for (const button of await page.getByRole("button", { name: "Restore", exact: true }).all()) await expect(button).toBeDisabled()
  })

  test("Restore works once the server is stopped", async ({ page }) => {
    await status(page)
    await page.route("**/api/instances/alpha/backups", (route) => route.fulfill({ json: list() }))
    await openBackups(page)
    await expect(page.getByText("Stop the server to restore one of these.")).toHaveCount(0)
    await expect(page.getByRole("button", { name: "Restore", exact: true }).first()).toBeEnabled()
  })

  test("a list that was empty before a failed reload isn't called empty", async ({ page, errors }) => {
    errors.expect(/Failed to load resource/)
    let loads = 0
    await page.route("**/api/instances/alpha/backups", (route) => {
      if (route.request().method() === "POST") {
        loads = -1000
        return route.fulfill({ json: BACKUP })
      }
      return loads++ < 0 ? route.fulfill({ status: 500, body: "" }) : route.fulfill({ json: list({ backups: [] }) })
    })
    await openBackups(page)
    await expect(page.getByText("No backups yet.")).toBeVisible()
    await page.getByRole("button", { name: "Back Up Now" }).click()
    await expect(page.getByRole("alert").filter({ hasText: "Couldn't load the backups." })).toBeVisible()
    await expect(page.getByText("No backups yet.")).toHaveCount(0)
  })

  test("the open tab shows a failure that happens meanwhile", async ({ page }) => {
    let failed = false
    await page.route("**/api/instances", (route) =>
      route.fulfill({ json: MOCK_INSTANCES.map((inst) => ({ ...inst, has_compose: true })) }))
    await page.route("**/api/instances/alpha/status", (route) =>
      route.fulfill({
        json: { instance_id: "alpha", is_running: false, is_ready: false, containers: [],
                backup_failure: failed ? { time: FAILED.time, error: FAILED.error } : null },
      }))
    await page.route("**/api/instances/alpha/backups", (route) =>
      route.fulfill({ json: list({ last_scheduled: failed ? FAILED : { time: 1760529600, result: "created" } }) }))
    await openBackups(page)
    await expect(page.getByText(/Last scheduled backup: .*, saved/)).toBeVisible()
    failed = true
    await expect(page.getByText(/The last scheduled backup failed on/)).toBeVisible({ timeout: 20_000 })
  })

  test("quick schedule changes are saved in order and none is lost", async ({ page }) => {
    const saved: { keep: number; enabled: boolean; interval_hours: number }[] = []
    let release = () => {}
    const held = new Promise<void>((resolve) => { release = resolve })
    await page.route("**/api/instances/alpha/backups", (route) => route.fulfill({ json: list() }))
    await page.route("**/api/instances/alpha/backups/settings", async (route) => {
      saved.push(route.request().postDataJSON())
      if (saved.length === 1) await held
      return route.fulfill({ json: route.request().postDataJSON() })
    })
    await openBackups(page)
    await page.getByLabel("Backups to keep").fill("4")
    await page.getByLabel("Backups to keep").press("Enter")
    await page.getByLabel("Frequency").selectOption({ label: "Weekly" })
    await page.getByLabel("Automatic backups").uncheck()
    expect(saved).toHaveLength(1)
    release()
    await expect(page.getByText("Saved", { exact: true })).toBeVisible()
    expect(saved.at(-1)).toMatchObject({ keep: 4, interval_hours: 168, enabled: false })
    await expect(page.getByLabel("Backups to keep")).toHaveValue("4")
    await expect(page.getByLabel("Frequency")).toHaveValue("168")
    await expect(page.getByLabel("Automatic backups")).not.toBeChecked()
  })

  test("the number boxes can be emptied and retyped (#345)", async ({ page }) => {
    const saved: { keep: number; snapshot_keep: number }[] = []
    await page.route("**/api/instances/alpha/backups", (route) => route.fulfill({ json: list() }))
    await page.route("**/api/instances/alpha/backups/settings", (route) => {
      saved.push(route.request().postDataJSON())
      return route.fulfill({ json: route.request().postDataJSON() })
    })
    await openBackups(page)
    for (const [label, original] of [["Backups to keep", "7"], ["Snapshots to keep", "3"]]) {
      const box = page.getByLabel(label)
      await box.press("End")
      await box.press("Backspace")
      await expect(box).toHaveValue("")
      await box.press("Enter")
      await expect(box).toHaveValue(original)
      await box.press("End")
      await box.press("Backspace")
      await box.pressSequentially("5")
      await expect(box).toHaveValue("5")
      await box.press("Enter")
      await expect(page.getByText("Saved", { exact: true })).toBeVisible()
    }
    expect(saved.map((s) => [s.keep, s.snapshot_keep])).toEqual([[5, 3], [5, 5]])
  })
})
