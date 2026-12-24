import { test, expect } from "./fixtures"
import type { Locator, Page } from "@playwright/test"

// Everything here works without touching the mouse (#330)

/** Presses Tab until the control has the focus */
async function tabTo(page: Page, target: Locator, key = "Tab") {
  const isFocused = () => target.evaluate(e => e === document.activeElement).catch(() => false)
  for (let i = 0; i < 80 && !(await isFocused()); i++) await page.keyboard.press(key)
  await expect(target).toBeFocused()
}

const outlineOf = (target: Locator) => target.evaluate(e => getComputedStyle(e).outlineStyle)

/** Controls a screen reader can't say anything useful about */
const unnamed = (page: Page) => page.evaluate(() => {
  const controls = [...document.querySelectorAll<HTMLElement>('button, a[href], input:not([type="hidden"]), select, textarea, [role="switch"], [role="checkbox"], [role="radio"]')]
  return controls.filter(e => {
    if (e.getClientRects().length === 0) return false
    const by = e.getAttribute("aria-labelledby")
    const labels = [...((e as HTMLInputElement).labels ?? [])].map(l => l.textContent).join("")
    const text = e.matches("input, select, textarea") ? "" : e.textContent
    const image = e.querySelector("img[alt]")?.getAttribute("alt")
    const name = [e.getAttribute("aria-label"), by && document.getElementById(by)?.textContent, labels, text, image, e.title, e.getAttribute("placeholder")]
    // "×" and the like aren't names
    return !name.some(n => /[\p{L}\p{N}]/u.test(n ?? ""))
  }).map(e => e.outerHTML.slice(0, 200))
})

const alpha = (page: Page) => page.getByTestId("server-tile").filter({ hasText: "Alpha Server" })
const aside = (page: Page) => page.locator("aside")

test.beforeEach(async ({ page }) => {
  await page.goto("/")
  await expect(alpha(page)).toBeVisible()
})

test("a server can be selected, started and edited", async ({ page }) => {
  let started = false
  const saved: string[] = []
  await page.route("**/api/instances/alpha/start", route => {
    started = true
    return route.fulfill({ json: { status: "started" } })
  })
  await page.route("**/api/instances/alpha/**", async route => {
    if (route.request().method() !== "PUT") return route.fallback()
    saved.push(route.request().postData() ?? "")
    await new Promise(done => setTimeout(done, 500))
    return route.fulfill({ json: { status: "updated" } })
  })

  await tabTo(page, alpha(page))
  expect(await outlineOf(alpha(page))).toBe("solid")
  await page.keyboard.press("Enter")
  await expect(alpha(page)).toHaveAttribute("aria-pressed", "true")

  await tabTo(page, aside(page).getByRole("button", { name: "Start" }))
  await page.keyboard.press("Enter")
  await expect.poll(() => started).toBe(true)

  const edit = aside(page).getByRole("button", { name: "Edit" })
  await tabTo(page, edit)
  await page.keyboard.press("Enter")
  const window = page.getByRole("dialog", { name: "Editing: Alpha Server" })
  await expect(window).toBeVisible()
  await tabTo(page, window.getByRole("button", { name: "Configuration" }))
  await page.keyboard.press("Enter")
  await expect(window.getByRole("heading", { name: "Configuration" })).toBeVisible()
  const memory = window.getByRole("button", { name: "4G", exact: true })
  await tabTo(page, memory)
  await page.keyboard.press("Enter")

  // The question about unsaved changes takes the focus and gives it back
  await page.keyboard.press("Escape")
  const question = page.getByRole("alertdialog")
  await expect(question).toBeVisible()
  for (let i = 0; i < 4; i++) {
    await page.keyboard.press("Tab")
    expect(await question.evaluate(e => e.contains(document.activeElement))).toBe(true)
  }
  await page.keyboard.press("Escape")
  await expect(question).toHaveCount(0)
  await expect(memory).toBeFocused()

  await tabTo(page, window.getByRole("button", { name: "Save Changes" }), "Shift+Tab")
  await page.keyboard.press("Enter")
  await expect(question.getByRole("button", { name: "Save", exact: true })).toBeFocused()
  await page.keyboard.press("Enter")
  await expect.poll(() => saved.join()).toContain("4G")
  await expect(question).toHaveCount(0)
  // Until it's saved, Escape asks about the changes
  await expect(page.getByText("Saved. Changes apply on next launch.")).toBeVisible()

  await page.keyboard.press("Escape")
  await expect(window).toBeHidden()
  await expect(edit).toBeFocused()
})

test("a server's menu opens from a button, moves with the arrow keys and gives the focus back", async ({ page }) => {
  const button = page.getByRole("main").getByRole("button", { name: "Actions for Alpha Server" })
  await tabTo(page, button)
  await page.keyboard.press("Enter")
  const menu = page.getByRole("menu", { name: "Actions for Alpha Server" })
  await expect(menu.getByRole("menuitem", { name: "Rename" })).toBeFocused()
  await expect(button).toHaveAttribute("aria-expanded", "true")
  await page.keyboard.press("ArrowDown")
  await expect(menu.getByRole("menuitem", { name: "Change Icon" })).toBeFocused()
  await page.keyboard.press("End")
  await expect(menu.getByRole("menuitem", { name: "Delete" })).toBeFocused()
  await page.keyboard.press("ArrowDown")
  await expect(menu.getByRole("menuitem", { name: "Rename" })).toBeFocused()
  await page.keyboard.press("Escape")
  await expect(menu).toBeHidden()
  await expect(button).toBeFocused()

  // A window opened from the menu, whose item is gone by the time it closes
  await page.keyboard.press("Enter")
  await page.keyboard.press("Enter")
  await expect(page.locator("#dialog-input")).toBeFocused()
  await page.keyboard.press("Escape")
  await expect(page.locator("#dialog-input")).toHaveCount(0)
  await expect(button).toBeFocused()

  // The same menu from the side panel
  const more = aside(page).getByRole("button", { name: "More actions for Alpha Server" })
  await tabTo(page, more)
  await page.keyboard.press("Enter")
  await expect(menu).toBeVisible()
  await page.keyboard.press("Tab")
  await expect(menu).toBeHidden()
  await expect(more).toBeFocused()
})

test("the menu stays on screen", async ({ page }) => {
  await page.setViewportSize({ width: 900, height: 490 })
  await page.getByRole("main").getByRole("button", { name: "Actions for Alpha Server" }).click()
  const menu = page.getByRole("menu")
  await expect(menu).toBeVisible()
  await expect.poll(async () => {
    const box = (await menu.boundingBox())!
    return box.y >= 0 && box.y + box.height <= 490 && box.x + box.width <= 900
  }).toBe(true)
})

test("Tab stays inside a window, and Escape gives the focus back", async ({ page }) => {
  const settings = page.getByRole("button", { name: "Settings", exact: true })
  await settings.click()
  const window = page.getByRole("dialog", { name: "Application Settings" })
  await expect(window).toBeFocused()
  const inside = (w: Locator) => w.evaluate(e => e.contains(document.activeElement))
  for (const key of ["Shift+Tab", ...Array(40).fill("Tab")]) {
    await page.keyboard.press(key)
    expect(await inside(window)).toBe(true)
  }

  const refresh = window.getByRole("switch", { name: "Automatic Refresh" })
  const before = await refresh.getAttribute("aria-checked")
  await tabTo(page, refresh)
  await page.keyboard.press("Space")
  await expect(refresh).toHaveAttribute("aria-checked", before === "true" ? "false" : "true")

  await page.keyboard.press("Escape")
  await expect(window).toHaveCount(0)
  await expect(settings).toBeFocused()
})

test("group buttons and the panel's Close show when they have the focus", async ({ page }) => {
  await alpha(page).click()
  const close = aside(page).getByTitle("Close", { exact: true })
  await tabTo(page, close)
  await expect(close).toHaveCSS("opacity", "1")
})

test("files are opened, selected and renamed", async ({ page }) => {
  const entry = (name: string, is_dir = false) => ({ name, is_dir, size: 1, modified: 0, ext: is_dir ? "" : ".txt" })
  await page.route("**/api/instances/alpha/files?**", route => {
    const path = new URL(route.request().url()).searchParams.get("path") || "."
    return route.fulfill({ json: { path, items: path === "." ? [entry("world", true), entry("empty", true), entry("notes.txt")] : path === "world" ? [entry("inside.txt")] : [] } })
  })
  await alpha(page).click()
  await aside(page).getByRole("button", { name: "Files", exact: true }).click()
  const world = page.getByRole("group", { name: /^world, folder/ })
  const notes = page.getByRole("group", { name: /^notes\.txt, file/ })
  await tabTo(page, world)
  await page.keyboard.press("ArrowDown")
  await page.keyboard.press("ArrowDown")
  await expect(notes).toBeFocused()
  await page.keyboard.press("Space")
  await expect(page.getByRole("checkbox", { name: "Select notes.txt" })).toBeChecked()
  await tabTo(page, notes.getByRole("button", { name: "Actions for notes.txt" }))
  await page.keyboard.press("Enter")
  await expect(page.getByRole("menuitem", { name: "View Content" })).toBeFocused()
  // The list's own shortcuts wait until the menu is closed
  for (const key of ["F2", "Delete", "ControlOrMeta+a"]) await page.keyboard.press(key)
  await expect(page.getByRole("menuitem", { name: "View Content" })).toBeFocused()
  await expect(page.getByRole("checkbox", { name: "Select empty" })).not.toBeChecked()
  // Escape only closes the menu
  await page.keyboard.press("Escape")
  await expect(page.getByRole("menu")).toHaveCount(0)
  await expect(notes.getByRole("button", { name: "Actions for notes.txt" })).toBeFocused()
  await page.keyboard.press("Enter")
  await page.getByRole("menuitem", { name: "Rename (F2)" }).press("Enter")
  await expect(page.locator("input:focus")).toHaveValue("notes.txt")
  await page.keyboard.press("Escape")
  await tabTo(page, world)
  await page.keyboard.press("Enter")
  await expect(page.getByRole("group", { name: /^inside\.txt, file/ })).toBeFocused()
})

for (const from of ["row", "menu"]) test(`an empty folder opened from its ${from} keeps the focus in the list`, async ({ page }) => {
  await page.route("**/api/instances/alpha/files?**", route => {
    const path = new URL(route.request().url()).searchParams.get("path") || "."
    return route.fulfill({ json: { path, items: path === "." ? [{ name: "empty", is_dir: true, size: 0, modified: 0, ext: "" }] : [] } })
  })
  await alpha(page).click()
  await aside(page).getByRole("button", { name: "Files", exact: true }).click()
  if (from === "row") await page.getByRole("group", { name: /^empty, folder/ }).press("Enter")
  else {
    await page.getByRole("button", { name: "Actions for empty" }).press("Enter")
    await page.getByRole("menuitem", { name: "Open Folder" }).press("Enter")
  }
  await expect(page.getByText("Empty folder")).toBeVisible()
  await expect(page.getByRole("region", { name: "Files in this folder" })).toBeFocused()
})

test("lists to pick from are one stop for Tab", async ({ page }) => {
  await page.getByRole("button", { name: "Add Instance" }).first().click()
  const window = page.getByRole("dialog", { name: "Add Instance" })
  const versions = window.getByRole("radiogroup", { name: "Minecraft version" }).getByRole("radio")
  await expect(versions.first()).toBeVisible()
  await tabTo(page, window.getByRole("radiogroup", { name: "Minecraft version" }).locator('[tabindex="0"]'))
  await page.keyboard.press("Home")
  await expect(versions.first()).toBeFocused()
  await page.keyboard.press("End")
  await expect(versions.last()).toBeFocused()
  await page.keyboard.press("Space")
  await expect(versions.last()).toBeChecked()
  await page.keyboard.press("Tab")
  await expect(versions.last()).not.toBeFocused()
  await expect(window.getByRole("radiogroup", { name: "Minecraft version" }).locator(":focus")).toHaveCount(0)
})

test("every control has a name", async ({ page }) => {
  await alpha(page).click()
  expect(await unnamed(page)).toEqual([])

  await aside(page).getByRole("button", { name: "Edit" }).click()
  const edit = page.getByRole("dialog", { name: "Editing: Alpha Server" })
  for (const tab of ["Console", "Versions", "Loaders", "Files", "World", "Server Settings", "Backups", "Mods", "Resource Packs", "Configuration", "User Management", "Notes"]) {
    await edit.getByRole("button", { name: tab, exact: true }).first().click()
    await page.waitForLoadState("networkidle")
    expect.soft(await unnamed(page), tab).toEqual([])
  }
  await page.keyboard.press("Escape")

  await page.getByRole("button", { name: "Settings", exact: true }).click()
  const settings = page.getByRole("dialog", { name: "Application Settings" })
  for (const tab of ["General", "Language", "Appearance", "Server Defaults", "Updates", "CurseForge", "Account", "Deleted Servers", "Diagnostics", "Advanced"]) {
    await settings.getByTestId("settings-tabs").getByRole("button", { name: tab, exact: true }).click()
    expect.soft(await unnamed(page), tab).toEqual([])
  }
  await page.keyboard.press("Escape")

  await page.getByRole("button", { name: "Add Instance" }).first().click()
  await expect(page.getByRole("dialog", { name: "Add Instance" })).toBeVisible()
  expect.soft(await unnamed(page), "Add Instance").toEqual([])
})
