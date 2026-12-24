import { test, expect, MOCK_INSTANCES } from "./fixtures"
import type { Page } from "@playwright/test"

// Where players connect to: on the network and from outside (#333)
const open = async (page: Page, status: object, settings: object = {}) => {
  await page.route("**/api/instances", (route) => route.fulfill({ json: [{ ...MOCK_INSTANCES[0], has_compose: true }] }))
  await page.route("**/api/instances/alpha/status", (route) => route.fulfill({ json: { instance_id: "alpha", is_running: false, is_ready: false, containers: [], type: "PAPER", port: 25566, ...status } }))
  if (Object.keys(settings).length) await page.route("**/api/settings", (route) => route.request().method() === "GET" ? route.fulfill({ json: { defaultWhitelistUsers: [], ...settings } }) : route.fallback())
  await page.goto("/")
  await page.getByRole("main").getByText("Alpha Server").click()
  return page.getByRole("complementary").getByRole("group", { name: "Server addresses" })
}

test("both addresses are shown and copied with a click", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"])
  const addresses = await open(page, { public_ip: "2001:db8::1" }, { lanAddress: "192.168.1.20" })
  for (const [name, address] of [["LAN", "192.168.1.20:25566"], ["Internet", "[2001:db8::1]:25566"]]) {
    await addresses.getByRole("button", { name: `Copy ${name} address ${address}` }).click()
    await expect(addresses.getByText("COPIED!")).toBeVisible()
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(address)
  }
  await page.getByRole("complementary").getByRole("button", { name: "Edit" }).click()
  const bar = page.getByRole("region", { name: "Server controls" })
  await expect(bar.getByRole("button", { name: "Copy LAN address 192.168.1.20:25566" })).toBeVisible()
  await expect(bar.getByRole("button", { name: "Copy Internet address [2001:db8::1]:25566" })).toBeVisible()
})

test("a failed lookup says so, and never shows an address that can't work", async ({ page }) => {
  const addresses = await open(page, { public_ip: null, bedrock_port: 19132, bedrock_address: null })
  await expect(addresses.getByText("Unavailable")).toHaveCount(2)
  await expect(page.getByText("127.0.0.1")).toHaveCount(0)
})

test("a hostname that works comes first", async ({ page }) => {
  const addresses = await open(page, { public_ip: "203.0.113.5", hostname: "smp.example.com" })
  await expect(addresses.getByRole("button", { name: "Copy" }).first()).toHaveAccessibleName("Copy Hostname address smp.example.com")
})

test("the public address is being checked until the lookup is done", async ({ page }) => {
  const addresses = await open(page, {})
  await expect(addresses.getByText("Checking...")).toBeVisible()
})

test("a LAN address that can't be detected can be set", async ({ page }) => {
  let saved: Record<string, unknown> = {}
  await page.route("**/api/settings", (route) => {
    if (route.request().method() !== "PUT") return route.fallback()
    saved = route.request().postDataJSON()
    return route.fulfill({ json: { message: "Settings updated" } })
  })
  const addresses = await open(page, { public_ip: "203.0.113.5" })
  await addresses.getByRole("button", { name: "Set address" }).click()
  const field = page.getByLabel("LAN Address")
  await expect(field).toBeFocused()
  await expect(field).toHaveAttribute("placeholder", "Not detected")
  await field.fill(" [fd12::20] ")
  // Not used before it's saved
  await expect(page.getByText("Set address")).toHaveCount(1)
  await page.getByRole("button", { name: "Save Settings" }).click()
  await expect.poll(() => saved.lanAddress).toBe("fd12::20")
  await expect(addresses.getByText("[fd12::20]:25566")).toBeVisible()
})

test("on a phone the whole address is shown in the Edit window", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 720 })
  await open(page, { public_ip: "203.100.113.215" })
  await page.getByRole("complementary").getByRole("button", { name: "Edit", exact: true }).click()
  await page.setViewportSize({ width: 390, height: 844 })
  const address = page.getByRole("dialog").getByRole("button", { name: /^Copy Internet address/ })
  await expect(address).toBeInViewport({ ratio: 1 })
  // With the keyboard open there's only room for one line, which scrolls
  await page.setViewportSize({ width: 390, height: 500 })
  await address.scrollIntoViewIfNeeded()
  await expect(address).toBeInViewport({ ratio: 0.95 })
})
