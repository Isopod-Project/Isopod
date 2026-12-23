import type { Page, Route } from "@playwright/test"
import { test, expect, MOCK_INSTANCES, MOCK_SETTINGS } from "./fixtures"

// Edit only ever shows, and saves, the settings of the server in its title (#361)

const CONFIGS: Record<string, { image: string; environment: Record<string, string> }> = {
  alpha: { image: "itzg/minecraft-server", environment: { TYPE: "PAPER", VERSION: "1.20.4", MOTD: "alpha's" } },
  beta: { image: "itzg/minecraft-server", environment: { TYPE: "FABRIC", VERSION: "1.21.1", MOTD: "beta's" } },
  gamma: { image: "itzg/minecraft-server", environment: { TYPE: "QUILT", VERSION: "1.19.2", MOTD: "gamma's" } },
}

let puts: { id: string; environment: Record<string, string> }[]

const idOf = (route: Route) => new URL(route.request().url()).pathname.split("/")[3]
const aside = (page: Page) => page.locator("aside")
const title = (page: Page, name: string) => page.getByRole("heading", { name: `Editing: ${name}` })
const select = (page: Page, name: string) => page.getByRole("main").getByText(name).click()
const tab = (page: Page, name: string) => page.getByRole("button", { name, exact: true }).first().click()
const version = (page: Page) => page.getByPlaceholder("latest", { exact: true })

/** Holds back a server's answers until the returned function is called. */
async function hold(page: Page, url: string, json: unknown) {
  let release = () => {}
  const held = new Promise<void>((resolve) => { release = resolve })
  await page.route(url, async (route) => { await held; await route.fulfill({ json }).catch(() => {}) }, { times: 1 })
  return release
}

test.beforeEach(async ({ page }) => {
  puts = []
  await page.route("**/api/instances/*/config", (route) => {
    if (route.request().method() === "PUT") {
      puts.push({ id: idOf(route), ...route.request().postDataJSON() })
      return route.fulfill({ json: { message: "Config updated", snapshot: null } })
    }
    return route.fulfill({ json: CONFIGS[idOf(route)] })
  })
  await page.route("**/api/mods/search/modrinth**", (route) => route.fulfill({ json: [
    { id: "lithium", name: "Lithium", provider: "modrinth", description: "", author: "x", downloads: 1, icon_url: "" },
  ] }))
  await page.goto("/")
})

test("Folder loads the server it was opened for, not the one edited before", async ({ page }) => {
  await select(page, "Alpha Server")
  await aside(page).getByRole("button", { name: "Edit" }).click()
  await tab(page, "Versions")
  await expect(version(page)).toHaveValue("1.20.4")
  await page.keyboard.press("Escape")

  await select(page, "Beta Server")
  await aside(page).getByRole("button", { name: "Folder" }).click()
  await expect(title(page, "Beta Server")).toBeVisible()
  await tab(page, "Versions")
  await expect(version(page)).toHaveValue("1.21.1")
  await expect(page.getByText("Unsaved Changes")).toHaveCount(0)

  // Adding a mod sends the whole configuration right away
  await tab(page, "Mods")
  await page.getByRole("button", { name: "Download Mods" }).first().click()
  await page.getByRole("button", { name: "Add", exact: true }).first().click()
  await expect.poll(() => puts.length).toBe(1)
  expect(puts[0]).toMatchObject({ id: "beta", environment: { TYPE: "FABRIC", VERSION: "1.21.1", MOTD: "beta's", MODRINTH_PROJECTS: "lithium" } })
})

test("a slow answer for the server before is ignored", async ({ page }) => {
  const releaseConfig = await hold(page, "**/api/instances/alpha/config", CONFIGS.alpha)
  const releaseMods = await hold(page, "**/api/instances/alpha/mods", [{ id: "chunky", name: "Chunky", filename: "chunky.jar", enabled: true, source: "manual" }])
  await select(page, "Alpha Server")
  await aside(page).getByRole("button", { name: "Edit" }).click()
  await tab(page, "Versions")
  await expect(page.getByText("Loading this server's settings...")).toBeVisible()
  await expect(version(page)).toHaveCount(0)
  await expect(page.getByRole("button", { name: "Save Changes" })).toBeDisabled()
  await page.keyboard.press("Escape")

  await select(page, "Beta Server")
  await aside(page).getByRole("button", { name: "Edit" }).click()
  await tab(page, "Versions")
  await expect(version(page)).toHaveValue("1.21.1")
  const late = Promise.all([page.waitForResponse("**/api/instances/alpha/config"), page.waitForResponse("**/api/instances/alpha/mods")])
  releaseConfig()
  releaseMods()
  await late
  await version(page).fill("1.21")
  await tab(page, "Mods")
  await expect(page.getByText("Chunky")).toHaveCount(0)
  await tab(page, "Versions")
  await expect(version(page)).toHaveValue("1.21")
  await page.getByRole("button", { name: "Save Changes" }).click()
  await page.getByRole("button", { name: "OK" }).click()
  await expect.poll(() => puts.length).toBe(1)
  expect(puts[0]).toMatchObject({ id: "beta", environment: { TYPE: "FABRIC", VERSION: "1.21", MOTD: "beta's" } })
})

test("settings that can't be loaded say why, and can't be saved", async ({ page, errors }) => {
  errors.expect(/500/, /Failed to fetch config/)
  await page.route("**/api/instances/alpha/config", (route) => route.fulfill({ status: 500, json: { detail: "The compose file is damaged." } }), { times: 1 })
  await select(page, "Alpha Server")
  await aside(page).getByRole("button", { name: "Edit" }).click()
  await tab(page, "Configuration")
  await expect(page.getByText("Couldn't load this server's settings: The compose file is damaged.")).toBeVisible()
  await expect(page.getByRole("button", { name: "Save Changes" })).toBeDisabled()
  await tab(page, "Console") // still there
  await expect(page.getByTestId("console-output")).toBeVisible()
  await tab(page, "Versions")
  await page.getByRole("button", { name: "Try again" }).click()
  await expect(version(page)).toHaveValue("1.20.4")
})

test("a new server can be edited right after it was created", async ({ page }) => {
  await select(page, "Alpha Server")
  await aside(page).getByRole("button", { name: "Edit" }).click()
  await tab(page, "Versions")
  await expect(version(page)).toHaveValue("1.20.4")
  await page.keyboard.press("Escape")

  const gamma = { ...MOCK_INSTANCES[0], id: "gamma", name: "Gamma Server" }
  const release = await hold(page, "**/api/instances", [...MOCK_INSTANCES, gamma])
  await page.route("**/api/instances", (route) => route.request().method() === "POST" ? route.fulfill({ json: gamma }) : route.fallback())
  await page.getByRole("button", { name: "Add Instance" }).click()
  await page.getByPlaceholder("e.g. My Modded World").fill("Gamma Server")
  await page.getByRole("button", { name: /Next/ }).click()
  await page.getByRole("checkbox", { name: /Minecraft EULA/ }).check()
  await page.getByRole("button", { name: "Create Instance" }).click()
  // The list isn't refreshed yet
  await aside(page).getByRole("button", { name: "Edit" }).click()
  await expect(title(page, "Gamma Server")).toBeVisible()
  await tab(page, "Versions")
  await expect(version(page)).toHaveValue("1.19.2")
  release()
  await expect(title(page, "Gamma Server")).toBeVisible()
  await expect(version(page)).toHaveValue("1.19.2")
})

test("changes from Console view are kept in the Edit window", async ({ page }) => {
  await page.route("**/api/settings", (route) => route.fulfill({ json: { ...MOCK_SETTINGS, layout: "console" } }))
  await page.route("**/api/instances/*/server-properties", (route) => route.fulfill({ json: { bedrock: false, current: {}, fields: [
    { key: "motd", env: "MOTD", label: "Message", type: "text", default: "", help: "", options: null, min: null, max: null, max_length: 512 },
  ] } }))
  await page.reload()
  await select(page, "Alpha Server")
  await page.getByTestId("console-view").getByRole("tab", { name: "Server Settings" }).click()
  await page.getByLabel("Message").fill("changed")
  await aside(page).getByRole("button", { name: "Folder" }).click()
  await tab(page, "Server Settings")
  await expect(page.getByLabel("Message")).toHaveValue("changed")
  await expect(page.getByText("Unsaved Changes")).toBeVisible()
})

// #362
test("Modrinth's shorter names for installed mods aren't unsaved changes, and own changes stay", async ({ page }) => {
  await page.route("**/api/instances/beta/config", (route) => route.fulfill({ json: { ...CONFIGS.beta, environment: {
    ...CONFIGS.beta.environment, MODRINTH_PROJECTS: "AANobbMI,sodium,P7dR8mSH", RESOURCE_PACKS_MODRINTH: "w0TnApzs" } } }))
  const release = await hold(page, "**/api/mods/metadata?modrinth_ids=AANobbMI**", [
    { id: "sodium", requested_id: "AANobbMI", name: "Sodium", provider: "modrinth" }, { id: "fabric-api", requested_id: "P7dR8mSH", name: "Fabric API", provider: "modrinth" }])
  await page.route("**/api/mods/metadata?modrinth_ids=w0TnApzs**", (route) => route.fulfill({ json: [{ id: "faithful-32x", requested_id: "w0TnApzs", name: "Faithful", provider: "modrinth" }] }))
  // They're looked up again once the shorter names are in the settings
  const shortNames = Promise.all(["sodium,fabric-api", "faithful-32x"].map((ids) => page.waitForResponse(`**/api/mods/metadata?modrinth_ids=${ids}&**`)))
  await select(page, "Beta Server")
  await aside(page).getByRole("button", { name: "Edit" }).click()
  await tab(page, "Versions")
  await version(page).fill("1.21")
  release()
  await shortNames
  await expect(version(page)).toHaveValue("1.21")
  await version(page).fill("1.21.1") // as it was loaded
  await expect(page.getByText("Unsaved Changes")).toHaveCount(0)
  await version(page).fill("1.21")
  await expect(page.getByText("Unsaved Changes")).toBeVisible()
  await page.getByRole("button", { name: "Save Changes" }).click()
  await page.getByRole("button", { name: "OK" }).click()
  await expect.poll(() => puts.length).toBe(0) // the route above answers
  await page.getByRole("button", { name: "OK" }).click()
  await version(page).fill("1.20")
  await expect(page.getByText("Unsaved Changes")).toBeVisible()
  await version(page).fill("1.21")
  await expect(page.getByText("Unsaved Changes")).toHaveCount(0)
})

for (const where of ["Edit", "Add Instance"]) {
  test(`a version list that can't be loaded says so and can be tried again in ${where}`, async ({ page, errors }) => {
    errors.expect(/502/, /Failed to fetch MC versions/)
    let down = true
    await page.route("**/api/meta/versions", (route) => down ? route.fulfill({ status: 502, json: { detail: "Couldn't load the list of Minecraft versions." } }) : route.fallback())
    await page.reload()
    if (where === "Edit") {
      await select(page, "Alpha Server")
      await aside(page).getByRole("button", { name: "Edit" }).click()
      await tab(page, "Versions")
    } else {
      await page.getByRole("button", { name: "Add Instance" }).click()
    }
    const problem = page.getByRole("alert").filter({ hasText: "Couldn't load the list of Minecraft versions." })
    await expect(problem).toBeVisible()
    down = false
    await problem.getByRole("button", { name: "Try again" }).click()
    await expect(problem).toHaveCount(0)
    await expect(page.getByText("1.21.1", { exact: true }).first()).toBeVisible()
  })
}
