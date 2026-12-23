import { test, expect, MOCK_INSTANCES } from "./fixtures"

// When the server last ran (#334)
const thisYear = new Date().getFullYear()
for (const [name, status, expected] of [
  ["running", { is_running: true, last_online: 1000, containers: [{ id: "c", name: "c", state: "running", image: "i" }] }, /^Now$/],
  ["still downloading its image", { is_running: true, last_online: null }, /^Never$/],
  ["never started", { last_online: null }, /^Never$/],
  ["stopped earlier this year", { last_online: new Date(thisYear, 0, 1, 12, 34).getTime() / 1000 }, /^Jan 1, 12:34 PM$/],
  ["stopped in another year", { last_online: new Date(2020, 1, 3, 12, 34).getTime() / 1000 }, /^Feb 3, 2020, 12:34 PM$/],
] as const) {
  test(`Last Activity of a server that's ${name}`, async ({ page }) => {
    await page.route("**/api/instances", (route) => route.fulfill({ json: [{ ...MOCK_INSTANCES[0], has_compose: true }] }))
    await page.route("**/api/instances/alpha/status", (route) => route.fulfill({ json: { instance_id: "alpha", is_running: false, is_ready: false, containers: [], ...status } }))
    await page.goto("/")
    await page.getByRole("main").getByText("Alpha Server").click()
    await expect(page.getByRole("complementary").getByText("Last Activity").locator("xpath=following-sibling::*")).toHaveText(expected)
  })
}
