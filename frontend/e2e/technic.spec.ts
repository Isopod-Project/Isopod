import { test, expect, MOCK_INSTANCES } from "./fixtures"
import type { Page } from "@playwright/test"

// Technic modpacks in Add Instance (#44)
const version = (name: string, size: number | null) => [{ id: "1.2.6", name: `${name} 1.2.6`, game_versions: ["1.12.2"], loaders: ["forge"], version_type: "release", size }]
const hit = (id: string, name: string, provider: string) => ({ id, name, summary: "", author: "sct", downloads: 1, provider })
let created: Record<string, unknown>[]
let searches: string[]

test.beforeEach(async ({ page }) => {
  created = []
  searches = []
  await page.route("**/api/instances", (route) => {
    if (route.request().method() !== "POST") return route.fallback()
    created.push(route.request().postDataJSON())
    return route.fulfill({ json: { id: "new-server" } })
  })
  await page.route("**/api/mods/search/technic?*", (route) => {
    searches.push(new URL(route.request().url()).searchParams.get("q") ?? "")
    return route.fulfill({ json: [hit("tekkit-2", "Tekkit 2", "technic"), hit("broken", "Broken Pack", "technic")] })
  })
  await page.route("**/api/mods/search/modrinth?*", (route) => route.fulfill({ json: [hit("tekkit-2", "Same Slug", "modrinth")] }))
  await page.route("**/api/mods/technic/tekkit-2/versions", (route) => route.fulfill({ json: version("Tekkit 2", 206 * 1024 ** 2) }))
  await page.route("**/api/mods/modrinth/tekkit-2/versions", (route) => route.fulfill({ json: version("Same Slug", null) }))
  await page.route("**/api/mods/technic/broken/versions", (route) =>
    route.fulfill({ status: 422, json: { detail: "This pack's server pack has no server jar that Isopod can start." } }))
})

const open = async (page: Page, tab: string) => {
  await page.goto("/")
  await expect(page.getByText("Alpha Server").first()).toBeVisible()
  await page.getByRole("button", { name: /Add Instance/ }).click()
  await page.getByRole("button", { name: tab, exact: true }).click()
}

test("a server is made from a pack's server pack", async ({ page }) => {
  const memory: string[] = []
  await page.route("**/api/modpacks/memory?*", (route) => {
    memory.push(new URL(route.request().url()).search)
    return route.fulfill({ json: { memory: "3G" } })
  })
  await open(page, "Technic")
  await expect(page.getByText("Only packs with a server pack are listed.")).toBeVisible()
  const search = page.getByPlaceholder("Search Technic modpacks...")
  await search.fill("tekkit")
  await search.press("Enter")
  await expect.poll(() => searches).toEqual(["", "tekkit"])
  await page.getByRole("button", { name: "Tekkit 2", exact: true }).click()
  await expect(page.getByRole("combobox", { name: "Modpack version" })).toHaveValue("1.2.6")
  await expect(page.getByText("Isopod will install this pack's server pack, the version its author made for servers (206 MB).")).toBeVisible()
  await expect.poll(() => memory).toEqual(["?source=technic&project=tekkit-2&version=1.2.6"])
  await page.getByRole("button", { name: /Next/ }).click()
  await page.getByRole("checkbox", { name: /accept the Minecraft EULA/ }).check()
  await page.getByRole("button", { name: "Create Instance" }).click()
  await expect.poll(() => created.map((c) => [c.name, c.technic_id, c.modrinth_id, c.cf_id, c.modpack_version])).toEqual([["Tekkit 2", "tekkit-2", null, null, "1.2.6"]])
})

test("a pack that can't be a server says why", async ({ page, errors }) => {
  errors.expect(/status of 422/, /Failed to fetch modpack versions/)
  await open(page, "Technic")
  await page.getByRole("button", { name: "Broken Pack", exact: true }).click()
  await expect(page.getByRole("alert")).toHaveText("This pack's server pack has no server jar that Isopod can start.")
  await expect(page.getByRole("button", { name: /Next/ })).toBeDisabled()
  await page.getByRole("button", { name: "Tekkit 2", exact: true }).click()
  await expect(page.getByRole("alert")).toHaveCount(0)
  await expect(page.getByRole("button", { name: /Next/ })).toBeEnabled()
})

test("a pack picked on another tab isn't used for this one", async ({ page }) => {
  await open(page, "Modrinth")
  await page.getByRole("button", { name: "Same Slug", exact: true }).click()
  await expect(page.getByRole("button", { name: /Next/ })).toBeEnabled()
  await page.getByRole("button", { name: "Technic", exact: true }).click()
  await expect(page.getByRole("button", { name: "Tekkit 2", exact: true })).toHaveAttribute("aria-pressed", "false")
  await expect(page.getByRole("button", { name: /Next/ })).toBeDisabled()
  await expect(page.getByPlaceholder("e.g. My Modded World")).toHaveValue("")
})

test("a Technic server says what it is, and mods are searched for its loader", async ({ page }) => {
  await page.route("**/api/instances", (route) => route.fulfill({ json: [{ ...MOCK_INSTANCES[0], has_compose: true }] }))
  await page.route("**/api/instances/alpha/status", (route) => route.fulfill({ json: {
    instance_id: "alpha", is_running: false, is_ready: false, containers: [], type: "CUSTOM", modpack_loader: "FORGE", version: "1.12.2" } }))
  await page.route("**/api/instances/alpha/config", (route) => route.fulfill({ json: { image: "itzg/minecraft-server", environment: {
    TYPE: "CUSTOM", VERSION: "1.12.2", ISOPOD_TECHNIC: "tekkit-2", ISOPOD_TECHNIC_VERSION: "1.2.6", ISOPOD_MODPACK_LOADER: "FORGE", MODRINTH_PROJECTS: "" } } }))
  const loaders: (string | null)[] = []
  await page.route("**/api/mods/search/modrinth?*", (route) => {
    loaders.push(new URL(route.request().url()).searchParams.get("loader"))
    return route.fulfill({ json: [] })
  })
  await page.goto("/")
  await expect(page.getByTestId("tile-type")).toHaveText("Forge 1.12.2")
  await page.getByRole("button", { name: "Edit", exact: true }).click()
  await expect(page.getByText("Forge · Technic pack").first()).toBeVisible()
  await page.getByRole("button", { name: "Mods", exact: true }).click()
  await page.getByRole("button", { name: "Download Mods" }).click()
  await expect.poll(() => loaders.at(-1)?.toUpperCase()).toBe("FORGE")
})
