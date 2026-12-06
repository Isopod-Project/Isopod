import { test, expect } from "./fixtures"
import type { Page } from "@playwright/test"

const UUID = "069a79f4-44e9-4726-a5be-fca90e38aaf5"
const USERS = [
  { name: "Notch", uuid: UUID, level: 0, is_op: false, whitelisted: true, active: true },
  { name: ".Bedrock Guy", uuid: "", level: 0, is_op: false, whitelisted: true, active: true },
]

async function openUserManagement(page: Page) {
  await page.route("**/api/instances/alpha/users", (route) => route.fulfill({ json: USERS }))
  await page.route("**/api/instances/alpha/config", (route) =>
    route.fulfill({ json: { environment: { ENABLE_WHITELIST: "false" }, ports: [], volumes: [] } }),
  )
  await page.goto("/")
  await page.getByRole("main").getByText("Alpha Server").click()
  await page.getByRole("button", { name: "Edit" }).first().click()
  await page.getByRole("button", { name: "User Management", exact: true }).click()
}

const avatarOf = (page: Page, name: string) => page.getByRole("row", { name }).locator("img")

test.describe("Player avatars", () => {
  test("load from crafthead.net, by UUID when there is one", async ({ page }) => {
    await openUserManagement(page)
    await expect(avatarOf(page, "Notch")).toHaveAttribute("src", `https://crafthead.net/avatar/${UUID}/32`)
    await expect(avatarOf(page, ".Bedrock Guy")).toHaveAttribute("src", "https://crafthead.net/avatar/.Bedrock%20Guy/32")
  })

  test("fall back to minotar.net, with Steve for a name that isn't a Java username", async ({ page, errors }) => {
    errors.expect(/Failed to load resource/)
    await page.route("https://crafthead.net/**", (route) => route.abort())
    await openUserManagement(page)
    await expect(avatarOf(page, "Notch")).toHaveAttribute("src", "https://minotar.net/avatar/Notch/32")
    await expect(avatarOf(page, ".Bedrock Guy")).toHaveAttribute("src", "https://minotar.net/avatar/steve/32")
    await expect(avatarOf(page, "Notch")).toHaveJSProperty("naturalWidth", 1)
  })

  test("stop retrying when both sources are down", async ({ page, errors }) => {
    errors.expect(/Failed to load resource/)
    let fallbacks = 0
    await page.route("https://crafthead.net/**", (route) => route.abort())
    await page.route("https://minotar.net/**", (route) => {
      fallbacks++
      return route.abort()
    })
    await openUserManagement(page)
    await expect.poll(() => fallbacks).toBeGreaterThanOrEqual(USERS.length)
    const settled = fallbacks
    await page.waitForTimeout(1000)
    expect(fallbacks).toBe(settled)
  })
})
