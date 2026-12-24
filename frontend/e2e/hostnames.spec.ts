import { test, expect, MOCK_INSTANCES } from "./fixtures"
import type { Page } from "@playwright/test"

// Players join by a hostname instead of an address with a port (#61)
const SERVERS = [
  { id: "alpha", name: "Alpha Server", port: 25566, hostname: "smp.example.com", on: true, conflict: false },
  { id: "beta", name: "Beta Server", port: 25567, hostname: "smp.example.com", on: true, conflict: true },
  { id: "gamma", name: "Gamma Server", port: 25568, hostname: "", on: false, conflict: false },
]
const OFF = { enabled: false, port: 25565, min: 25565, max: 25585, status: "off", problem: null, default_server: null, servers: SERVERS }

const openSettings = async (page: Page) => {
  await page.goto("/")
  await page.getByRole("button", { name: "Settings" }).first().click()
  await page.getByRole("dialog").getByRole("button", { name: "Hostnames" }).click()
  return page.getByRole("dialog")
}

const openConfig = async (page: Page) => {
  await page.route("**/api/instances", (route) => route.fulfill({ json: [{ ...MOCK_INSTANCES[0], has_compose: true }] }))
  await page.route("**/api/instances/alpha/config", (route) => route.fulfill({ json: { image: "itzg/minecraft-server", port: 25566, environment: { TYPE: "PAPER", VERSION: "1.21.1" }, restart_policy: "always" } }))
  await page.goto("/")
  await page.getByRole("main").getByText("Alpha Server").click()
  await page.getByRole("complementary").getByRole("button", { name: "Edit" }).click()
  await page.getByRole("button", { name: "Configuration" }).click()
  return page.getByRole("form", { name: "Hostname" })
}

test("hostnames are turned on, and the page follows until they work", async ({ page, errors }) => {
  let state: object = OFF
  let sent: unknown
  await page.route("**/api/settings/hostnames", (route) => {
    if (route.request().method() === "PUT") {
      sent = route.request().postDataJSON()
      state = { ...OFF, enabled: true, status: "starting", default_server: "gamma" }
    }
    return route.fulfill({ json: state })
  })
  const dialog = await openSettings(page)
  await expect(dialog.getByRole("listitem").filter({ hasText: "Alpha Server" })).toContainText("smp.example.com")
  await expect(dialog.getByRole("listitem").filter({ hasText: "Beta Server" })).toContainText("another server has it")
  await expect(dialog.getByRole("listitem").filter({ hasText: "Gamma Server" })).toHaveCount(0)
  await expect(dialog.getByText("These work once hostnames are turned on.")).toBeVisible()
  await dialog.getByRole("switch", { name: "Use hostnames" }).click()
  await dialog.getByLabel("Server for any other address").selectOption("Gamma Server")
  await dialog.getByRole("button", { name: "Save Hostname Settings" }).click()
  await expect(dialog.getByText("Docker downloads about 10 MB")).toBeVisible()
  expect(sent).toEqual({ enabled: true, port: 25565, default_server: "gamma" })
  state = { ...OFF, enabled: true, status: "problem", problem: "Another program already uses the port." }
  await expect(dialog.getByText("Another program already uses the port. Isopod tries to start hostnames again every few seconds.")).toBeVisible()
  state = { ...OFF, enabled: true, status: "running" }
  await expect(dialog.getByText("Hostnames work.")).toBeVisible()
  expect(errors.problems).toEqual([])
})

test("a port that a server has is refused with its name", async ({ page, errors }) => {
  errors.expect(/409/)
  await page.route("**/api/settings/hostnames", (route) => route.request().method() === "PUT"
    ? route.fulfill({ status: 409, json: { detail: "Alpha Server uses port 25565. Give it another port in Edit → Configuration first." } }) : route.fulfill({ json: OFF }))
  const dialog = await openSettings(page)
  await dialog.getByRole("switch", { name: "Use hostnames" }).click()
  await dialog.getByRole("button", { name: "Save Hostname Settings" }).click()
  await expect(dialog.getByRole("alert")).toContainText("Alpha Server uses port 25565")
  await expect(dialog.getByRole("switch", { name: "Use hostnames" })).toBeChecked()
})

test("a server gets its hostname in Configuration", async ({ page, errors }) => {
  let sent: unknown
  await page.route("**/api/instances/alpha/hostname", (route) => {
    if (route.request().method() !== "PUT") return route.fallback()
    sent = route.request().postDataJSON()
    return route.fulfill({ json: { on: true, hostname: "smp.example.com", status: "running", port: 25580 } })
  })
  const form = await openConfig(page)
  await expect(form.getByRole("button", { name: "Save Hostname" })).toBeDisabled()
  await form.getByRole("switch", { name: "Use a hostname" }).click()
  await expect(form.getByText("Hostnames are turned off for all servers.")).toBeVisible()
  await form.getByRole("textbox", { name: "Hostname" }).fill("SMP.example.com")
  await form.getByRole("button", { name: "Save Hostname" }).click()
  await expect(form.getByText("Saved.")).toBeVisible()
  expect(sent).toEqual({ on: true, hostname: "SMP.example.com" })
  await expect(form.getByText("smp.example.com:25580")).toBeVisible()
  expect(errors.problems).toEqual([])
})

test("what's typed stays while the state changes", async ({ page }) => {
  let status = "starting"
  await page.route("**/api/instances/alpha/hostname", (route) => route.fulfill({ json: { on: true, hostname: "old.example.com", status, port: 25565 } }))
  const form = await openConfig(page)
  await form.getByRole("textbox", { name: "Hostname" }).fill("new.example.com")
  await expect(form.getByText("Hostnames are starting.")).toBeVisible()
  status = "running"
  await expect(form.getByText("Hostnames are starting.")).toHaveCount(0)
  await expect(form.getByRole("textbox", { name: "Hostname" })).toHaveValue("new.example.com")
})

test("the settings for all servers open from there, and what's typed stays", async ({ page }) => {
  const form = await openConfig(page)
  await form.getByRole("switch", { name: "Use a hostname" }).click()
  await form.getByRole("textbox", { name: "Hostname" }).fill("smp.example.com")
  await form.getByRole("button", { name: "Open the hostname settings" }).click()
  await expect(page.getByRole("switch", { name: "Use hostnames" })).toBeVisible()
  await page.route("**/api/instances/alpha/hostname", (route) => route.fulfill({ json: { on: false, hostname: "", status: "running", port: 25565 } }))
  await page.keyboard.press("Escape")
  await expect(form.getByText("Hostnames are turned off")).toHaveCount(0)
  await expect(form.getByRole("textbox", { name: "Hostname" })).toHaveValue("smp.example.com")
})
