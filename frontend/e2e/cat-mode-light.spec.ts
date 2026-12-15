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
  for (const surface of ["header", "main", "aside"]) {
    await expect(root.locator(surface).first()).toHaveCSS("background-color", "rgba(0, 0, 0, 0)")
  }
  expect(errors.problems).toEqual([])
})

test("cat mode keeps the dark theme background and white pattern", async ({ page }) => {
  await page.goto("/")
  await expect(page.getByText("Alpha Server").first()).toBeVisible()
  await page.getByTitle("Meow").click()
  const root = page.locator("div.h-screen").first()
  await expect(root).toHaveClass(/cat-mode/)
  await expect(root).toHaveCSS("background-color", "rgb(36, 36, 36)")
  expect(await root.evaluate(el => getComputedStyle(el).backgroundImage)).toContain("rgba(255,255,255,0.06)")
})

test("light mode without cat mode keeps solid surfaces", async ({ page }) => {
  await page.goto("/")
  await expect(page.getByText("Alpha Server").first()).toBeVisible()
  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "light"))
  const root = page.locator("div.h-screen").first()
  await expect(root).not.toHaveClass(/cat-mode/)
  await expect(root).toHaveCSS("background-image", "none")
  await expect(root).toHaveCSS("background-color", "rgb(255, 255, 255)")
  await expect(root.locator("header").first()).toHaveCSS("background-color", "rgb(241, 245, 249)")
  await expect(root.locator("main").first()).toHaveCSS("background-color", "rgb(255, 255, 255)")
  await expect(root.locator("aside").first()).toHaveCSS("background-color", "rgb(255, 255, 255)")
})
