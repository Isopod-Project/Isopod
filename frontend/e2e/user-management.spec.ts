import { test, expect } from "./fixtures"
import type { Route } from "@playwright/test"

test.describe("User Management autocomplete", () => {
  test.beforeEach(async ({ page }) => {
    await page.route("**/api/instances/alpha/users", (route) =>
      route.fulfill({ json: [{ name: "Alex", uuid: "", level: 0, is_op: false, whitelisted: true, active: true }] }),
    )
    await page.route("**/api/instances/alpha/config", (route) =>
      route.fulfill({ json: { environment: { ENABLE_WHITELIST: "false" }, ports: [], volumes: [] } }),
    )
    await page.goto("/")
    await page.getByRole("main").getByText("Alpha Server").click()
    await page.getByRole("button", { name: "Edit" }).first().click()
    await page.getByRole("button", { name: "User Management", exact: true }).click()
  })

  test("suggests players that belong to the install", async ({ page }) => {
    await page.getByPlaceholder("Minecraft Gamertag...").fill("Al")
    await expect(page.getByText("Suggested Gamertags (1)")).toBeVisible()
  })

  test("a name that doesn't exist and one that couldn't be checked look different", async ({ page, errors }) => {
    errors.expect(/Failed to load resource/)
    const name = page.getByPlaceholder("Minecraft Gamertag...")
    await page.route("https://playerdb.co/**", (route) =>
      route.fulfill({ status: 400, json: { success: false, code: "minecraft.invalid_username", data: {} } }))
    await name.fill("Nobody Here")
    await expect(page.getByText("There's no Java account with this name")).toBeVisible()

    for (const fail of [
      (route: Route) => route.abort(),
      (route: Route) => route.fulfill({ status: 500, json: { success: false, code: "minecraft.api_failure", data: {} } }),
      (route: Route) => route.fulfill({ status: 502, body: "<html>" }),
    ]) {
      await page.route("https://playerdb.co/**", fail)
      await name.fill("")
      await expect(page.getByText("Couldn't check this name")).toHaveCount(0)
      await name.fill("Alexander")
      await expect(page.getByText("Couldn't check this name")).toBeVisible()
      await expect(page.getByText("There's no Java account")).toHaveCount(0)
    }

    await page.route("https://playerdb.co/**", (route) =>
      route.fulfill({ json: { success: true, code: "player.found", data: { player: { username: "Alexander", id: "1" } } } }))
    await name.fill("Alexander ")
    await expect(page.getByText("FOUND", { exact: true })).toBeVisible()
    await expect(page.getByText("Couldn't check this name")).toHaveCount(0)
  })

  test("Add Player adds the typed name, not the player found before", async ({ page }) => {
    await page.route("https://playerdb.co/**/Alice", (route) =>
      route.fulfill({ json: { success: true, code: "player.found", data: { player: { username: "Alice", id: "1" } } } }))
    const name = page.getByPlaceholder("Minecraft Gamertag...")
    await name.fill("Alice")
    await expect(page.getByText("FOUND", { exact: true })).toBeVisible()
    await name.fill("Bobby")
    await name.press("Enter")
    await expect(page.getByText("Bobby", { exact: true })).toBeVisible()
    await expect(page.getByText("Alice", { exact: true })).toHaveCount(0)
  })

  test("a fresh install suggests no unknown players", async ({ page }) => {
    for (const name of ["Dream", "Grian", "Technoblade"]) {
      await page.getByPlaceholder("Minecraft Gamertag...").fill(name)
      await expect(page.getByText(/Suggested Gamertags/)).toHaveCount(0)
    }
  })
})

test("the default whitelist tells a missing player apart from a failed check", async ({ page, errors }) => {
  errors.expect(/Failed to load resource/)
  await page.goto("/")
  await page.getByRole("button", { name: "Settings", exact: true }).first().click()
  await page.getByRole("button", { name: "Defaults" }).click()
  const name = page.getByPlaceholder("Add username...")
  await page.route("https://playerdb.co/**", (route) => route.abort())
  await name.fill("Alexander")
  await expect(page.getByText("Couldn't check this name")).toBeVisible()
  await page.route("https://playerdb.co/**", (route) =>
    route.fulfill({ status: 400, json: { success: false, code: "minecraft.invalid_username", data: {} } }))
  await name.fill("Alexandera")
  await expect(page.getByText("There's no Java account with this name")).toBeVisible()
})
