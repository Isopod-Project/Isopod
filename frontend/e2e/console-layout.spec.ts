import type { Page } from "@playwright/test"
import { test, expect, consoleStream, routeServerProperties } from "./fixtures"

const editor = (page: Page) => page.getByTestId("console-view")
const servers = (page: Page) => page.getByRole("navigation", { name: "Servers" })
const server = (page: Page, name: string) => servers(page).getByRole("button", { name, exact: true })

async function chooseLayout(page: Page, layout: "Console" | "Instance") {
  await page.getByRole("button", { name: "Settings", exact: true }).click()
  await page.getByRole("group", { name: "Layout" }).getByRole("radio", { name: new RegExp(`^${layout} view`) }).check()
}

async function saveLayout(page: Page, layout: "console" | "instance") {
  const put = page.waitForRequest(req => new URL(req.url()).pathname === "/api/settings" && req.method() === "PUT")
  const save = page.getByRole("button", { name: "Save Settings" })
  await save.click()
  expect((await put).postDataJSON()).toMatchObject({ layout })
  await expect(save).toBeDisabled()
  await page.keyboard.press("Escape")
  await expect(page.getByRole("heading", { name: "Application Settings" })).toBeHidden()
}

test.beforeEach(async ({ page }) => {
  await page.route("**/api/instances/*/console/stream", route => {
    const id = new URL(route.request().url()).pathname.split("/")[3]
    return route.fulfill(consoleStream(id, "running", `${id} joined the game`))
  })
  await page.route("**/api/instances/*/config", route => route.fulfill({ json: { environment: { TYPE: "VANILLA" } } }))
  await page.goto("/")
  await expect(page.getByRole("main").getByText("Alpha Server")).toBeVisible()
})

test("saving Console view embeds the selected server and allows navigation and full Edit", async ({ page }) => {
  await chooseLayout(page, "Console")
  await saveLayout(page, "console")
  await page.getByRole("main").getByText("Alpha Server").click()
  await expect(server(page, "Alpha Server")).toHaveAttribute("aria-current", "true")
  await expect(editor(page).getByRole("tab")).toHaveText(["Console", "Mods", "Files", "Server Settings", "Backups"])
  await expect(editor(page).getByTestId("console-output")).toContainText("alpha joined the game")
  await expect(page.getByRole("heading", { name: /Editing:/ })).toBeHidden()

  await server(page, "Beta Server").click()
  await expect(server(page, "Beta Server")).toHaveAttribute("aria-current", "true")
  await expect(editor(page).getByTestId("console-output")).toContainText("beta joined the game")
  await page.locator("aside").getByRole("button", { name: "Edit", exact: true }).click()
  await expect(page.getByRole("heading", { name: "Editing: Beta Server" })).toBeVisible()
  await page.getByRole("button", { name: "Versions", exact: true }).click()
  await page.keyboard.press("Escape")
  await expect(editor(page).getByTestId("console-output")).toContainText("beta joined the game")
  await server(page, "All servers").click()
  await expect(editor(page)).toBeHidden()
  await expect(servers(page)).toBeHidden()
  await expect(page.getByRole("main").getByText("Alpha Server")).toBeVisible()
  await expect(page.getByRole("main").getByText("Beta Server")).toBeVisible()
})

test("layout previews preserve selection and discarding restores the saved layout", async ({ page }) => {
  await page.getByRole("main").getByText("Beta Server").click()
  await chooseLayout(page, "Console")
  await expect(server(page, "Beta Server")).toHaveAttribute("aria-current", "true")
  await saveLayout(page, "console")
  await chooseLayout(page, "Instance")
  await expect(editor(page)).toBeHidden()
  await expect(page.locator("aside")).toContainText("Beta Server")
  await page.getByRole("button", { name: "Discard Changes" }).click()
  await expect(server(page, "Beta Server")).toHaveAttribute("aria-current", "true")
  await expect(editor(page).getByTestId("console-output")).toContainText("beta joined the game")
})

test("switching servers asks before discarding unsaved Server Settings", async ({ page }) => {
  await routeServerProperties(page)
  await chooseLayout(page, "Console")
  await saveLayout(page, "console")
  await page.getByRole("main").getByText("Alpha Server").click()
  await editor(page).getByRole("tab", { name: "Server Settings" }).click()
  await page.getByLabel("Max players").fill("8")
  await server(page, "Beta Server").click()
  await expect(page.getByText("Discard 1 unsaved change?")).toBeVisible()
  await page.getByRole("button", { name: "Keep editing" }).click()
  await expect(page.getByLabel("Max players")).toHaveValue("8")
  await server(page, "Beta Server").click()
  await page.getByRole("button", { name: "Discard", exact: true }).click()
  await expect(server(page, "Beta Server")).toHaveAttribute("aria-current", "true")
  await expect(page.getByLabel("Max players")).toHaveValue("20")
})
