import { test, expect, MOCK_DISK } from "./fixtures"

const GB = 1024 ** 3
const lowServers = { name: "servers", total: 60 * GB, free: 1.2 * GB, low: true, message: "The disk with your servers is almost full: 1.2 GB of 60.0 GB is free." }
const backups = { name: "backups", total: 1000 * GB, free: 900 * GB, low: false, message: "" }

test.describe("Disk space", () => {
  test("the side panel shows what a stopped server uses and what is free", async ({ page, errors }) => {
    await page.goto("/")
    const panel = page.getByTestId("instance-disk")
    await expect(panel).toContainText("Server files2.0 GB")
    await expect(panel).toContainText("Backups512 MB")
    await expect(panel).toContainText("Free space200.0 GB")
    await expect(page.getByText("almost full")).toHaveCount(0)
    expect(errors.problems).toEqual([])
  })

  test("the top bar shows free space when there is room for it", async ({ page }) => {
    await page.setViewportSize({ width: 1600, height: 900 })
    await page.goto("/")
    await expect(page.getByTestId("disk-total")).toContainText("200.0 GB")
    await page.setViewportSize({ width: 1366, height: 768 })
    await expect(page.getByTestId("disk-total")).toBeHidden()
  })

  test("a full disk warns, and a separate backup disk is listed", async ({ page }) => {
    await page.route("**/api/system/disk", route => route.fulfill({ json: { disks: [lowServers, backups], max_upload: GB } }))
    await page.goto("/")
    await expect(page.getByRole("status").filter({ hasText: lowServers.message })).toHaveCount(1)
    const panel = page.getByTestId("instance-disk")
    await expect(panel).toContainText("Free for servers1.2 GB")
    await expect(panel).toContainText("Free for backups900.0 GB")
  })

  test("the warning is readable in the light theme", async ({ page }) => {
    await page.route("**/api/system/disk", route => route.fulfill({ json: { disks: [lowServers], max_upload: GB } }))
    await page.route("**/api/settings", route => route.fulfill({ json: { theme: "Light", defaultWhitelistUsers: [] } }))
    await page.goto("/")
    await expect(page.getByRole("status").filter({ hasText: lowServers.message })).toHaveCSS("color", "rgb(146, 64, 14)")
  })

  test("the Backups tab shows the free space on the backup disk", async ({ page }) => {
    await page.route("**/api/system/disk", route => route.fulfill({ json: { disks: [lowServers, backups], max_upload: GB } }))
    await page.route("**/api/instances/alpha/backups", route => route.fulfill({ json: { backups: [], snapshots: [], worlds: ["world"], settings: {}, location: "/mnt/b/alpha" } }))
    await page.goto("/")
    await page.getByRole("button", { name: "Edit", exact: true }).click()
    await page.getByRole("button", { name: "Backups", exact: true }).click()
    await expect(page.getByText("900.00 GB free on this disk")).toBeVisible()
  })

  test("sizes that can't be read say so", async ({ page, errors }) => {
    errors.expect(/500/)
    await page.route("**/api/instances/*/disk", route => route.fulfill({ status: 500, json: { detail: "no" } }))
    await page.goto("/")
    await expect(page.getByTestId("instance-disk")).toContainText("Server filesUnknown")
  })

  test("old numbers go when new ones can't be read", async ({ page, errors }) => {
    errors.expect(/500/)
    await page.clock.install()
    await page.route("**/api/settings", route => route.fulfill({ json: { autoRefresh: true, defaultWhitelistUsers: [] } }))
    await page.goto("/")
    const panel = page.getByTestId("instance-disk")
    await expect(panel).toContainText("Server files2.0 GB")
    await expect(panel).toContainText("Free space200.0 GB")
    await page.route("**/api/instances/*/disk", route => route.fulfill({ status: 500, json: { detail: "no" } }))
    await page.route("**/api/system/disk", route => route.fulfill({ status: 500, json: { detail: "no" } }))
    await page.clock.runFor(61_000)
    await expect(panel).toContainText("Server filesUnknown")
    await expect(panel).not.toContainText("Free space")
  })

  test("a file that is too big isn't uploaded", async ({ page }) => {
    await page.route("**/api/system/disk", route => route.fulfill({ json: { ...MOCK_DISK, max_upload: 10 } }))
    let uploads = 0
    await page.route("**/api/instances/import", route => { uploads++; return route.fulfill({ json: { id: "x" } }) })
    await page.goto("/")
    await page.getByRole("button", { name: "Add Instance" }).click()
    await page.getByRole("button", { name: "Import", exact: true }).click()
    await page.locator('input[type="file"][accept=".zip"]').setInputFiles({ name: "World.zip", mimeType: "application/zip", buffer: Buffer.alloc(100) })
    await page.getByRole("button", { name: "Next" }).click()
    await page.getByRole("checkbox", { name: /EULA/ }).check()
    await page.getByRole("button", { name: "Create Instance" }).click()
    await expect(page.getByRole("heading", { name: "Not Enough Disk Space" })).toBeVisible()
    expect(uploads).toBe(0)
  })
})
