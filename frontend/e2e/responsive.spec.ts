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
