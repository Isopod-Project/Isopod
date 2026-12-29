import { test, expect } from "./fixtures"

for (const theme of ["dark", "light"]) {
  test(`the cat button matches Refresh and shows when cat mode is on (${theme})`, async ({ page }) => {
    await page.goto("/")
    await expect(page.getByText("Alpha Server").first()).toBeVisible()
    await page.evaluate((t) => document.documentElement.setAttribute("data-theme", t), theme)
    const cat = page.getByRole("button", { name: "Meow", exact: true })
    const refresh = page.getByRole("button", { name: "Refresh", exact: true })
    const background = () => cat.evaluate((e) => getComputedStyle(e).backgroundColor)

    for (const width of [1600, 1280, 800]) {
      await page.setViewportSize({ width, height: 800 })
      await page.waitForTimeout(500) // The header settles after a resize
      await expect(cat).toHaveAttribute("aria-pressed", "false")
      const [off, other] = [await cat.boundingBox(), await refresh.boundingBox()]
      expect([off!.y, off!.height]).toEqual([other!.y, other!.height])
      await cat.click()
      await expect(cat).toHaveAttribute("aria-pressed", "true")
      await page.mouse.move(0, 400)
      // Not mid-press, when it's a little smaller
      await expect.poll(() => cat.boundingBox()).toEqual(off)
      expect(await refresh.boundingBox()).toEqual(other)
      await cat.click()
    }

    await expect(cat).toHaveAttribute("aria-pressed", "false")
    await cat.hover()
    await page.waitForTimeout(300)
    const hovered = await background()
    await cat.click()
    await page.mouse.move(0, 400)
    await page.waitForTimeout(300)
    expect(await background()).not.toBe(hovered)
    expect(await background()).not.toBe("rgba(0, 0, 0, 0)")
  })
}

test("the cat button works from the keyboard and keeps still with reduced motion", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" })
  await page.goto("/")
  const cat = page.getByRole("button", { name: "Meow", exact: true })
  await page.getByRole("button", { name: "Refresh", exact: true }).focus()
  await page.keyboard.press("Shift+Tab")
  await expect(cat).toBeFocused()
  await expect(cat).toHaveCSS("outline-style", "solid")
  await page.keyboard.press("Space")
  await expect(cat).toHaveAttribute("aria-pressed", "true")
  await expect(cat.locator("svg")).toHaveCSS("animation-name", "none")
})
