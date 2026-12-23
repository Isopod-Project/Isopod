import { test, expect, MOCK_INSTANCES } from "./fixtures"
import type { Page } from "@playwright/test"

// What a tile says without selecting it, and that tiles line up (#331)
const base = { is_running: false, is_ready: false, containers: [], type: "PAPER", version: "1.21.1" }
const online = { is_running: true, is_ready: true }
const STATUSES: Record<string, object> = {
  online: { ...base, ...online, type: "FABRIC" },
  offline: { ...base, version: "LATEST" },
  starting: { ...base, is_running: true, startup_status: "Loading mods..." },
  stopping: { ...base, is_running: true, startup_status: "Stopping..." },
  sleeping: { ...base, ...online, is_paused: true },
  crashed: { ...base, crash: { state: "crashed", exit_code: 1, time: 1, oom_killed: false }, backup_failure: { time: 1, error: "Disk full" } },
  loop: { ...base, crash: { state: "halted", exit_code: 137, time: 1, oom_killed: true } },
  halted: { ...base, crash: { state: "halted", exit_code: 1, time: 1, oom_killed: false } },
  again: { ...base, is_running: true, crash: { state: "restarting", exit_code: 1, time: 1, oom_killed: false } },
  modpack: { ...base, type: "MODRINTH", modpack_loader: "NEOFORGE", modpack_update: { current: "1.0", latest: "1.1" } },
}
const tile = (page: Page, name: string) => page.getByTestId("server-tile").filter({ hasText: name })

async function open(page: Page, width = 1280) {
  await page.setViewportSize({ width, height: 900 })
  await page.route("**/api/instances", (route) => route.fulfill({ json: Object.keys(STATUSES).map((id) => ({
    ...MOCK_INSTANCES[0], id, has_compose: true, name: id === "crashed" ? "A crashed server with quite a long name" + "x".repeat(60) : `My ${id}`,
  })) }))
  await page.route("**/api/instances/*/status", (route) => {
    const id = new URL(route.request().url()).pathname.split("/")[3]
    return route.fulfill({ json: { instance_id: id, ...STATUSES[id] } })
  })
  await page.goto("/")
  await expect(tile(page, "My online").getByTestId("tile-status")).toHaveText("Online")
}

test("each tile says its status in a word, and its type and version", async ({ page }) => {
  await open(page)
  for (const [name, word, what] of [
    ["My online", "Online", "Fabric 1.21.1"], ["My offline", "Offline", "Paper latest"], ["My starting", "Starting", "Paper 1.21.1"],
    ["My stopping", "Stopping", "Paper 1.21.1"], ["My sleeping", "Sleeping", "Paper 1.21.1"], ["My modpack", "Offline", "NeoForge 1.21.1"],
  ]) {
    await expect(tile(page, name).getByTestId("tile-status")).toHaveText(word)
    await expect(tile(page, name).getByTestId("tile-type")).toHaveText(what)
  }
  await expect(tile(page, "A crashed").getByText("Crashed (Code: 1)")).toBeVisible()
  await expect(tile(page, "A crashed").getByTestId("tile-status")).toHaveCount(0)
  for (const label of await page.getByTestId("crash-label").all()) {
    expect(await label.evaluate(e => e.scrollWidth <= e.clientWidth), (await label.textContent())!).toBe(true)
  }
})

for (const width of [1280, 900]) test(`tiles line up with and without badges at ${width}px`, async ({ page }) => {
  await open(page, width)
  const rows = new Map<number, { icon: number; type: number }>()
  for (const one of await page.getByTestId("server-tile").all()) {
    const box = (await one.boundingBox())!
    const icon = (await one.locator("svg").first().boundingBox())!.y - box.y
    const type = (await one.getByTestId("tile-type").boundingBox())!.y - box.y
    const row = rows.get(Math.round(box.y))
    if (row) {
      expect(Math.abs(icon - row.icon)).toBeLessThan(2)
      expect(Math.abs(type - row.type)).toBeLessThan(2)
    } else rows.set(Math.round(box.y), { icon, type })
    // Nothing sticks out
    expect(await one.evaluate((el) => [...el.querySelectorAll("*")].every((c) => c.getBoundingClientRect().right <= el.getBoundingClientRect().right + 1))).toBe(true)
  }
  expect(rows.size).toBeLessThan(Object.keys(STATUSES).length)
})

test("a tile can be selected with the keyboard", async ({ page }) => {
  await open(page)
  await tile(page, "My offline").focus()
  await page.keyboard.press("Enter")
  await expect(tile(page, "My offline")).toHaveAttribute("aria-pressed", "true")
  await expect(page.locator("aside").getByRole("heading", { name: "My offline" })).toBeVisible()
})
