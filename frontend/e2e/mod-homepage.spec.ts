import { test, expect } from "./fixtures"

test.describe("Mod homepage URL validation and window isolation (#220)", () => {
  test.beforeEach(async ({ page }) => {
    await page.addInitScript(() => {
      const opened: Array<{ url: unknown; target: unknown; features: unknown }> = []
      ;(window as unknown as Record<string, unknown>).__openedWindows = opened
      window.open = ((url?: string | URL, target?: string, features?: string) => {
        opened.push({ url, target, features })
        return null
      }) as typeof window.open
    })

    const mods = [
      {
        filename: "good-mod.jar",
        id: "good-mod",
        name: "Good Mod",
        version: "1.0.0",
        enabled: true,
        size: 1024,
        modified: 0,
        modified_str: "2026-10-01",
        url: "https://example.com/good-mod",
        provider: "local",
        source: "file",
      },
      {
        filename: "disabled-good.jar.disabled",
        id: "disabled-good",
        name: "Disabled Good Mod",
        version: "1.0.0",
        enabled: false,
        size: 1024,
        modified: 0,
        modified_str: "2026-10-01",
        url: "http://example.org/disabled-good",
        provider: "local",
        source: "file",
      },
      {
        filename: "bad-scheme.jar",
        id: "bad-scheme",
        name: "Bad Scheme Mod",
        version: "1.0.0",
        enabled: true,
        size: 1024,
        modified: 0,
        modified_str: "2026-10-01",
        url: "javascript:alert(1)",
        provider: "local",
        source: "file",
      },
      {
        filename: "bad-disabled.jar.disabled",
        id: "bad-disabled",
        name: "Bad Disabled Mod",
        version: "1.0.0",
        enabled: false,
        size: 1024,
        modified: 0,
        modified_str: "2026-10-01",
        url: "data:text/html,<script>alert(1)</script>",
        provider: "local",
        source: "file",
      },
    ]

    await page.route("**/api/instances/*/mods", (route) => route.fulfill({ json: mods }))
    await page.goto("/")
    await page.getByText("Alpha Server").first().click()
    await page.getByRole("button", { name: "Edit" }).first().click()
    await page.getByRole("button", { name: "Mods", exact: true }).click()
    await expect(page.getByRole("row", { name: /Good Mod/ })).toBeVisible()
  })

  const row = (page: import("@playwright/test").Page, name: string) =>
    page.getByRole("row", { name: new RegExp(name) })

  test("both View Homepage actions open HTTP/HTTPS URLs with noopener,noreferrer and disable unsupported schemes", async ({ page }) => {
    // Enabled valid HTTPS mod via sidebar button
    await row(page, "Good Mod").click()
    const sidebarButton = page.getByRole("button", { name: "View Homepage" })
    await expect(sidebarButton).toBeEnabled()
    await sidebarButton.click()

    // Disabled valid HTTP mod via right-click context menu
    await row(page, "Disabled Good Mod").click({ button: "right" })
    const menu = page.getByRole("menu")
    const menuButton = menu.getByRole("button", { name: "View Homepage" })
    await expect(menuButton).toBeEnabled()
    await menuButton.click()

    // Unsupported schemes (both enabled and disabled) disable both actions
    for (const modName of ["Bad Scheme Mod", "Bad Disabled Mod"]) {
      await row(page, modName).click()
      await expect(page.getByRole("button", { name: "View Homepage" })).toBeDisabled()
      await row(page, modName).click({ button: "right" })
      await expect(page.getByRole("menu").getByRole("button", { name: "View Homepage" })).toBeDisabled()
      await page.keyboard.press("Escape")
    }

    const opened = await page.evaluate(() => (window as unknown as Record<string, unknown>).__openedWindows)
    expect(opened).toEqual([
      { url: "https://example.com/good-mod", target: "_blank", features: "noopener,noreferrer" },
      { url: "http://example.org/disabled-good", target: "_blank", features: "noopener,noreferrer" },
    ])
  })
})
