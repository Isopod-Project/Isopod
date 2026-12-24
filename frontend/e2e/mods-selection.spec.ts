import { test, expect } from "./fixtures"

const mod = (name: string, enabled = true) => ({
  filename: `${name.toLowerCase().replace(" ", "")}.jar${enabled ? "" : ".disabled"}`,
  id: name.toLowerCase().replace(" ", ""),
  name,
  version: "1.0",
  enabled,
  size: 1024,
  modified: 0,
  modified_str: "2026-10-01",
  source: "local",
})

test("old mods that are zip files have clean names and versions", async ({ page }) => {
  const zip = (filename: string, name: string) => ({ ...mod(name), filename, version: "-", name, id: filename })
  await page.route("**/api/instances/*/mods", (route) => route.fulfill({
    json: [zip("RedPowerCore-2.0pr6.zip", "RedPowerCore.zip"), zip("Lite_1.2.litemod.disabled", "Lite.litemod.disabled"), zip("[1.4.7]Core.zip", "[1.4.7]Core")],
  }))
  await page.goto("/")
  await page.getByText("Alpha Server").first().click()
  await page.getByRole("button", { name: "Edit" }).first().click()
  await page.getByRole("button", { name: "Mods", exact: true }).click()
  await expect(page.getByRole("row", { name: /RedPowerCore\b(?!\.zip).*2\.0pr6(?!\.zip)/ })).toBeVisible()
  await expect(page.getByRole("row", { name: /Lite\b(?!\.litemod).*1\.2(?!\.litemod)/ })).toBeVisible()
  await expect(page.getByRole("row", { name: "[1.4.7]Core" })).toBeVisible()
})

test.describe("Mods tab multi-selection", () => {
  let toggled: { filename: string; enabled: boolean }[]
  let deleted: string[]

  test.beforeEach(async ({ page }) => {
    toggled = []
    deleted = []
    let mods = [mod("Apple Mod"), mod("Banana Mod"), mod("Cherry Mod", false), mod("Damson Mod")]

    await page.route("**/api/instances/*/mods", (route) => route.fulfill({ json: mods }))
    await page.route("**/api/instances/*/mods/toggle", (route) => {
      const body = route.request().postDataJSON()
      toggled.push({ filename: body.filename, enabled: body.enabled })
      mods = mods.map((m) =>
        m.filename === body.filename
          ? { ...m, enabled: body.enabled, filename: m.filename.replace(/\.disabled$/, "") + (body.enabled ? "" : ".disabled") }
          : m,
      )
      return route.fulfill({ json: { ok: true } })
    })
    await page.route("**/api/instances/*/mods/delete", (route) => {
      const body = route.request().postDataJSON()
      deleted.push(body.filename)
      mods = mods.filter((m) => m.filename !== body.filename)
      return route.fulfill({ json: { ok: true } })
    })

    await page.goto("/")
    await page.getByText("Alpha Server").first().click()
    await page.getByRole("button", { name: "Edit" }).first().click()
    await page.getByRole("button", { name: "Mods", exact: true }).click()
    await expect(row(page, "Damson Mod")).toBeVisible()
  })

  const row = (page: import("@playwright/test").Page, name: string) => page.getByRole("row", { name: new RegExp(name) })

  test("ctrl+click and shift+click build a selection", async ({ page, errors }) => {
    await row(page, "Apple Mod").click()
    await row(page, "Cherry Mod").click({ modifiers: ["Shift"] })
    await expect(page.getByTestId("mod-selection-count")).toContainText("3 mods selected")

    await row(page, "Banana Mod").click({ modifiers: ["ControlOrMeta"] })
    await expect(page.getByTestId("mod-selection-count")).toContainText("2 mods selected")
    await expect(row(page, "Banana Mod")).toHaveAttribute("aria-selected", "false")
    await expect(row(page, "Cherry Mod")).toHaveAttribute("aria-selected", "true")

    await page.keyboard.press("Escape")
    await expect(page.locator('tr[aria-selected="true"]')).toHaveCount(0)
    expect(errors.problems).toEqual([])
  })

  test("a mod's menu opens from a button, and the list's shortcuts wait until it's closed", async ({ page }) => {
    await page.getByRole("button", { name: "Actions for Apple Mod" }).press("Enter")
    const menu = page.getByRole("menu", { name: "Mod actions" })
    await expect(menu).toContainText("1 mod selected")
    await page.keyboard.press("ControlOrMeta+a")
    await page.keyboard.press("Delete")
    await expect(menu).toContainText("1 mod selected")
    await expect(page.getByRole("alertdialog")).toHaveCount(0)
    await page.keyboard.press("Escape")
    await expect(page.getByRole("button", { name: "Actions for Apple Mod" })).toBeFocused()
    await page.keyboard.press("ControlOrMeta+a")
    await expect(page.getByTestId("mod-selection-count")).toContainText("4 mods selected")
  })

  test("ctrl+a selects only mods matching the search filter", async ({ page }) => {
    await row(page, "Apple Mod").click()
    await page.keyboard.press("ControlOrMeta+a")
    await expect(page.getByTestId("mod-selection-count")).toContainText("4 mods selected")

    await page.locator('input[type="text"]').last().fill("e")
    await expect(row(page, "Banana Mod")).toHaveCount(0)
    // Hidden mods drop out of the selection
    await expect(page.getByTestId("mod-selection-count")).toContainText("2 mods selected")

    await row(page, "Apple Mod").click()
    await expect(page.getByTestId("mod-selection-count")).toHaveCount(0)
    await page.keyboard.press("ControlOrMeta+a")
    await expect(page.getByTestId("mod-selection-count")).toContainText("2 mods selected")
  })

  test("batch disable and enable act only on mods that need it", async ({ page }) => {
    await row(page, "Apple Mod").click()
    await page.keyboard.press("ControlOrMeta+a")

    await page.getByRole("button", { name: "Disable (3)" }).click()
    await expect.poll(() => toggled.length).toBe(3)
    expect(toggled.every((t) => !t.enabled)).toBe(true)
    expect(toggled.map((t) => t.filename)).not.toContain("cherrymod.jar.disabled")

    // Selection survives the filename change to .disabled
    await expect(page.getByRole("button", { name: "Enable (4)" })).toBeEnabled()
    await page.getByRole("button", { name: "Enable (4)" }).click()
    await expect.poll(() => toggled.length).toBe(7)
  })

  test("batch remove asks once and deletes every selected mod", async ({ page }) => {
    await row(page, "Apple Mod").click()
    await row(page, "Damson Mod").click({ modifiers: ["ControlOrMeta"] })

    await page.getByRole("button", { name: "Remove (2)" }).click()
    await expect(page.getByText("Are you sure you want to remove 2 mods?")).toBeVisible()
    await page.getByRole("alertdialog").getByRole("button", { name: "Remove", exact: true }).click()

    await expect(row(page, "Apple Mod")).toHaveCount(0)
    await expect(row(page, "Damson Mod")).toHaveCount(0)
    await expect(row(page, "Banana Mod")).toBeVisible()
    expect(deleted.sort()).toEqual(["applemod.jar", "damsonmod.jar"])
  })

  test("right-click opens the mod menu and applies its batch action", async ({ page }) => {
    await row(page, "Cherry Mod").click({ button: "right" })
    await expect(page.getByRole("menu")).toBeVisible()
    await expect(row(page, "Cherry Mod")).toHaveAttribute("aria-selected", "true")
    await expect(page.locator('tr[aria-selected="true"]')).toHaveCount(1)
    await page.keyboard.press("Escape")
    await expect(page.getByRole("menu")).toHaveCount(0)

    await row(page, "Apple Mod").click()
    await row(page, "Banana Mod").click({ modifiers: ["ControlOrMeta"] })
    await row(page, "Apple Mod").click({ button: "right" })

    const menu = page.getByRole("menu")
    await expect(menu).toBeVisible()
    await expect(menu.getByRole("menuitem", { name: "Disable (2)" })).toBeVisible()
    await expect(menu.getByRole("menuitem", { name: "Remove (2)" })).toBeVisible()
    await expect(menu.getByRole("menuitem", { name: "View Homepage" })).toBeDisabled()

    await menu.getByRole("menuitem", { name: "Disable (2)" }).click()
    await expect.poll(() => toggled.length).toBe(2)
    expect(toggled.every((t) => !t.enabled)).toBe(true)
    await expect(menu).toHaveCount(0)
  })
})
