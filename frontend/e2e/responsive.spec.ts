import { test, expect, MOCK_SETTINGS } from "./fixtures"
import type { Locator, Page } from "@playwright/test"

// Narrow windows (#98) and phones (#99)
const EDIT_TABS = ["Console", "Versions", "Loaders", "Files", "World", "Server Settings", "Backups", "Mods", "Resource Packs", "Configuration", "User Management", "Notes"]
const SETTINGS_TABS = ["General", "Appearance", "Server Defaults", "Updates", "Account", "Diagnostics", "Advanced"]

const tile = (page: Page, name: string) => page.getByTestId("server-tile").filter({ hasText: name })
const panel = (page: Page) => page.getByRole("complementary")

async function open(page: Page, width: number, height: number, layout = "instance") {
  await page.setViewportSize({ width, height })
  await page.route("**/api/settings", (route) => route.fulfill({ json: { ...MOCK_SETTINGS, layout } }))
  await page.route("**/api/instances/*/files?**", (route) => route.fulfill({ json: { path: ".", items: [
    { name: "world", is_dir: true, size: 0, modified: 0, ext: "" }, { name: "a-file-with-quite-a-long-name-in-it.properties", is_dir: false, size: 1200, modified: 0, ext: ".properties" },
  ] } }))
  await page.goto("/")
  await expect(tile(page, "Beta Server")).toBeVisible()
  // Fonts differ between systems, and Linux has wider ones
  await page.addStyleTag({ content: "* { letter-spacing: 0.4px !important }" })
}

/** Visible buttons and fields that are partly off the screen, apart from in rows and tables that scroll sideways */
const cutOff = (page: Page) => page.evaluate(() => {
  const sideways = (e: Element | null): boolean => !!e && (["auto", "scroll"].includes(getComputedStyle(e).overflowX) && e.scrollWidth > e.clientWidth || sideways(e.parentElement))
  return [...document.querySelectorAll("button, input, select, textarea")].filter((e) => {
    const { left, right, width } = e.getBoundingClientRect()
    return width > 1 && (left < -1 || right > window.innerWidth + 1) && !sideways(e)
  }).map((e) => e.outerHTML.slice(0, 160))
})

const expectToFit = async (page: Page) => {
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(page.viewportSize()!.width)
  expect(await cutOff(page)).toEqual([])
}

/** Buttons and fields that something else covers or cuts off, also after scrolling to them */
const unreachable = (area: Locator) => area.evaluate((root) => [...root.querySelectorAll<HTMLElement>("button:not(:disabled), select, input:not([type=file])")].filter((e) => {
  if (e.getClientRects().length === 0 || e.matches(".sr-only, .sr-only *")) return false
  e.scrollIntoView({ block: "center", inline: "center" })
  const { left, top, width, height } = e.getBoundingClientRect()
  const hit = document.elementFromPoint(left + width / 2, top + height / 2)
  return !hit || !(e.contains(hit) || hit.contains(e) || e.closest("label")?.contains(hit))
}).map((e) => e.outerHTML.slice(0, 160)))

const height = async (target: Locator) => (await target.boundingBox())!.height

for (const [width, tall] of [[360, 740], [430, 932], [768, 1024], [900, 1400], [1366, 768]]) {
  test(`everything fits at ${width}x${tall}`, async ({ page }) => {
    test.slow()
    await open(page, width, tall)
    const bar = page.getByRole("banner")
    await expect(bar.getByTestId("resource-totals")).toBeInViewport()
    // One line of text at most in each button
    for (const button of await bar.getByRole("button").all()) expect(await height(button)).toBeLessThan(48)
    await expectToFit(page)

    await tile(page, "Alpha Server").click()
    await expect(panel(page).getByRole("heading", { name: "Alpha Server" })).toBeInViewport()
    await expectToFit(page)

    await panel(page).getByRole("button", { name: "Edit", exact: true }).click()
    const dialog = page.getByRole("dialog")
    for (const name of EDIT_TABS) {
      const tab = dialog.getByRole("button", { name, exact: true }).first()
      await tab.click()
      await expect(tab).toHaveAttribute("aria-current", "page")
      await expect(tab).toBeInViewport({ ratio: 0.9 })
      await expectToFit(page)
    }
    await page.keyboard.press("Escape")
    await expect(dialog).toHaveCount(0)
    if (width < 768) await panel(page).getByTitle("Close", { exact: true }).click()

    await page.getByRole("button", { name: "Settings", exact: true }).click()
    for (const name of SETTINGS_TABS) {
      await dialog.getByRole("button", { name, exact: true }).click()
      await expectToFit(page)
    }
    await page.keyboard.press("Escape")

    await page.getByRole("button", { name: "Add Instance" }).first().click()
    await page.getByPlaceholder("e.g. My Modded World").fill("New one")
    await expectToFit(page)
    await page.getByRole("button", { name: "Next" }).click()
    await expect(page.getByRole("button", { name: "Create Instance" })).toBeInViewport()
    await expectToFit(page)
  })

  test(`console view fits at ${width}x${tall}`, async ({ page }) => {
    await open(page, width, tall, "console").catch(() => {}) // Without tiles when a server is already open
    if (await tile(page, "Alpha Server").isVisible()) await tile(page, "Alpha Server").click()
    await expect(page.getByTestId("console-output")).toBeInViewport()
    expect(await height(page.getByTestId("console-output"))).toBeGreaterThan(150)
    await expect(page.getByRole("button", { name: "Send" })).toBeInViewport()
    for (const name of ["Mods", "Files", "Backups"]) {
      await page.getByRole("tab", { name }).click()
      await expect(page.getByRole("tab", { name })).toBeInViewport({ ratio: 0.9 })
      await expectToFit(page)
    }
  })
}

// Phones held sideways, or with the keyboard open
for (const [width, tall] of [[390, 500], [844, 390]]) {
  test(`every control can be reached at ${width}x${tall}`, async ({ page }) => {
    test.slow()
    await open(page, width, tall)
    await tile(page, "Alpha Server").click()
    expect(await unreachable(panel(page))).toEqual([])
    await panel(page).getByRole("button", { name: "Edit", exact: true }).click()
    const dialog = page.getByRole("dialog")
    for (const name of EDIT_TABS) {
      await dialog.getByRole("button", { name, exact: true }).first().click()
      await expectToFit(page)
      expect(await unreachable(dialog), name).toEqual([])
    }
    await page.keyboard.press("Escape")
    await expect(dialog).toHaveCount(0)
    await page.keyboard.press("Escape")
    await expect(panel(page)).toBeHidden()

    await page.getByRole("button", { name: "Settings", exact: true }).click()
    for (const name of SETTINGS_TABS) {
      await dialog.getByRole("button", { name, exact: true }).click()
      expect(await unreachable(dialog), name).toEqual([])
    }
    await page.keyboard.press("Escape")

    await page.getByRole("button", { name: "Add Instance" }).first().click()
    for (const name of ["Import", "Modrinth", "CurseForge", "Custom"]) {
      await dialog.getByRole("button", { name, exact: true }).click()
      expect(await unreachable(dialog), name).toEqual([])
    }
    const version = dialog.getByText("1.21.1", { exact: true })
    await version.scrollIntoViewIfNeeded()
    await expect(version).toBeInViewport({ ratio: 1 })
    await page.getByPlaceholder("e.g. My Modded World").fill("New one")
    await page.getByRole("button", { name: "Next" }).click()
    expect(await unreachable(dialog)).toEqual([])
  })

  test(`the console can be read and used at ${width}x${tall}`, async ({ page }) => {
    await open(page, width, tall, "console")
    await tile(page, "Alpha Server").click()
    const output = page.getByTestId("console-output")
    await output.scrollIntoViewIfNeeded()
    expect(await height(output)).toBeGreaterThanOrEqual(150)
    expect(await unreachable(page.getByRole("main"))).toEqual([])
  })
}

test.describe("on a phone", () => {
  test.use({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 } })

  test("a server is started, looked at and renamed with taps", async ({ page }) => {
    let started = false
    await page.route("**/api/instances/alpha/start", (route) => { started = true; return route.fulfill({ json: { status: "started" } }) })
    await open(page, 390, 844)
    // No server is selected by itself, because its panel covers the list
    await expect(panel(page)).toBeHidden()

    await tile(page, "Alpha Server").tap()
    const box = (await panel(page).boundingBox())!
    expect(box.width).toBeGreaterThanOrEqual(389)
    const start = panel(page).getByRole("button", { name: "Start", exact: true })
    expect(await height(start)).toBeGreaterThanOrEqual(40)
    await start.tap()
    await expect.poll(() => started).toBe(true)

    await panel(page).getByTitle("Close", { exact: true }).tap()
    await expect(panel(page)).toBeHidden()

    // What needs a right-click with a mouse
    const actions = page.getByRole("button", { name: "Actions for Beta Server" })
    expect(await height(actions)).toBeGreaterThanOrEqual(40)
    await actions.tap()
    const rename = page.getByRole("menuitem", { name: "Rename" })
    await expect(rename).toBeVisible()
    // The servers stay in view behind the menu
    await expect(panel(page)).toBeHidden()
    expect(await height(rename)).toBeGreaterThanOrEqual(40)
    await rename.tap()
    await expect(page.getByRole("alertdialog")).toBeVisible()
    await expectToFit(page)
  })

  for (const item of ["Edit...", "Files"]) {
    test(`${item} in a server's menu opens that server`, async ({ page }) => {
      await open(page, 390, 844)
      await page.getByRole("button", { name: "Actions for Beta Server" }).tap()
      await page.getByRole("menuitem", { name: item, exact: true }).tap()
      await expect(page.getByRole("dialog")).toContainText("Editing: Beta Server")
      if (item === "Files") await expect(page.getByRole("dialog")).toContainText("a-file-with-quite-a-long-name-in-it.properties")
    })
  }

  test("the open panel is like a window: Tab stays in it, Escape closes it, and nothing shows through", async ({ page }) => {
    await open(page, 390, 844)
    await page.getByTitle("Meow").tap()
    await tile(page, "Alpha Server").focus()
    await page.keyboard.press("Enter")
    await expect(panel(page)).toBeVisible()
    for (let i = 0; i < 25; i++) {
      await page.keyboard.press("Tab")
      expect(await panel(page).evaluate((e) => e.contains(document.activeElement))).toBe(true)
    }
    expect(await panel(page).evaluate((e) => getComputedStyle(e).backgroundColor)).not.toMatch(/, 0\)|transparent/)
    await page.keyboard.press("Escape")
    await expect(panel(page)).toBeHidden()
    await expect(tile(page, "Alpha Server")).toBeFocused()
  })

  test("the walkthrough closes the panel for what's behind it", async ({ page }) => {
    await open(page, 390, 844)
    await page.getByRole("button", { name: "Settings", exact: true }).tap()
    await page.getByRole("button", { name: "Replay" }).tap()
    const card = page.getByRole("dialog", { name: /.*/ }).last()
    for (const title of ["Add a server", "Your servers", "Start and stop", "Edit a server", "Settings", "Help"]) {
      await expect(card.getByText(title, { exact: true })).toBeVisible()
      if (title === "Start and stop" || title === "Edit a server") await expect(panel(page)).toBeVisible()
      else await expect(panel(page)).toBeHidden()
      await card.getByRole("button", { name: /^(Next|Done|Finish)/ }).tap()
    }
  })

  test("Save Changes shows up once there is something to save", async ({ page }) => {
    await open(page, 390, 844)
    await tile(page, "Alpha Server").tap()
    await panel(page).getByRole("button", { name: "Edit", exact: true }).tap()
    const dialog = page.getByRole("dialog")
    await dialog.getByRole("button", { name: "Configuration", exact: true }).tap()
    const save = dialog.getByRole("button", { name: "Save Changes" })
    await expect(save).toBeHidden()
    await dialog.getByLabel("Restart automatically").selectOption("never")
    await expect(save).toBeInViewport()
    await expectToFit(page)
  })
})

for (const [width, tall] of [[900, 700], [1100, 390]]) {
  test(`the lists of a new server have room at ${width}x${tall}`, async ({ page }) => {
    await open(page, width, tall)
    await page.getByRole("button", { name: "Add Instance" }).first().click()
    const versions = page.getByRole("radiogroup", { name: "Minecraft version" })
    expect(await height(versions)).toBeGreaterThan(80)
    await versions.getByText("1.21.1", { exact: true }).click()
    await expect(versions.getByText("1.21.1", { exact: true })).toBeInViewport({ ratio: 1 })
    const note = page.getByText("Vanilla does not require a mod loader.")
    await note.scrollIntoViewIfNeeded()
    await expect(note).toBeInViewport({ ratio: 1 })

    await page.getByRole("button", { name: "BEDROCK", exact: true }).click()
    const bedrock = page.getByRole("heading", { name: "Bedrock Version" }).locator("..")
    expect(await height(bedrock)).toBeGreaterThan(200)
  })
}

test("a wide window that's very low shows the servers, not an empty panel", async ({ page }) => {
  await open(page, 1100, 390)
  await expect(panel(page)).toBeHidden()
  await tile(page, "Beta Server").click()
  await expect(panel(page)).toContainText("Beta Server")
})

test("making the window narrow leaves an open window on top of the panel", async ({ page }) => {
  await open(page, 900, 900)
  await panel(page).getByRole("button", { name: "Edit", exact: true }).click()
  const editor = page.getByRole("dialog")
  await expect(editor).toBeVisible()
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(panel(page)).toHaveCSS("position", "absolute")
  for (let i = 0; i < 3; i++) {
    await page.keyboard.press("Tab")
    expect(await editor.evaluate((e) => e.contains(document.activeElement))).toBe(true)
  }
  await page.keyboard.press("Escape")
  await expect(editor).toHaveCount(0)
  await expect(panel(page)).toBeVisible()
})

for (const width of [768, 1366]) {
  test(`all ways to add a server can be reached at ${width}x480`, async ({ page }) => {
    await open(page, width, 480)
    await page.getByRole("button", { name: "Add Instance" }).first().click()
    expect(await unreachable(page.locator(".modal-nav").first())).toEqual([])
  })
}

test("closing a window leaves the focus in the panel that covers the button that opened it", async ({ page }) => {
  await open(page, 900, 900)
  await page.getByRole("button", { name: "Settings", exact: true }).click()
  await page.setViewportSize({ width: 390, height: 844 })
  await expect(panel(page)).toHaveCSS("position", "absolute")
  await page.keyboard.press("Escape")
  await expect(page.getByRole("dialog")).toHaveCount(0)
  await expect(panel(page)).toBeFocused()
})
