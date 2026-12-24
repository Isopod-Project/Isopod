import { test, expect, MOCK_INSTANCES } from "./fixtures"

// How long a server has run, and its most players (#58)
type Uptime = { session_seconds: number | null; total_seconds: number; peak_players: number }
const status = (uptime: Uptime) => {
  const running = uptime.session_seconds !== null
  return { instance_id: "alpha", is_running: running, is_ready: running, containers: running ? [{ id: "c", name: "c", state: "running", image: "i" }] : [], uptime }
}
const MINUTE = 60, HOUR = 60 * MINUTE, DAY = 24 * HOUR
for (const [name, uptime, expected] of [
  ["running", { session_seconds: 3 * HOUR + 42 * MINUTE + 59, total_seconds: 48 * HOUR + 15 * MINUTE, peak_players: 7 }, { "Running For": "3h 42m", "Total Uptime": "2d 0h", "Most Players": "7" }],
  ["just started", { session_seconds: 5, total_seconds: 5, peak_players: 0 }, { "Running For": "Under 1m", "Total Uptime": "Under 1m", "Most Players": null }],
  ["stopped", { session_seconds: null, total_seconds: 400 * DAY, peak_players: 1 }, { "Running For": null, "Total Uptime": "400d 0h", "Most Players": "1" }],
  ["new", { session_seconds: null, total_seconds: 0, peak_players: 0 }, { "Running For": null, "Total Uptime": null, "Most Players": null }],
] as const) {
  test(`uptime of a server that's ${name}`, async ({ page }) => {
    await page.route("**/api/instances", (route) => route.fulfill({ json: [{ ...MOCK_INSTANCES[0], has_compose: true }] }))
    await page.route("**/api/instances/alpha/status", (route) => route.fulfill({ json: status(uptime) }))
    await page.goto("/")
    await page.getByRole("main").getByText("Alpha Server").click()
    const panel = page.getByRole("complementary")
    await expect(panel.getByText("Last Activity")).toBeVisible()
    for (const [label, value] of Object.entries(expected)) {
      const row = panel.getByText(label, { exact: true })
      if (value === null) await expect(row).toHaveCount(0)
      else await expect(row.locator("xpath=following-sibling::*")).toHaveText(value)
    }
  })
}

test("the times follow the server while it runs, stops, and can't be reached", async ({ page, errors }) => {
  test.setTimeout(60_000)
  errors.expect(/Failed to load resource|Failed to fetch/)
  let uptime: Uptime | null = { session_seconds: 60, total_seconds: 2 * HOUR, peak_players: 1 }
  await page.route("**/api/instances", (route) => route.fulfill({ json: [{ ...MOCK_INSTANCES[0], has_compose: true }] }))
  await page.route("**/api/instances/alpha/status", (route) =>
    uptime ? route.fulfill({ json: status(uptime) }) : route.fulfill({ status: 503, json: { detail: "Docker is busy" } }))
  await page.goto("/")
  await page.getByRole("main").getByText("Alpha Server").click()
  const value = (label: string) => page.getByRole("complementary").getByText(label, { exact: true }).locator("xpath=following-sibling::*")
  const refresh = page.getByRole("button", { name: "Refresh", exact: true })
  await expect(value("Running For")).toHaveText("1m")

  uptime = { session_seconds: 180, total_seconds: 2 * HOUR + 120, peak_players: 3 }
  await refresh.click()
  await expect(value("Running For")).toHaveText("3m")
  await expect(value("Total Uptime")).toHaveText("2h 2m")
  await expect(value("Most Players")).toHaveText("3")

  // It stops while Isopod is away, and Docker doesn't answer when Isopod is back
  uptime = null
  await page.route("**/api/health", (route) => route.abort())
  await expect(page.getByText(/Lost connection to Isopod/)).toBeVisible({ timeout: 15_000 })
  await page.unroute("**/api/health")
  await expect(page.getByText(/Lost connection to Isopod/)).toHaveCount(0, { timeout: 15_000 })
  await expect(value("Running For")).toHaveCount(0)

  uptime = { session_seconds: null, total_seconds: 3 * HOUR, peak_players: 3 }
  await refresh.click()
  await expect(value("Total Uptime")).toHaveText("3h 0m")
  await expect(value("Running For")).toHaveCount(0)
})

test("the side panel's buttons keep their room in a short window", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 600 })
  await page.route("**/api/instances", (route) => route.fulfill({ json: [{ ...MOCK_INSTANCES[0], has_compose: true }] }))
  await page.route("**/api/instances/alpha/status", (route) => route.fulfill({ json: status({ session_seconds: 60, total_seconds: 60, peak_players: 2 }) }))
  await page.goto("/")
  await page.getByRole("main").getByText("Alpha Server").click()
  const panel = page.getByRole("complementary")
  await expect(panel.getByText("Most Players")).toBeVisible()
  // The panel scrolls as a whole, so no part of it has a scroll area of its own that hides buttons
  await expect.poll(() => panel.evaluate((aside) => {
    const cut = (el: Element) => el.scrollHeight > el.clientHeight + 1 && getComputedStyle(el).overflowY !== "visible"
    return [cut(aside), [...aside.querySelectorAll(":scope > div")].some(cut)]
  })).toEqual([true, false])
})
