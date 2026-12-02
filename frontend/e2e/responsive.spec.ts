import { test, expect } from "./fixtures"

for (const width of [768, 900, 1366]) {
  test("dashboard and main windows fit at " + width + "px", async ({ page }) => {
    await page.setViewportSize({ width, height: 1400 })
    await page.goto("/")
    const toolbar = page.getByRole("banner")
    await expect(toolbar.getByTestId("resource-totals")).toBeInViewport()
    expect(await toolbar.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true)
    for (const [action, content] of [["Add Instance", "Instance Name"], ["Settings", "Application Settings"], ["Edit", "Minecraft Log"]]) {
      await page.getByRole("button", { name: action, exact: true }).first().click()
      await expect(page.getByText(content, { exact: true }).first()).toBeInViewport()
      expect(await page.locator("body").evaluate(el => el.scrollWidth <= window.innerWidth)).toBe(true)
      await page.keyboard.press("Escape")
    }
  })
}

test.describe("phone", () => {
  test.use({ hasTouch: true, isMobile: true })
  for (const width of [360, 390, 430]) {
    test("server details, tile menu and console at " + width + "px", async ({ page }) => {
      await page.setViewportSize({ width, height: 800 })
      await page.route("**/api/instances/*/logs", route => route.fulfill({
        json: { logs: Array.from({ length: 160 }, (_, i) => "[Server thread/INFO]: <Alex> Server log entry " + i).join("\n") },
      }))
      await page.goto("/")
      await expect(page.getByRole("complementary")).toBeHidden()
      await expect(page.getByRole("button", { name: "Refresh" })).toBeInViewport()
      await page.getByRole("main").getByText("Beta Server").tap()
      const panel = page.getByRole("complementary")
      expect((await panel.boundingBox())?.width).toBe(width)
      expect((await panel.getByRole("button", { name: "Start", exact: true }).boundingBox())!.height).toBeGreaterThanOrEqual(44)
      await panel.getByRole("button", { name: "More actions" }).tap()
      await expect(page.getByRole("button", { name: "Rename", exact: true })).toBeInViewport()
      await page.getByRole("button", { name: "Close menu" }).tap()
      await panel.getByRole("button", { name: "Edit", exact: true }).tap()
      const log = page.locator("pre")
      await expect(log).toContainText("Server log entry 159")
      expect(await log.evaluate(el => el.scrollHeight > el.clientHeight && el.clientHeight > 80)).toBe(true)
      await expect(page.getByPlaceholder("Type a command", { exact: false })).toBeInViewport()
      expect(await page.locator("body").evaluate(el => el.scrollWidth <= window.innerWidth)).toBe(true)
      await page.getByTitle("Close", { exact: true }).tap()
      await panel.getByRole("button", { name: "Close instance details" }).tap()
      await expect(panel).toBeHidden()
    })
  }
})
