import { test, expect, MOCK_DIAGNOSTICS, MOCK_INSTANCES } from "./fixtures"
import type { Page } from "@playwright/test"

// Settings → Diagnostics, and servers that stopped with Isopod (#212)

async function openDiagnostics(page: Page) {
  await page.goto("/")
  await page.getByRole("button", { name: "Settings", exact: true }).click()
  await page.getByRole("dialog").getByRole("button", { name: "Diagnostics", exact: true }).click()
}

test("says why each server isn't running, and how Isopod and Docker are doing", async ({ page }) => {
  await openDiagnostics(page)
  const alpha = page.getByRole("dialog").getByRole("listitem").filter({ hasText: "Alpha Server" })
  await expect(alpha).toContainText("It ran out of memory.")
  await expect(alpha).toContainText("Exit code137")
  await expect(alpha).toContainText("Restarted by Docker2 times")
  const beta = page.getByRole("dialog").getByRole("listitem").filter({ hasText: "Beta Server" })
  await expect(beta).toContainText("It has never been started.")
  await expect(beta).not.toContainText("Exit code")
  await expect(page.getByRole("region", { name: "Isopod" })).toContainText("1 day, 2 hours")
  await expect(page.getByRole("region", { name: "Docker" })).toContainText("Running")
  await expect(page.getByRole("region", { name: "Computer" })).toContainText("200.0 GB of 500.0 GB")
})

test("shows that Docker isn't running, and Refresh looks again", async ({ page }) => {
  let running = false
  await page.route("**/api/system/diagnostics", (route) => route.fulfill({ json: { ...MOCK_DIAGNOSTICS, docker: { running, error: running ? null : "Isopod can't connect to Docker.", inside_isopod: true } } }))
  await openDiagnostics(page)
  const docker = page.getByRole("region", { name: "Docker" })
  await expect(docker).toContainText("Isopod can't connect to Docker.")
  running = true
  await page.getByRole("dialog").getByRole("button", { name: "Refresh", exact: true }).click()
  await expect(docker).toContainText("Running")
})

test("downloads the zip, and says so when that fails", async ({ page, errors }) => {
  errors.expect(/status of 500/)
  let status = 500
  await page.route("**/api/system/diagnostics/download", (route) => route.fulfill(status === 200
    ? { body: "zip", headers: { "Content-Type": "application/zip", "Content-Disposition": 'attachment; filename="isopod-diagnostics-2026.zip"' } }
    : { status, json: { detail: "The disk is broken." } }))
  await openDiagnostics(page)
  const button = page.getByRole("button", { name: "Download diagnostics" })
  await button.click()
  await expect(page.getByRole("alert")).toHaveText("The disk is broken.")
  status = 200
  const download = page.waitForEvent("download")
  await button.click()
  expect((await download).suggestedFilename()).toBe("isopod-diagnostics-2026.zip")
  await expect(page.getByRole("alert")).toHaveCount(0)
})

test("a server that stopped with Isopod says so, and not that it crashed", async ({ page }) => {
  let crash: object | null = { state: "isopod", time: 1792756800 }
  await page.route("**/api/instances", (route) => route.fulfill({ json: MOCK_INSTANCES.map((inst) => ({ ...inst, has_compose: true })) }))
  await page.route("**/api/instances/alpha/status", (route) => route.fulfill({ json: { instance_id: "alpha", is_running: false, is_ready: false, containers: [], crash } }))
  await page.route("**/api/instances/alpha/crash", (route) => {
    crash = null
    return route.fulfill({ json: { dismissed: true } })
  })
  await page.goto("/")
  const tile = page.getByTestId("server-tile").filter({ hasText: "Alpha Server" })
  await expect(tile).toContainText("Stopped with Isopod")
  const label = tile.getByTestId("crash-label")
  expect(await label.evaluate((e) => e.scrollWidth <= e.clientWidth)).toBe(true)
  await tile.click()
  const note = page.getByRole("region", { name: "Crash" })
  await expect(note).toContainText("because Isopod restarted")
  await expect(note.getByRole("button", { name: "View Crash Report" })).toHaveCount(0)
  await note.getByRole("button", { name: "Dismiss" }).click()
  await expect(note).toHaveCount(0)
  await expect(tile).toContainText("Offline")
})
