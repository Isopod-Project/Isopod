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

test("Files loads the server it was opened for, not the one edited before", async ({ page }) => {
  await select(page, "Alpha Server")
  await aside(page).getByRole("button", { name: "Edit" }).click()
  await tab(page, "Versions")
  await expect(version(page)).toHaveValue("1.20.4")
  await page.keyboard.press("Escape")

  await select(page, "Beta Server")
  await aside(page).getByRole("button", { name: "Files", exact: true }).click()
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
  await page.getByRole("alertdialog").getByRole("button", { name: "Save", exact: true }).click()
  await expect.poll(() => puts.length).toBe(1)
  expect(puts[0]).toMatchObject({ id: "beta", environment: { TYPE: "FABRIC", VERSION: "1.21", MOTD: "beta's" } })
  await expect(page.getByText("Saved. Changes apply on next launch.")).toBeVisible()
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

test.describe("in Console view", () => {
  const consoleView = (page: Page) => page.getByTestId("console-view")
  const servers = (page: Page) => page.getByRole("navigation", { name: "Servers" })
  const server = (page: Page, name: string) => servers(page).getByRole("button", { name, exact: true })
  const discard = (page: Page) => page.getByRole("button", { name: "Discard", exact: true })
  const message = (page: Page) => page.getByLabel("Message")
  const settings = (page: Page) => consoleView(page).getByRole("tab", { name: "Server Settings" }).click()

  test.beforeEach(async ({ page }) => {
    await page.route("**/api/settings", (route) => route.fulfill({ json: { ...MOCK_SETTINGS, layout: "console" } }))
    await page.route("**/api/instances/*/server-properties", (route) => route.fulfill({ json: { bedrock: false, current: {}, fields: [
      { key: "motd", env: "MOTD", label: "Message", type: "text", default: "", help: "", options: null, min: null, max: null, max_length: 512 },
    ] } }))
    await page.reload()
    await select(page, "Alpha Server")
    await settings(page)
    await message(page).fill("changed")
  })

  test("changes are kept in the Edit window and in All Files", async ({ page }) => {
    await aside(page).getByRole("button", { name: "Files", exact: true }).click()
    await tab(page, "Server Settings")
    await expect(message(page)).toHaveValue("changed")
    await expect(page.getByText("Unsaved Changes")).toBeVisible()
    await page.keyboard.press("Escape")
    await page.getByRole("button", { name: "Keep editing" }).click()
    await expect(message(page)).toHaveValue("changed")
    await page.keyboard.press("Escape")
    await discard(page).click()

    await settings(page)
    await expect(message(page)).toHaveValue("alpha's")
    await message(page).fill("again")
    // All Files isn't about a server, so it has none of its tabs and nothing to discard
    await page.locator("header").getByRole("button", { name: "All Files" }).click()
    await expect(page.getByRole("heading", { name: "All Files" }).first()).toBeVisible()
    await expect(page.getByRole("button", { name: "Versions", exact: true })).toHaveCount(0)
    await expect(page.getByRole("button", { name: "Configuration", exact: true })).toHaveCount(0)
    await page.keyboard.press("Escape")
    await settings(page)
    await expect(message(page)).toHaveValue("again")
  })

  test("discarded changes don't come back", async ({ page }) => {
    await server(page, "All servers").click()
    await discard(page).click()
    await expect(servers(page)).toHaveCount(0)
    await select(page, "Alpha Server")
    await settings(page)
    await expect(message(page)).toHaveValue("alpha's")
  })

  test("a right-click on another server asks first too", async ({ page }) => {
    await server(page, "Beta Server").click({ button: "right" })
    await page.getByRole("button", { name: "Keep editing" }).click()
    await expect(server(page, "Alpha Server")).toHaveAttribute("aria-current", "true")
    await expect(message(page)).toHaveValue("changed")
    await server(page, "Beta Server").click({ button: "right" })
    await discard(page).click()
    await expect(server(page, "Beta Server")).toHaveAttribute("aria-current", "true")
    await settings(page)
    await expect(message(page)).toHaveValue("beta's")
  })

  const rename = async (page: Page, name: string, to: string) => {
    await server(page, name).click({ button: "right" })
    await page.getByRole("menuitem", { name: "Rename" }).click()
    await page.getByRole("textbox").last().fill(to)
    await page.keyboard.press("Enter")
  }

  test("a rename keeps them, on top of what it changed itself", async ({ page, errors }) => {
    await message(page).fill("alpha's")
    await page.route("**/api/instances/*/server-properties", (route) => route.fulfill({ json: { bedrock: false, current: {}, fields: ["Message", "Difficulty"].map((label) => (
      { key: label.toLowerCase(), env: label === "Message" ? "MOTD" : "DIFFICULTY", label, type: "text", default: "", help: "", options: null, min: null, max: null, max_length: 512 })) } }))
    await consoleView(page).getByRole("tab", { name: "Console" }).click()
    await settings(page)
    await page.getByLabel("Difficulty").fill("hard")
    const renamed = [{ ...MOCK_INSTANCES[0], id: "omega", name: "Omega" }, MOCK_INSTANCES[1]]
    await page.route("**/api/instances/alpha/rename", async (route) => {
      await page.route("**/api/instances", (r) => r.fulfill({ json: renamed }))
      await route.fulfill({ json: { id: "omega" } })
    })
    await page.route("**/api/instances/omega/config", (route) => route.request().method() === "PUT" ? route.fallback()
      : route.fulfill({ json: { ...CONFIGS.alpha, environment: { ...CONFIGS.alpha.environment, MOTD: "Omega", SERVER_NAME: "Omega" } } }))
    errors.expect(/500/, /Failed to fetch config/)
    await page.route("**/api/instances/omega/config", (route) => route.fulfill({ status: 500, json: { detail: "Busy." } }), { times: 1 })
    await rename(page, "Alpha Server", "Omega")
    await expect(server(page, "Omega")).toHaveAttribute("aria-current", "true")
    await page.getByRole("button", { name: "Try again" }).click()
    await expect(page.getByLabel("Difficulty")).toHaveValue("hard")
    await expect(message(page)).toHaveValue("Omega")
    await consoleView(page).getByRole("button", { name: "Save Changes" }).click()
    await page.getByRole("alertdialog").getByRole("button", { name: "Save", exact: true }).click()
    await expect.poll(() => puts.length).toBe(1)
    expect(puts[0]).toMatchObject({ id: "omega", environment: { MOTD: "Omega", SERVER_NAME: "Omega", DIFFICULTY: "hard" } })
  })

  test("a slow rename doesn't leave the server opened since", async ({ page }) => {
    await message(page).fill("alpha's")
    const release = await hold(page, "**/api/instances/alpha/rename", { id: "omega" })
    await rename(page, "Alpha Server", "Omega")
    await server(page, "Beta Server").click()
    await settings(page)
    await expect(message(page)).toHaveValue("beta's")
    await message(page).fill("mine")
    const listed = page.waitForResponse((r) => new URL(r.url()).pathname === "/api/instances")
    release()
    await (await listed).finished()
    await consoleView(page).getByRole("tab", { name: "Console" }).click()
    await settings(page)
    await expect(server(page, "Beta Server")).toHaveAttribute("aria-current", "true")
    await expect(message(page)).toHaveValue("mine")
  })

  test("a new server with a deleted one's name gets nothing of it", async ({ page }) => {
    const releaseDependencies = await hold(page, "**/api/mods/dependencies**", ["fabric-api"])
    await consoleView(page).getByRole("tab", { name: "Plugins" }).click()
    await consoleView(page).getByRole("button", { name: /Download (Mods|Plugins)/ }).first().click()
    await page.getByRole("button", { name: "Add with Deps" }).first().click()
    const releaseMods = await hold(page, "**/api/instances/alpha/mods", [{ id: "chunky", name: "Chunky", filename: "chunky.jar", enabled: true, source: "file" }])
    const asked = page.waitForRequest("**/api/instances/alpha/mods")
    await settings(page)
    await consoleView(page).getByRole("tab", { name: "Plugins" }).click()
    await asked
    let list = MOCK_INSTANCES
    const fresh = { ...CONFIGS.alpha, environment: { ...CONFIGS.alpha.environment, MOTD: "new" } }
    await page.route("**/api/instances/alpha", (route) => { list = [MOCK_INSTANCES[1]]; return route.fulfill({ json: { message: "deleted" } }) })
    await page.route("**/api/instances", (route) => {
      if (route.request().method() !== "POST") return route.fulfill({ json: list })
      list = MOCK_INSTANCES
      return route.fulfill({ json: MOCK_INSTANCES[0] })
    })
    await aside(page).getByRole("button", { name: "Delete" }).click()
    await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click()
    await expect(page.getByRole("main").getByText("Alpha Server")).toHaveCount(0)
    await page.route("**/api/instances/alpha/config", (route) => route.request().method() === "PUT" ? route.fallback() : route.fulfill({ json: fresh }))
    await page.getByRole("button", { name: "Add Instance" }).click()
    await page.getByPlaceholder("e.g. My Modded World").fill("Alpha Server")
    await page.getByRole("button", { name: /Next/ }).click()
    await page.getByRole("checkbox", { name: /Minecraft EULA/ }).check()
    await page.getByRole("button", { name: "Create Instance" }).click()
    await expect(server(page, "Alpha Server")).toHaveAttribute("aria-current", "true")
    await settings(page)
    await expect(message(page)).toHaveValue("new")
    await expect(page.getByText("Unsaved Changes")).toHaveCount(0)
    await consoleView(page).getByRole("tab", { name: "Plugins" }).click()
    await page.getByRole("button", { name: "Back to Plugins" }).click()
    const none = page.getByText(/No plugins installed/)
    await expect(none).toBeVisible()
    const late = Promise.all([page.waitForResponse("**/api/instances/alpha/mods"), page.waitForResponse("**/api/mods/dependencies**")])
    releaseDependencies()
    releaseMods()
    for (const response of await late) await response.finished()
    await page.evaluate(() => new Promise((resolve) => setTimeout(resolve, 200))) // time for anything wrong to show up
    await expect(none).toBeVisible()
    expect(puts).toEqual([])
  })

  test("Update keeps them", async ({ page }) => {
    let checks = 0
    await page.route("**/api/instances", (route) => route.fulfill({ json: MOCK_INSTANCES.map((inst) => ({ ...inst, has_compose: true })) }))
    await page.route("**/api/meta/versions", (route) => route.fulfill({ json: { versions: [{ id: "1.21.1", type: "release" }, { id: "1.20.4", type: "release" }] } }))
    await page.route("**/api/instances/*/status", (route) => route.fulfill({ json: { instance_id: "alpha", is_running: false, is_ready: false, containers: [], version: "1.20.4" } }))
    await page.reload()
    await select(page, "Alpha Server")
    await settings(page)
    await message(page).fill("changed")
    await page.route("**/api/mods/check-compatibility", (route) => { checks++; return route.fulfill({ json: { compatible: [], incompatible: [], unchecked: [] } }) })
    await aside(page).getByRole("button", { name: "Update to 1.21.1" }).click()
    await page.getByRole("button", { name: "Change to 1.21.1" }).click()
    await expect(version(page)).toHaveValue("1.21.1")
    await tab(page, "Server Settings")
    await expect(message(page)).toHaveValue("changed")
    expect(checks).toBe(1)
  })
})

test("mods installed with late dependencies go to the server they were added to", async ({ page }) => {
  const release = await hold(page, "**/api/mods/dependencies**", ["fabric-api"])
  await select(page, "Alpha Server")
  await aside(page).getByRole("button", { name: "Edit" }).click()
  await tab(page, "Plugins")
  await page.getByRole("button", { name: /Download (Mods|Plugins)/ }).first().click()
  await page.getByRole("button", { name: "Add with Deps" }).first().click()
  await page.keyboard.press("Escape")
  if (await title(page, "Alpha Server").isVisible()) await page.keyboard.press("Escape")
  await expect(title(page, "Alpha Server")).toHaveCount(0)

  await select(page, "Beta Server")
  await aside(page).getByRole("button", { name: "Edit" }).click()
  await tab(page, "Mods")
  await expect(page.getByText(/No mods installed/)).toBeVisible()
  // Nothing may be asked of Beta that would hide a wrong row again
  const asked: string[] = []
  page.on("request", (request) => { if (request.url().endsWith("/beta/mods")) asked.push(request.url()) })
  release()
  await expect.poll(() => puts.length).toBe(1)
  expect(puts[0]).toMatchObject({ id: "alpha", environment: { TYPE: "PAPER", MOTD: "alpha's", MODRINTH_PROJECTS: "lithium,fabric-api" } })
  await expect(page.getByText(/No mods installed/)).toBeVisible()
  await expect(page.getByText("Installing...")).toHaveCount(0)
  await expect(page.getByText("Unsaved Changes")).toHaveCount(0)
  expect(asked).toEqual([])
})

test("late resource packs of the server before are ignored", async ({ page }) => {
  await page.route("**/api/instances/alpha/config", (route) => route.fulfill({ json: { ...CONFIGS.alpha, environment: { ...CONFIGS.alpha.environment, RESOURCE_PACKS_MODRINTH: "faithful" } } }))
  const release = await hold(page, "**/api/mods/metadata?modrinth_ids=faithful**", [{ id: "faithful", name: "Faithful 32x", provider: "modrinth" }])
  await select(page, "Alpha Server")
  const asked = page.waitForRequest("**/api/mods/metadata?modrinth_ids=faithful**")
  await aside(page).getByRole("button", { name: "Edit" }).click()
  await asked
  await page.keyboard.press("Escape")
  await select(page, "Beta Server")
  await aside(page).getByRole("button", { name: "Edit" }).click()
  await tab(page, "Resource Packs")
  await expect(page.getByText("Resource Packs (0 selected)")).toBeVisible()
  const late = page.waitForResponse("**/api/mods/metadata?modrinth_ids=faithful**")
  release()
  await (await late).finished()
  await tab(page, "Versions")
  await tab(page, "Resource Packs")
  await expect(page.getByText("Resource Packs (0 selected)")).toBeVisible()
  await expect(page.getByText("Faithful 32x")).toHaveCount(0)
})

test("users of one server can't be saved into another", async ({ page }) => {
  const player = (name: string) => ({ name, uuid: "", level: 0, is_op: false, whitelisted: true, active: true })
  const saved: string[] = []
  let releaseSave = () => {}
  const saving = new Promise<void>((resolve) => { releaseSave = resolve })
  await page.route("**/api/instances/*/users", async (route) => {
    if (route.request().method() === "PUT") {
      saved.push(idOf(route))
      await saving
      return route.fulfill({ json: { message: "Alpha's users are saved." } })
    }
    return route.fulfill({ json: [player("Alex")] })
  })
  const releaseBeta = await hold(page, "**/api/instances/beta/users", [player("Bea")])
  const save = page.getByRole("button", { name: "Save User Configuration" })
  await select(page, "Alpha Server")
  await aside(page).getByRole("button", { name: "Edit" }).click()
  await tab(page, "User Management")
  await expect(page.getByText("Alex", { exact: true })).toBeVisible()
  await save.click()
  await page.keyboard.press("Escape")
  await expect(title(page, "Alpha Server")).toHaveCount(0)

  await select(page, "Beta Server")
  await aside(page).getByRole("button", { name: "Edit" }).click()
  await tab(page, "User Management")
  releaseSave()
  await expect(page.getByText("Alpha's users are saved.")).toBeVisible()
  await expect(save.locator(".animate-spin")).toHaveCount(0) // done saving
  await expect(save).toBeDisabled()
  await expect(page.getByText("Alex", { exact: true })).toHaveCount(0)
  releaseBeta()
  await expect(page.getByText("Bea", { exact: true })).toBeVisible()
  await expect(save).toBeEnabled()
  expect(saved).toEqual(["alpha"])
})

// #362
test("Add with Deps leaves no unsaved changes, and keeps those there were", async ({ page }) => {
  await page.route("**/api/mods/dependencies**", (route) => route.fulfill({ json: ["P7dR8mSH"] }))
  await page.route("**/api/mods/metadata?modrinth_ids=lithium,P7dR8mSH**", (route) => route.fulfill({ json: [
    { id: "lithium", requested_id: "lithium", name: "Lithium", provider: "modrinth" }, { id: "fabric-api", requested_id: "P7dR8mSH", name: "Fabric API", provider: "modrinth" }] }))
  const add = async () => {
    const shortNames = page.waitForResponse("**/api/mods/metadata?modrinth_ids=lithium,fabric-api&**")
    await tab(page, "Mods")
    await page.getByRole("button", { name: "Download Mods" }).first().click()
    await page.getByRole("button", { name: "Add with Deps" }).first().click()
    await shortNames
  }
  await select(page, "Beta Server")
  await aside(page).getByRole("button", { name: "Edit" }).click()
  await add()
  await tab(page, "Versions")
  await expect(version(page)).toHaveValue("1.21.1")
  await expect(page.getByText("Unsaved Changes")).toHaveCount(0)
  expect(puts).toHaveLength(1)

  await page.reload()
  await select(page, "Beta Server")
  await aside(page).getByRole("button", { name: "Edit" }).click()
  await tab(page, "Versions")
  await version(page).fill("1.21")
  await add()
  await tab(page, "Versions")
  await expect(version(page)).toHaveValue("1.21")
  await expect(page.getByText("Unsaved Changes")).toBeVisible()
  // The change isn't saved along with the mods
  expect(puts[1]).toMatchObject({ id: "beta", environment: { VERSION: "1.21.1", MODRINTH_PROJECTS: "lithium,P7dR8mSH" } })
})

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
  await page.getByRole("alertdialog").getByRole("button", { name: "Save", exact: true }).click()
  await expect.poll(() => puts.length).toBe(0) // the route above answers
  await expect(page.getByText("Unsaved Changes")).toHaveCount(0) // saved
  await version(page).fill("1.20")
  await expect(page.getByText("Unsaved Changes")).toBeVisible()
  await version(page).fill("1.21")
  await expect(page.getByText("Unsaved Changes")).toHaveCount(0)
})

test("a mod that's configured with its project ID stays off or removed after another save", async ({ page }) => {
  const saves: Record<string, string>[] = []
  await page.route("**/api/instances/beta/config", (route) => {
    if (route.request().method() === "PUT") saves.push(route.request().postDataJSON().environment)
    return route.fulfill({ json: { ...CONFIGS.beta, environment: { ...CONFIGS.beta.environment, MODRINTH_PROJECTS: "P7dR8mSH,AANobbMI,lithium" } } })
  })
  await page.route("**/api/mods/metadata?modrinth_ids=P7dR8mSH**", (route) => route.fulfill({ json: [["fabric-api", "P7dR8mSH"], ["sodium", "AANobbMI"], ["lithium", "lithium"]]
    .map(([id, requested_id]) => ({ id, requested_id, name: id, provider: "modrinth" })) }))
  const mods = [["P7dR8mSH", "Fabric API"], ["AANobbMI", "Sodium"]].map(([id, name]) => ({ id, name, filename: `${name}.jar`, version: "1", enabled: true, size: 1, modified: 0, modified_str: "", source: "file", provider: "modrinth" }))
  await page.route("**/api/instances/beta/mods", (route) => route.fulfill({ json: mods }))
  for (const change of ["toggle", "delete"]) await page.route(`**/api/instances/beta/mods/${change}`, (route) => route.fulfill({ json: {} }))
  // Looked up again under the shorter names
  const again = page.waitForResponse("**/api/mods/metadata?modrinth_ids=fabric-api,sodium,lithium&**")
  await select(page, "Beta Server")
  await aside(page).getByRole("button", { name: "Edit" }).click()
  await again
  await tab(page, "Mods")
  await page.getByRole("row", { name: /Fabric API/ }).dblclick()
  await page.getByRole("row", { name: /sodium/i }).click()
  await page.keyboard.press("Delete")
  await page.getByRole("alertdialog").getByRole("button", { name: "Remove", exact: true }).click()
  await tab(page, "Versions")
  await version(page).fill("1.21")
  await page.getByRole("button", { name: "Save Changes" }).click()
  await page.getByRole("alertdialog").getByRole("button", { name: "Save", exact: true }).click()
  await expect.poll(() => saves.length).toBe(1)
  expect(saves[0]).toMatchObject({ MODRINTH_PROJECTS: "lithium", MODRINTH_DISABLED: "fabric-api" })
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
