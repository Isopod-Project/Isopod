import { test, expect } from "./fixtures"

// The file in development, and built into the CSS or under a hashed name in production
const PATTERN = /cat-pattern|data:image\/svg/

test("cat-mode pattern is visible in Light Mode", async ({ page, errors }) => {
  await page.goto("/")
  await expect(page.getByText("Alpha Server").first()).toBeVisible()
  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "light"))
  await page.getByTitle("Meow").click()
  const root = page.locator("div.h-dvh").first()
  await expect(root).toHaveClass(/cat-mode/)
  const style = await root.evaluate((el) => {
    const cs = getComputedStyle(el)
    return { bg: cs.backgroundColor, image: cs.backgroundImage }
  })
  expect(style.bg).toMatch(/rgba\(0, 0, 0, 0\)|transparent/)
  expect(style.image).toMatch(PATTERN)
  // It's only behind the main area: the header and the side panel cover it
  await expect(root.locator("main").first()).toHaveCSS("background-color", "rgba(0, 0, 0, 0)")
  await expect(root.locator("header").first()).toHaveCSS("background-color", "rgb(241, 245, 249)")
  await expect(root.locator("aside").first()).toHaveCSS("background-color", "rgb(255, 255, 255)")
  expect(errors.problems).toEqual([])
})

test("cat mode keeps the dark theme background and shows the pattern", async ({ page }) => {
  await page.goto("/")
  await expect(page.getByText("Alpha Server").first()).toBeVisible()
  await page.getByTitle("Meow").click()
  const root = page.locator("div.h-dvh").first()
  await expect(root).toHaveClass(/cat-mode/)
  await expect(root).toHaveCSS("background-color", "rgb(36, 36, 36)")
  expect(await root.evaluate(el => getComputedStyle(el).backgroundImage)).toMatch(PATTERN)
  await expect(root.locator("main").first()).toHaveCSS("background-color", "rgba(0, 0, 0, 0)")
  await expect(root.locator("header").first()).toHaveCSS("background-color", "rgb(51, 51, 51)")
  await expect(root.locator("aside").first()).toHaveCSS("background-color", "rgb(36, 36, 36)")
})

test("light mode without cat mode keeps solid surfaces", async ({ page }) => {
  await page.goto("/")
  await expect(page.getByText("Alpha Server").first()).toBeVisible()
  await page.evaluate(() => document.documentElement.setAttribute("data-theme", "light"))
  const root = page.locator("div.h-dvh").first()
  await expect(root).not.toHaveClass(/cat-mode/)
  await expect(root).toHaveCSS("background-image", "none")
  await expect(root).toHaveCSS("background-color", "rgb(255, 255, 255)")
  await expect(root.locator("header").first()).toHaveCSS("background-color", "rgb(241, 245, 249)")
  await expect(root.locator("main").first()).toHaveCSS("background-color", "rgb(255, 255, 255)")
  await expect(root.locator("aside").first()).toHaveCSS("background-color", "rgb(255, 255, 255)")
})
