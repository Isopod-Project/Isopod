import { test, expect, MOCK_INSTANCES } from "./fixtures"

// How long a server has run, and its most players (#58)
const MINUTE = 60, HOUR = 60 * MINUTE, DAY = 24 * HOUR
for (const [name, uptime, expected] of [
  ["running", { session_seconds: 3 * HOUR + 42 * MINUTE + 59, total_seconds: 48 * HOUR + 15 * MINUTE, peak_players: 7 }, { "Running For": "3h 42m", "Total Uptime": "2d 0h", "Most Players": "7" }],
  ["just started", { session_seconds: 5, total_seconds: 5, peak_players: 0 }, { "Running For": "Under 1m", "Total Uptime": "Under 1m", "Most Players": null }],
  ["stopped", { session_seconds: null, total_seconds: 400 * DAY, peak_players: 1 }, { "Running For": null, "Total Uptime": "400d 0h", "Most Players": "1" }],
  ["new", { session_seconds: null, total_seconds: 0, peak_players: 0 }, { "Running For": null, "Total Uptime": null, "Most Players": null }],
] as const) {
  test(`uptime of a server that's ${name}`, async ({ page }) => {
    await page.route("**/api/instances", (route) => route.fulfill({ json: [{ ...MOCK_INSTANCES[0], has_compose: true }] }))
    await page.route("**/api/instances/alpha/status", (route) => route.fulfill({ json: { instance_id: "alpha", is_running: false, is_ready: false, containers: [], uptime } }))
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
