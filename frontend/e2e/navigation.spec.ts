import { test, expect, MOCK_INSTANCES } from "./fixtures"

test.describe("Top navigation bar", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/")
    await expect(page.getByText("Alpha Server").first()).toBeVisible()
  })

  test("renders the instance list from the backend", async ({ page, errors }) => {
    for (const inst of MOCK_INSTANCES) {
      await expect(page.getByRole("main").getByText(inst.name)).toBeVisible()
    }
    expect(errors.problems).toEqual([])
  })

  test("Refresh button re-requests the instance list", async ({ page }) => {
    const requests: string[] = []
    page.on("request", (req) => {
      if (req.url().includes("/api/instances") && req.method() === "GET") requests.push(req.url())
    })
    await page.getByRole("button", { name: /Refresh/ }).click()
    await expect.poll(() => requests.length).toBeGreaterThan(0)
  })

  test("shows overall CPU and RAM usage in the top bar", async ({ page }) => {
    // Totals are hidden below 1366px to keep the top bar from wrapping.
    await page.setViewportSize({ width: 1440, height: 720 })
    const totals = page.getByTestId("resource-totals")
    await expect(totals).toContainText("12.5%")
    await expect(totals).toContainText("3.0/16 GB")
  })

  test("Settings button opens the Application Settings modal", async ({ page }) => {
    await page.getByRole("button", { name: /^Settings$/ }).click()
    await expect(page.getByText("Application Settings")).toBeVisible()
  })

  test("Add Instance button opens the Add modal", async ({ page }) => {
    await page.getByRole("button", { name: /Add Instance/ }).click()
    await expect(page.getByRole("button", { name: /Custom Instance|Custom/ }).first()).toBeVisible()
  })

  test("All Files button opens the global file browser", async ({ page }) => {
    await page.getByRole("button", { name: "All Files" }).click()
    await expect(page.getByRole("button", { name: "All Files" })).toBeVisible()
  })

  test("The browser of all files survives a response without a path", async ({ page, errors }) => {
    await page.route("**/api/files?**", (route) =>
      route.fulfill({ json: { items: [{ name: "alpha", is_dir: true, size: 0, modified: 0, ext: "" }] } }),
    )
    await page.getByRole("button", { name: "All Files" }).click()
    await expect(page.getByText("alpha", { exact: true })).toBeVisible()
    expect(errors.problems).toEqual([])
  })
})

test.describe("Application Settings", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/")
    await expect(page.getByText("Alpha Server").first()).toBeVisible()
    await page.getByRole("button", { name: /^Settings$/ }).click()
    await expect(page.getByText("Application Settings")).toBeVisible()
  })

  test("sidebar switches between preference tabs", async ({ page, errors }) => {
    await page.getByRole("button", { name: "Appearance", exact: true }).click()
    await expect(page.getByText("Customize the look and feel of Isopod.")).toBeVisible()
    await page.getByRole("button", { name: "Language", exact: true }).click()
    await page.getByRole("button", { name: "General", exact: true }).click()
    expect(errors.problems).toEqual([])
  })

  test("theme buttons update the data-theme attribute", async ({ page }) => {
    await page.getByRole("button", { name: "Appearance", exact: true }).click()
    await page.getByRole("button", { name: /Light Mode/ }).click()
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light")
    await page.getByRole("button", { name: /Dark Mode/ }).click()
    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark")
  })

  test("Same as Device follows the device while the page is open, and on the login page (#336)", async ({ page }) => {
    const html = page.locator("html")
    await page.emulateMedia({ colorScheme: "light" })
    await expect(html).toHaveAttribute("data-theme", "dark") // Dark is a choice, not the device's
    await page.getByRole("button", { name: "Appearance", exact: true }).click()
    const system = page.getByRole("button", { name: "Same as Device" })
    await system.click()
    await expect(system).toHaveAttribute("aria-pressed", "true")
    await expect(html).toHaveAttribute("data-theme", "light")
    await page.emulateMedia({ colorScheme: "dark" })
    await expect(html).toHaveAttribute("data-theme", "dark")
    await page.emulateMedia({ colorScheme: "light" })
    await expect(html).toHaveAttribute("data-theme", "light")

    await page.route("**/api/settings", (route) => route.request().method() === "PUT" ? route.fulfill({ json: {} }) : route.fallback())
    await page.getByRole("button", { name: "Save Settings" }).click()
    await expect(page.getByText("Settings saved.")).toBeVisible()
    await page.route("**/api/auth/status", (route) => route.fulfill({ json: { setup_required: false, authenticated: false, username: null } }))
    await page.reload()
    await expect(page.locator("input[type=password]")).toBeVisible()
    await expect(html).toHaveAttribute("data-theme", "light")
    await page.emulateMedia({ colorScheme: "dark" })
    await expect(html).toHaveAttribute("data-theme", "dark")
  })

  test("close button dismisses the modal", async ({ page }) => {
    await page.locator(".z-\\[110\\]").locator("button:has(svg.lucide-x)").first().click()
    await expect(page.getByText("Application Settings")).toBeHidden()
  })
})
