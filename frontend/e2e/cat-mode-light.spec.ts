import { test, expect } from "./fixtures"

test("cat-mode MEOW background is visible in Light Mode", async ({ page, errors }) => {
  await page.goto("/")
  await expect(page.getByText("Alpha Server").first()).toBeVisible()
  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "light"))
  await page.getByTitle("Meow").click()
  const root = page.locator("div.h-screen").first()
  await expect(root).toHaveClass(/cat-mode/)
  const style = await root.evaluate((el) => {
    const cs = getComputedStyle(el)
    return { bg: cs.backgroundColor, image: cs.backgroundImage }
  })
  expect(style.bg).toMatch(/rgba\(0, 0, 0, 0\)|transparent/)
  expect(style.image).toContain("MEOW")
  expect(style.image).toContain("rgba(15,23,42,0.08)")
  expect(errors.problems).toEqual([])
})
