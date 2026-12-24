import { test, expect, MOCK_INSTANCES, routeServerProperties, consoleStream } from "./fixtures"
import type { Page, Route } from "@playwright/test"

const LOGS = [
  "[12:00:00] [Server thread/INFO]: Starting minecraft server version 1.21.1",
  "[12:00:01] [Server thread/INFO]: Preparing spawn area",
  "[12:00:02] [Server thread/INFO]: Done (3.1s)! For help, type \"help\"",
  "[12:00:03] [Server thread/INFO]: Alex joined the game",
].join("\n")

const VERSIONS = [
  { id: "1.21.1", type: "release", releaseTime: "2024-08-08T00:00:00Z" },
  { id: "1.20.4", type: "release", releaseTime: "2023-12-07T00:00:00Z" },
]

const ENV = { TYPE: "FABRIC", VERSION: "1.20.4", MOTD: "Hi", SEED: "", MODRINTH_PROJECTS: "sodium" }

let configPuts: { environment: Record<string, string> }[]
let saveAnswer: Promise<void> | undefined // Holds back the answers to saves

async function openEdit(page: Page, env: Record<string, string> = ENV) {
  configPuts = []
  saveAnswer = undefined
  let saved = { image: "itzg/minecraft-server", environment: env }
  await page.route("**/api/instances/alpha/config", async (route) => {
    if (route.request().method() === "PUT") {
      saved = route.request().postDataJSON()
      configPuts.push(saved)
      await saveAnswer
      return route.fulfill({ json: { message: "Config updated", snapshot: null } })
    }
    return route.fulfill({ json: saved })
  })
  await page.route("**/api/meta/versions", (route) => route.fulfill({ json: { versions: VERSIONS } }))
  await page.goto("/")
  await page.getByRole("main").getByText("Alpha Server").click()
  await page.locator("aside").getByRole("button", { name: "Edit" }).click()
  await expect(page.getByRole("heading", { name: "Editing: Alpha Server" })).toBeVisible()
}

async function saveAndConfirm(page: Page) {
  await page.getByRole("button", { name: "Save Changes" }).click()
  await expect(page.getByText("Save changes to instance configuration?")).toBeVisible()
  await page.getByRole("alertdialog").getByRole("button", { name: "Save", exact: true }).click()
  await expect.poll(() => configPuts.length).toBe(1)
  return configPuts[0].environment
}

const selectWith = (page: Page, value: string) => page.locator("select").filter({ has: page.locator(`option[value="${value}"]`) })
const logBox = (page: Page) => page.getByTestId("console-output")

// As on http://<network address>. What's copied can then only be read while it's copied.
const withoutClipboard = (page: Page) => page.evaluate(() => {
  Object.defineProperty(navigator, "clipboard", { value: undefined })
  document.addEventListener("copy", () => {
    const area = document.activeElement as HTMLTextAreaElement
    ;(window as any).copied = area.value.slice(area.selectionStart, area.selectionEnd)
  })
})

test.describe("Console tab", () => {
  test.beforeEach(async ({ page }) => {
    await page.route("**/api/instances/alpha/console/stream", (route) => route.fulfill(consoleStream("run1", "running", LOGS)))
    await openEdit(page)
  })

  test("Simplified hides routine lines that Verbose shows", async ({ page }) => {
    await expect(logBox(page)).toContainText("Alex joined the game")
    await expect(logBox(page)).not.toContainText("Preparing spawn area")
    await page.getByRole("button", { name: "Verbose" }).click()
    await expect(logBox(page)).toContainText("Preparing spawn area")
    await page.getByRole("button", { name: "Simplified" }).click()
    await expect(logBox(page)).not.toContainText("Preparing spawn area")
  })

  test("Simplified shows why Java refused to start (#56)", async ({ page }) => {
    const log = ["Loading libraries", "Unrecognized VM option 'Nope'", "Error: Could not create the Java Virtual Machine.",
      "Error occurred during initialization of VM", "Multiple garbage collectors selected", "Unpacking files"].join("\n")
    await page.route("**/api/instances/alpha/console/stream", (route) => route.fulfill(consoleStream("run1", "exited", log)))
    await page.reload()
    await openEdit(page)
    for (const line of ["Unrecognized VM option 'Nope'", "Could not create the Java", "Multiple garbage collectors selected"])
      await expect(logBox(page)).toContainText(line)
    await expect(logBox(page)).not.toContainText("Loading libraries")
    await expect(logBox(page)).not.toContainText("Unpacking files")
  })

  test("Copy works over plain HTTP, without navigator.clipboard", async ({ page }) => {
    await expect(logBox(page)).toContainText("Alex joined the game")
    await withoutClipboard(page)
    await page.getByTitle("Copy log output to clipboard").click()
    await expect(page.getByTitle("Copy log output to clipboard")).toHaveText("Copied")
    expect(await page.evaluate(() => (window as any).copied)).toContain("Alex joined the game")
  })

  test("The logo stays above the log in both views and out of it", async ({ page }) => {
    const logo = page.getByTestId("console-logo")
    await expect(logo).toBeVisible()
    await expect(logBox(page).locator("svg")).toHaveCount(0)
    await page.getByRole("button", { name: "Verbose" }).click()
    await expect(logo).toBeVisible()
    await page.getByPlaceholder("Search", { exact: true }).fill("Isopod")
    await expect(page.getByText("No match")).toBeVisible()
  })

  test("Wrap lines switches between wrapping and horizontal scrolling", async ({ page }) => {
    await expect(logBox(page)).toHaveClass(/whitespace-pre-wrap/)
    await page.getByLabel("Wrap lines").uncheck()
    await expect(logBox(page)).toHaveClass(/overflow-x-auto/)
    await expect(logBox(page)).not.toHaveClass(/whitespace-pre-wrap/)
  })

  test("Color lines can be turned off", async ({ page }) => {
    await page.getByLabel("Color lines").uncheck()
    await expect(page.getByLabel("Color lines")).not.toBeChecked()
  })

  test("Clear empties the view, and Refresh fetches the log again", async ({ page }) => {
    let fetches = 0
    await page.route("**/api/instances/alpha/console/stream", (route) => {
      fetches++
      return route.fulfill(consoleStream("run1", "running", LOGS))
    })
    await expect(logBox(page)).toContainText("Alex joined the game")
    await page.getByTitle("Clear console view").click()
    await expect(logBox(page)).not.toContainText("Alex joined the game")
    await page.getByTitle("Reconnect to the server's live output").click()
    await expect.poll(() => fetches).toBeGreaterThan(0)
    await expect(logBox(page)).toContainText("Alex joined the game")
  })

  test("Search counts matches and Find steps through them", async ({ page }) => {
    await page.getByRole("button", { name: "Verbose" }).click()
    const search = page.getByPlaceholder("Search", { exact: true })
    await search.fill("Server thread")
    await expect(page.getByText("1 of 4")).toBeVisible()
    // The first Find jumps to the first match; later ones move on
    const find = page.getByRole("button", { name: "Find", exact: true })
    await find.click()
    await expect(page.getByText("1 of 4")).toBeVisible()
    await find.click()
    await expect(page.getByText("2 of 4")).toBeVisible()
    await search.press("Enter")
    await expect(page.getByText("3 of 4")).toBeVisible()
    await search.fill("creeper")
    await expect(page.getByText("No match")).toBeVisible()
    await expect(find).toBeDisabled()
  })
})

test.describe("Console commands", () => {
  let commands: string[]

  test.beforeEach(async ({ page }) => {
    commands = []
    await page.route("**/api/instances", (route) =>
      route.fulfill({ json: MOCK_INSTANCES.map((inst) => ({ ...inst, has_compose: true })) }),
    )
    await page.route("**/api/instances/*/status", (route) =>
      route.fulfill({ json: { instance_id: "alpha", is_running: true, is_ready: true, containers: [] } }),
    )
    await page.route("**/api/instances/alpha/command", (route) => {
      commands.push(route.request().postDataJSON().command)
      return route.fulfill({ json: { output: "ok", success: true } })
    })
    await openEdit(page)
  })

  const input = (page: Page) => page.getByRole("textbox", { name: "Console command" })

  test("Enter and Send both run the command", async ({ page }) => {
    await input(page).fill("list")
    await input(page).press("Enter")
    await expect(input(page)).toHaveValue("")
    await input(page).fill("say hi")
    await page.getByRole("button", { name: "Send", exact: true }).click()
    await expect.poll(() => commands).toEqual(["list", "say hi"])
  })

  test("Up and Down walk the command history and return to the draft", async ({ page }) => {
    for (const cmd of ["list", "say hi"]) {
      await input(page).fill(cmd)
      await input(page).press("Enter")
      await expect(input(page)).toHaveValue("")
    }
    await input(page).fill("half typed")
    await input(page).press("ArrowUp")
    await expect(input(page)).toHaveValue("say hi")
    await input(page).press("ArrowUp")
    await expect(input(page)).toHaveValue("list")
    // The oldest entry stays put
    await input(page).press("ArrowUp")
    await expect(input(page)).toHaveValue("list")
    await input(page).press("ArrowDown")
    await expect(input(page)).toHaveValue("say hi")
    await input(page).press("ArrowDown")
    await expect(input(page)).toHaveValue("half typed")
  })

  test("an empty command is not sent", async ({ page }) => {
    await input(page).press("Enter")
    await page.getByRole("button", { name: "Send", exact: true }).click()
    expect(commands).toEqual([])
  })

  test("the footer stops the server", async ({ page }) => {
    let stopped = false
    await page.route("**/api/instances/alpha/stop", (route) => {
      stopped = true
      return route.fulfill({ json: {} })
    })
    await page.getByRole("region", { name: "Server controls" }).getByRole("button", { name: "Stop", exact: true }).click()
    await expect.poll(() => stopped).toBe(true)
  })
})

test.describe("Edit footer on a stopped server", () => {
  test("Start launches it, and Console returns to the log", async ({ page }) => {
    let started = false
    await page.route("**/api/instances/alpha/start", (route) => {
      started = true
      return route.fulfill({ json: {} })
    })
    await openEdit(page)
    await page.getByRole("button", { name: "World", exact: true }).click()
    await page.getByRole("region", { name: "Server controls" }).getByRole("button", { name: "Console" }).click()
    await expect(page.getByRole("textbox", { name: "Console command" })).toBeVisible()
    await page.getByRole("region", { name: "Server controls" }).getByRole("button", { name: "Start", exact: true }).click()
    await expect.poll(() => started).toBe(true)
  })
})

test.describe("Versions tab", () => {
  let checks: unknown[]

  test.beforeEach(async ({ page }) => {
    checks = []
    await page.route("**/api/mods/check-compatibility", (route) => {
      checks.push(route.request().postDataJSON())
      return route.fulfill({
        json: { compatible: [{ id: "sodium", name: "Sodium", provider: "modrinth" }], incompatible: [] },
      })
    })
    await openEdit(page)
    await page.getByRole("button", { name: "Versions", exact: true }).click()
  })

  test("clicking a version checks mod compatibility, and Change saves the new version", async ({ page }) => {
    await page.getByText("1.21.1", { exact: true }).click()
    await expect(page.getByRole("heading", { name: "Change Minecraft Version" })).toBeVisible()
    await expect(page.getByText("1 mod is compatible")).toBeVisible()
    expect(checks).toEqual([expect.objectContaining({ mc_version: "1.21.1", loader: "FABRIC", modrinth_ids: ["sodium"] })])

    await page.getByRole("button", { name: "Change to 1.21.1" }).click()
    await expect(page.getByRole("heading", { name: "Change Minecraft Version" })).toBeHidden()
    const env = await saveAndConfirm(page)
    expect(env).toMatchObject({ VERSION: "1.21.1", MODRINTH_PROJECTS: "sodium" })
  })

  test("a failed check isn't shown as all clear, and continuing keeps the mods", async ({ page, errors }) => {
    errors.expect(/502/, /Compatibility check failed/)
    await page.route("**/api/mods/check-compatibility", (route) => route.fulfill({ status: 502, json: { detail: "Modrinth is down." } }))
    await page.getByText("1.21.1", { exact: true }).click()
    const alert = page.getByRole("alert")
    await expect(alert).toContainText("Couldn't check mod compatibility")
    await expect(alert).toContainText("Modrinth is down.")
    await expect(page.getByText(/^(No mods to check|.*compatible$)/)).toHaveCount(0)
    await expect(page.getByRole("button", { name: "Change to 1.21.1" })).toHaveCount(0)

    await page.getByRole("button", { name: "Continue anyway" }).click()
    const env = await saveAndConfirm(page)
    expect(env).toMatchObject({ VERSION: "1.21.1", MODRINTH_PROJECTS: "sodium" })
  })

  test("Check again repeats a failed check", async ({ page, errors }) => {
    errors.expect(/502/, /Compatibility check failed/)
    await page.route("**/api/mods/check-compatibility", (route) => route.fulfill({ status: 502, json: { detail: "no" } }), { times: 1 })
    await page.getByText("1.21.1", { exact: true }).click()
    await page.getByRole("button", { name: "Check again" }).click()
    await expect(page.getByText("1 mod is compatible")).toBeVisible()
    await expect(page.getByRole("button", { name: "Change to 1.21.1" })).toBeVisible()
    await expect(page.getByRole("alert")).toHaveCount(0)
  })

  test("mods that couldn't be checked are named and kept as they are", async ({ page }) => {
    await openEdit(page, { ...ENV, MODRINTH_PROJECTS: "sodium:AAAAAAAA,oldmod,lithium:BBBBBBBB" })
    await page.getByRole("button", { name: "Versions", exact: true }).click()
    await page.route("**/api/mods/check-compatibility", (route) => route.fulfill({ json: {
      compatible: [{ id: "sodium", provider: "modrinth" }],
      incompatible: [{ id: "oldmod", provider: "modrinth" }],
      unchecked: [{ id: "lithium", provider: "modrinth" }],
    } }))
    await page.getByText("1.21.1", { exact: true }).click()
    await expect(page.getByRole("alert")).toContainText("Couldn't check 1 of your mods")
    await expect(page.getByRole("alert")).toContainText("lithium")
    await page.getByRole("button", { name: "Continue anyway" }).click()
    const env = await saveAndConfirm(page)
    expect(env.MODRINTH_PROJECTS).toBe("sodium,lithium:BBBBBBBB")
  })

  test("the buttons stay in view with hundreds of unchecked mods", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    await page.route("**/api/mods/check-compatibility", (route) => route.fulfill({ json: {
      compatible: [], incompatible: [], unchecked: Array.from({ length: 300 }, (_, i) => ({ id: `some-long-mod-${i}`, provider: "modrinth" })),
    } }))
    await page.getByText("1.21.1", { exact: true }).click()
    await expect(page.getByRole("alert")).toContainText("some-long-mod-299")
    await expect(page.getByRole("button", { name: "Continue anyway" })).toBeInViewport({ ratio: 1 })
    await expect(page.getByRole("heading", { name: "Change Minecraft Version" })).toBeInViewport({ ratio: 1 })
  })

  test("saving names the mods that couldn't be downloaded", async ({ page }) => {
    await page.route("**/api/instances/alpha/config", (route) => route.request().method() === "PUT"
      ? route.fulfill({ json: { downloaded: [], failed: ["sodium"], reasons: { sodium: "It doesn't match its hash." } } })
      : route.fallback())
    await page.getByText("1.21.1", { exact: true }).click()
    await page.getByRole("button", { name: "Change to 1.21.1" }).click()
    await page.getByRole("button", { name: "Save Changes" }).click()
    await page.getByRole("alertdialog").getByRole("button", { name: "Save", exact: true }).click()
    await expect(page.getByText("Some Mods Weren't Downloaded")).toBeVisible()
    await expect(page.getByText("sodium: It doesn't match its hash.")).toBeVisible()
  })

  test("a failed restart doesn't hide which mods couldn't be downloaded", async ({ page, errors }) => {
    errors.expect(/500/, /Restart failed/)
    await page.route("**/api/instances/alpha/status", (route) => route.fulfill({ json: { instance_id: "alpha", is_running: true, is_ready: true, containers: [] } }))
    await page.route("**/api/instances/alpha/restart", (route) => route.fulfill({ status: 500, json: { detail: "Docker is busy" } }))
    await page.route("**/api/instances", (route) => route.fulfill({ json: MOCK_INSTANCES.map((inst) => ({ ...inst, has_compose: true })) }))
    await openEdit(page)
    await page.route("**/api/instances/alpha/config", (route) => route.request().method() === "PUT"
      ? route.fulfill({ json: { downloaded: [], failed: ["sodium"], reasons: { sodium: "It doesn't match its hash." } } })
      : route.fallback())
    await page.getByRole("button", { name: "Versions", exact: true }).click()
    await page.getByText("1.21.1", { exact: true }).click()
    await page.getByRole("button", { name: "Change to 1.21.1" }).click()
    await page.getByRole("button", { name: "Save Changes" }).click()
    await expect(page.getByText("Apply changes and restart the server now?")).toBeVisible()
    await page.getByRole("alertdialog").getByRole("button", { name: "Save and restart", exact: true }).click()
    await expect(page.getByText(/Docker is busy/)).toBeVisible()
    await page.getByRole("button", { name: "OK" }).click()
    await expect(page.getByText("sodium: It doesn't match its hash.")).toBeVisible()
  })

  test("Cancel leaves the version alone", async ({ page }) => {
    await page.getByText("1.21.1", { exact: true }).click()
    await page.getByRole("button", { name: "Cancel" }).click()
    await expect(page.getByRole("heading", { name: "Change Minecraft Version" })).toBeHidden()
    await expect(page.getByRole("button", { name: "Save Changes" })).toBeDisabled()
  })

  test("Escape closes the version window but not the Edit window", async ({ page }) => {
    await page.getByText("1.21.1", { exact: true }).click()
    await page.keyboard.press("Escape")
    await expect(page.getByRole("heading", { name: "Change Minecraft Version" })).toBeHidden()
    await expect(page.getByRole("heading", { name: "Editing: Alpha Server" })).toBeVisible()
  })

  test("clicking the current version does nothing", async ({ page }) => {
    await page.getByText("1.20.4", { exact: true }).last().click()
    await expect(page.getByRole("heading", { name: "Change Minecraft Version" })).toHaveCount(0)
  })
})

test.describe("Loaders tab", () => {
  test.beforeEach(async ({ page }) => {
    await page.route(/\/api\/meta\/loaders\/fabric/i, (route) => route.fulfill({ json: [{ id: "0.16.5", stable: true }, { id: "0.16.4", stable: true }] }))
    await page.route(/\/api\/meta\/loaders\/quilt/i, (route) => route.fulfill({ json: [{ id: "0.27.0", stable: true }] }))
    await openEdit(page)
    await page.getByRole("button", { name: "Loaders", exact: true }).click()
  })

  test("pinning a loader version saves it under the loader's variable", async ({ page }) => {
    await page.getByText("0.16.4", { exact: true }).click()
    const env = await saveAndConfirm(page)
    expect(env).toMatchObject({ TYPE: "FABRIC", FABRIC_LOADER_VERSION: "0.16.4" })
  })

  test("switching loader saves the new TYPE", async ({ page }) => {
    await page.getByText("Quilt", { exact: true }).click()
    await expect(page.getByText("0.27.0", { exact: true })).toBeVisible()
    const env = await saveAndConfirm(page)
    expect(env.TYPE).toBe("QUILT")
  })

  test("Latest Recommended clears a pinned version", async ({ page }) => {
    await page.getByText("0.16.4", { exact: true }).click()
    await page.getByText("Latest Recommended").click()
    await expect(page.getByRole("button", { name: "Save Changes" })).toBeDisabled()
  })
})

test.describe("World tab", () => {
  test("seed, level type and structures are saved", async ({ page }) => {
    await openEdit(page)
    await page.getByRole("button", { name: "World", exact: true }).click()
    // Difficulty and game mode moved to Server Settings (#89)
    await expect(page.locator("select").filter({ has: page.locator('option[value="peaceful"]') })).toHaveCount(0)
    await page.getByPlaceholder("Random Seed").fill("12345")
    await selectWith(page, "AMPLIFIED").selectOption("AMPLIFIED")
    await page.getByRole("button", { name: "Enabled" }).click()
    await expect(page.getByRole("button", { name: "Disabled" })).toBeVisible()

    const env = await saveAndConfirm(page)
    expect(env).toMatchObject({
      SEED: "12345",
      LEVEL_TYPE: "AMPLIFIED",
      GENERATE_STRUCTURES: "false",
    })
  })
})

test.describe("Server Settings tab", () => {
  test("shows server.properties values and saves changes as env vars", async ({ page }) => {
    await routeServerProperties(page, false, { MAX_PLAYERS: "12" })
    await openEdit(page)
    await page.getByRole("button", { name: "Server Settings", exact: true }).click()
    // Not set in the environment, so the value comes from server.properties
    await expect(page.getByLabel("Max players")).toHaveValue("12")
    await page.getByLabel("Max players").fill("8")
    await page.getByLabel("Difficulty").selectOption("peaceful")
    await page.getByLabel("Game mode").selectOption("adventure")

    const env = await saveAndConfirm(page)
    expect(env).toMatchObject({ MAX_PLAYERS: "8", DIFFICULTY: "peaceful", MODE: "adventure" })
  })

  test("a dollar sign is saved as typed", async ({ page }) => {
    await page.route("**/api/instances/*/server-properties", (route) => route.fulfill({ json: { bedrock: false, current: {}, fields: [
      { key: "motd", env: "MOTD", label: "Message of the day", type: "text", default: "", help: "", options: null, min: null, max: null, max_length: 512 },
    ] } }))
    await openEdit(page, { ...ENV, MOTD: "Costs $5" })
    await page.getByRole("button", { name: "Server Settings", exact: true }).click()
    const motd = page.getByLabel("Message of the day")
    await expect(motd).toHaveValue("Costs $5")
    await motd.fill("Costs $6")
    // The backend escapes it for Compose
    expect(await saveAndConfirm(page)).toMatchObject({ MOTD: "Costs $6" })
  })

  test("out-of-range values are marked and block saving until fixed (#296)", async ({ page }) => {
    await routeServerProperties(page)
    await openEdit(page)
    await page.getByRole("button", { name: "Server Settings", exact: true }).click()
    const maxPlayers = page.getByLabel("Max players")
    const viewDistance = page.getByLabel("View distance")
    const save = page.getByRole("button", { name: "Save Changes" })
    await maxPlayers.fill("-5")
    await viewDistance.fill("999")
    await expect(maxPlayers).toHaveAttribute("aria-invalid", "true")
    await expect(maxPlayers).toHaveAccessibleDescription("Max players must be between 1 and 10000.")
    await expect(viewDistance).toHaveAccessibleDescription("View distance must be between 2 and 32.")
    await expect(save).toBeDisabled()
    // The reason stays next to the button on other tabs
    await page.getByRole("button", { name: "Configuration" }).click()
    await expect(page.getByRole("alert").filter({ hasText: "View distance must be between 2 and 32." })).toBeVisible()
    await expect(save).toBeDisabled()

    await page.getByRole("button", { name: "Server Settings", exact: true }).click()
    await maxPlayers.fill("5-")
    await expect(maxPlayers).toHaveAccessibleDescription("Max players must be a whole number between 1 and 10000.")
    await maxPlayers.fill("30")
    await viewDistance.fill("32")
    await expect(maxPlayers).not.toHaveAttribute("aria-invalid")
    await expect(page.getByText(/must be/)).toHaveCount(0)
    expect(await saveAndConfirm(page)).toMatchObject({ MAX_PLAYERS: "30", VIEW_DISTANCE: "32" })
  })

  test("an unchanged value outside the limits doesn't block other changes", async ({ page }) => {
    await routeServerProperties(page)
    await openEdit(page, { ...ENV, VIEW_DISTANCE: "48" })
    await page.getByRole("button", { name: "Server Settings", exact: true }).click()
    await page.getByLabel("Max players").fill("8")
    expect(await saveAndConfirm(page)).toMatchObject({ MAX_PLAYERS: "8", VIEW_DISTANCE: "48" })
  })

  test("a cleared field is left to server.properties", async ({ page }) => {
    await routeServerProperties(page)
    await openEdit(page, { ...ENV, MAX_PLAYERS: "20" })
    await page.getByRole("button", { name: "Server Settings", exact: true }).click()
    await page.getByLabel("Max players").fill("")
    const env = await saveAndConfirm(page)
    expect(env).not.toHaveProperty("MAX_PLAYERS")
  })
})

test.describe("Configuration tab", () => {
  test.beforeEach(async ({ page }) => {
    await openEdit(page)
    await page.getByRole("button", { name: "Configuration" }).click()
  })

  test("only the environment variables are called advanced", async ({ page }) => {
    await expect(page.getByRole("heading", { name: "Configuration", exact: true })).toBeVisible()
    const advanced = page.getByRole("region", { name: "Advanced: environment variables" })
    await expect(advanced.getByLabel("Value of MOTD")).toBeVisible()
    for (const everyday of ["RAM", "Restart automatically", "Sleep when empty"]) {
      await expect(page.getByLabel(everyday, { exact: true })).toBeVisible()
      await expect(advanced.getByLabel(everyday, { exact: true })).toHaveCount(0)
    }
    await expect(page.getByText("RAW")).toHaveCount(0)
  })

  test("warns about the replacement heap and still allows saving", async ({ page }) => {
    await page.route("**/api/system/memory-check?**", route => {
      const params = new URL(route.request().url()).searchParams
      return route.fulfill({ json: {
        overcommitted: params.get("instance_id") === "alpha" && params.get("memory") === "8G",
        message: "The host has too little memory.",
      } })
    })
    await page.getByLabel("RAM", { exact: true }).fill("8G")
    await expect(page.getByText("The host has too little memory.")).toBeVisible()
    expect((await saveAndConfirm(page)).MEMORY).toBe("8G")
  })

  test("Save Changes is disabled until something changes", async ({ page }) => {
    await expect(page.getByRole("button", { name: "Save Changes" })).toBeDisabled()
    await page.getByLabel("Value of MOTD").fill("Welcome")
    await expect(page.getByRole("button", { name: "Save Changes" })).toBeEnabled()
  })

  test("an edited variable is saved after confirming", async ({ page }) => {
    await page.getByLabel("Value of MOTD").fill("Welcome")
    const env = await saveAndConfirm(page)
    expect(env.MOTD).toBe("Welcome")
    await expect(page.getByRole("button", { name: "Save Changes" })).toBeDisabled()
  })

  test("cancelling the save sends nothing", async ({ page }) => {
    await page.getByLabel("Value of MOTD").fill("Welcome")
    await page.getByRole("button", { name: "Save Changes" }).click()
    await page.getByRole("button", { name: "Cancel" }).click()
    expect(configPuts).toEqual([])
    await expect(page.getByLabel("Value of MOTD")).toHaveValue("Welcome")
  })

  test("a failed save says why", async ({ page, errors }) => {
    errors.expect(/Failed to load resource/)
    await page.unroute("**/api/instances/alpha/config")
    await page.route("**/api/instances/alpha/config", (route) =>
      route.request().method() === "PUT"
        ? route.fulfill({ status: 500, json: { detail: "Disk full" } })
        : route.fallback(),
    )
    await page.getByLabel("Value of MOTD").fill("Welcome")
    await page.getByRole("button", { name: "Save Changes" }).click()
    await page.getByRole("alertdialog").getByRole("button", { name: "Save", exact: true }).click()
    await expect(page.getByText(/Save Error: .*Disk full/)).toBeVisible()
  })
})

test.describe("Resource Packs tab", () => {
  let searches: (string | null)[]
  const PACK = { id: "faithful", name: "Faithful 32x", author: "Faithful", summary: "Textures", downloads: 10, provider: "modrinth" }

  test.beforeEach(async ({ page }) => {
    searches = []
    await page.route("**/api/mods/search/modrinth?**", (route) => {
      const params = new URL(route.request().url()).searchParams
      if (params.get("class_type") === "resourcepack") searches.push(params.get("q"))
      return route.fulfill({ json: [PACK] })
    })
    await page.route("**/api/mods/metadata?**", (route) => route.fulfill({ json: [] }))
    await openEdit(page)
    await page.getByRole("button", { name: "Resource Packs", exact: true }).click()
  })

  test("adding a pack from search stages it for saving", async ({ page }) => {
    await page.getByRole("button", { name: "Add Packs" }).click()
    await page.getByPlaceholder("Search for textures, packs, assets...").fill("faithful")
    await page.getByRole("button", { name: "Search", exact: true }).click()
    await expect(page.getByText("Faithful 32x")).toBeVisible()
    await page.getByRole("button", { name: "Add", exact: true }).click()
    await expect(page.getByText("Added", { exact: true })).toBeVisible()
    // Adding one doesn't search again for something else
    await page.waitForTimeout(700)
    expect(searches.at(-1)).toBe("faithful")

    const env = await saveAndConfirm(page)
    expect(env.RESOURCE_PACKS_MODRINTH).toBe("faithful")
  })

  test("mods are searched only once the mod search is open", async ({ page, errors }) => {
    errors.expect(/status of 502/, /Mod search failed/)
    const searches: string[] = []
    await page.route("**/api/mods/search/modrinth?**", (route) => {
      if (route.request().url().includes("class_type=resourcepack")) return route.fulfill({ json: [] })
      searches.push(route.request().url())
      return route.fulfill({ status: 502, json: { detail: "Modrinth didn't answer." } })
    })
    await openEdit(page)
    await page.waitForTimeout(700)
    expect(searches).toEqual([])
    await expect(page.getByRole("heading", { name: "Search Failed" })).toHaveCount(0)

    await page.getByRole("button", { name: "Mods", exact: true }).click()
    await page.getByRole("button", { name: "Download Mods" }).click()
    await expect(page.getByRole("heading", { name: "Search Failed" })).toBeVisible()
    expect(searches).toHaveLength(1)
  })

  // Paper can be behind Minecraft (#371). Without an answer it's Minecraft's newest release.
  for (const [answered, answer, version] of [
    ["the version its software runs", { json: { version: "1.20.4" } }, "1.20.4"],
    ["the newest release if nobody knows what it runs", { json: { version: null } }, "1.21.1"],
    ["the newest release if asking fails", { status: 500, json: { detail: "no" } }, "1.21.1"],
  ] as const) test(`a server on the latest version searches for ${answered}`, async ({ page, errors }) => {
    if ("status" in answer) errors.expect(/status of 500/)
    const searches: URLSearchParams[] = []
    const loaders: (string | null)[] = []
    let release = () => {}
    const asked = new Promise<void>((resolve) => { release = resolve })
    await page.route("**/api/meta/latest?**", async (route) => {
      loaders.push(new URL(route.request().url()).searchParams.get("loader"))
      await asked
      return route.fulfill(answer)
    })
    await page.route("**/api/mods/search/modrinth?**", (route) => {
      searches.push(new URL(route.request().url()).searchParams)
      return route.fulfill({ json: [] })
    })
    await openEdit(page, { ...ENV, TYPE: "PAPER", VERSION: "LATEST" })
    await page.getByRole("button", { name: "Plugins", exact: true }).click()
    await page.getByRole("button", { name: /^Download (Mods|Plugins)$/ }).click()
    await expect(page.getByText("Finding out which version this server runs...")).toBeVisible()
    await expect(page.getByTestId("mod-searching")).toBeVisible()
    // Not by hand either: it would be for the wrong version
    await page.getByRole("button", { name: "Search", exact: true }).click()
    await page.getByPlaceholder("Search for plugins...").press("Enter")
    await page.waitForTimeout(300)
    expect(searches).toEqual([])
    release()
    await expect(page.locator("select").filter({ hasText: "Any Version" })).toHaveValue(version)
    const loader = page.locator("select").filter({ hasText: "Any Loader" })
    await expect(loader).toHaveValue("PAPER")
    await expect(loader.locator("option:checked")).toHaveText("Paper")
    const mods = () => searches.filter((s) => !s.get("class_type")).map((s) => [s.get("mc_version"), s.get("loader")])
    await expect.poll(mods).toEqual([[version, "PAPER"]])
    const packs = searches.filter((s) => s.get("class_type") === "resourcepack")
    expect(new Set(packs.map((s) => s.get("mc_version")))).toEqual(new Set([version]))
    expect(new Set(loaders)).toEqual(new Set(["PAPER"]))
  })

  test.describe("adding a plugin", () => {
    let checks: Record<string, unknown>[]

    async function addWith(page: Page, button: string, answer: Parameters<Route["fulfill"]>[0], held?: Promise<void>) {
      checks = []
      await page.route("**/api/mods/search/modrinth?**", (route) => route.fulfill({ json: [
        { id: "worldedit", name: "WorldEdit", author: "sk89q", summary: "Edits", downloads: 10, provider: "modrinth", server_side: "required" },
      ] }))
      await page.route("**/api/mods/dependencies?**", (route) => route.fulfill({ json: ["some-lib"] }))
      await page.route("**/api/mods/check-compatibility", async (route) => {
        checks.push(route.request().postDataJSON())
        await held
        return route.fulfill(answer)
      })
      await openEdit(page, { ...ENV, TYPE: "PAPER", VERSION: "LATEST", MODRINTH_PROJECTS: "" })
      await page.getByRole("button", { name: "Plugins", exact: true }).click()
      await page.getByRole("button", { name: "Download Plugins" }).click()
      await page.getByRole("button", { name: button, exact: true }).first().click()
      await expect.poll(() => checks.length).toBe(1)
    }

    // The server stops at every start if a plugin in its settings has no file for it (#371)
    test("that has no file for the server's version says so and adds nothing", async ({ page }) => {
      await addWith(page, "Add", { json: { compatible: [], incompatible: [{ id: "worldedit" }], unchecked: [], mc_version: "26.3" } })
      expect(checks[0]).toMatchObject({ mc_version: "LATEST", loader: "PAPER", modrinth_ids: ["worldedit"] })
      await expect(page.getByText("Plugin Doesn't Fit")).toBeVisible()
      await expect(page.getByText("WorldEdit has no file for Paper 26.3, and the server can't start without one. Nothing was added.")).toBeVisible()
      await page.getByRole("button", { name: "OK" }).click()
      await expect(page.getByText("Installing...")).toHaveCount(0)
      expect(configPuts).toEqual([])
    })

    test("whose dependency has no file adds neither", async ({ page }) => {
      await addWith(page, "Add with Deps", { json: { compatible: [{ id: "worldedit" }], incompatible: [{ id: "some-lib" }], unchecked: [], mc_version: "26.3" } })
      expect(checks[0]).toMatchObject({ modrinth_ids: ["worldedit", "some-lib"] })
      await expect(page.getByText(/^some-lib has no file for Paper 26\.3/)).toBeVisible()
      expect(configPuts).toEqual([])
    })

    test("is checked again if the server's software changed meanwhile", async ({ page }) => {
      let release = () => {}
      const held = new Promise<void>((resolve) => { release = resolve })
      await addWith(page, "Add", { json: { compatible: [{ id: "worldedit" }], incompatible: [], unchecked: [], mc_version: "26.3" } }, held)
      await page.getByRole("button", { name: "Loaders", exact: true }).click()
      await page.getByText("Purpur", { exact: true }).click()
      // As while the save downloads mods: it's still running when the check is done
      let answerSave = () => {}
      saveAnswer = new Promise((resolve) => { answerSave = resolve })
      expect((await saveAndConfirm(page)).TYPE).toBe("PURPUR")
      const checked = page.waitForResponse("**/api/mods/check-compatibility")
      release()
      await checked
      await page.waitForTimeout(300)
      expect(configPuts).toHaveLength(1)
      answerSave()
      await expect.poll(() => configPuts.length).toBe(2)
      expect(checks.map((c) => c.loader)).toEqual(["PAPER", "PURPUR"])
      expect(configPuts[1].environment).toMatchObject({ TYPE: "PURPUR", MODRINTH_PROJECTS: "worldedit" })
    })

    for (const [when, answer] of [
      ["nobody could check it", { json: { compatible: [], incompatible: [], unchecked: [{ id: "worldedit" }], mc_version: "26.3" } }],
      ["the check fails", { status: 502, json: { detail: "no" } }],
    ] as const) test(`goes ahead if ${when}`, async ({ page, errors }) => {
      if ("status" in answer) errors.expect(/status of 502/)
      await addWith(page, "Add", answer)
      await expect.poll(() => configPuts.length).toBe(1)
      expect(configPuts[0].environment.MODRINTH_PROJECTS).toBe("worldedit")
    })
  })

  test("leaving the mod search drops a search that's waiting or running", async ({ page, errors }) => {
    errors.expect(/status of 502/, /Mod search failed/)
    const searches: URLSearchParams[] = []
    let answer = () => {}
    const slow = new Promise<void>((resolve) => { answer = resolve })
    await page.route("**/api/mods/search/modrinth?**", async (route) => {
      const params = new URL(route.request().url()).searchParams
      if (params.get("class_type")) return route.fulfill({ json: [] })
      searches.push(params)
      if (params.get("q") !== "slow") return route.fulfill({ json: [] })
      await slow
      return route.fulfill({ status: 502, json: { detail: "Modrinth didn't answer." } }).catch(() => {})
    })
    const searchBox = page.getByPlaceholder("Search for mods...")
    const versions = page.getByRole("button", { name: "Versions", exact: true })
    const mods = page.getByRole("button", { name: "Mods", exact: true })
    await openEdit(page)
    await mods.click()
    await page.getByRole("button", { name: "Download Mods" }).click()
    await expect.poll(() => searches.length).toBe(1)

    // Changing the loader right after typing searches once, for both
    await searchBox.fill("sodium")
    await page.locator("select").filter({ hasText: "Any Loader" }).selectOption("QUILT")
    await page.waitForTimeout(800)
    expect(searches.slice(1).map((s) => [s.get("q"), s.get("loader")])).toEqual([["sodium", "QUILT"]])

    // Still waiting for the typing to stop
    await searchBox.fill("never")
    await versions.click()
    await page.waitForTimeout(800)
    expect(searches).toHaveLength(2)

    // Reopened: it's searched now. Then leave one that's running.
    await mods.click()
    await expect.poll(() => searches.at(-1)?.get("q")).toBe("never")
    await searchBox.fill("slow")
    await expect.poll(() => searches.at(-1)?.get("q")).toBe("slow")
    await versions.click()
    const failed = page.waitForResponse((r) => r.status() === 502)
    answer()
    await failed
    await page.waitForTimeout(200)
    await expect(page.getByRole("heading", { name: "Search Failed" })).toHaveCount(0)
  })

  test("a failed resource pack search says so and can be retried", async ({ page, errors }) => {
    errors.expect(/502/, /Resource pack search failed/)
    let fails = true
    await page.route("**/api/mods/search/modrinth?*class_type=resourcepack*", (route) => fails
      ? route.fulfill({ status: 502, json: { detail: "Modrinth is down." } })
      : route.fulfill({ json: [PACK] }))
    await page.getByRole("button", { name: "Add Packs" }).click()
    await page.getByPlaceholder("Search for textures, packs, assets...").fill("faithful")
    const alert = page.getByRole("alert")
    await expect(alert).toContainText("Couldn't load resource packs")
    await expect(alert).toContainText("Modrinth is down.")
    await expect(page.getByText(/No packs found|Search for a pack above/)).toHaveCount(0)
    fails = false
    await page.getByRole("button", { name: "Retry" }).click()
    await expect(page.getByText("Faithful 32x")).toBeVisible()
    await expect(alert).toHaveCount(0)
  })

  test("Required makes players accept the pack, with the install message", async ({ page }) => {
    await page.getByRole("button", { name: "REQUIRED" }).click()
    await page.getByPlaceholder("Message shown when players join").fill("Please accept")
    const env = await saveAndConfirm(page)
    expect(env).toMatchObject({ RESOURCE_PACK_ENFORCE: "TRUE", RESOURCE_PACK_PROMPT: JSON.stringify({ text: "Please accept" }) })
  })
})

test.describe("User Management tab", () => {
  let saves: { users: { name: string; is_op: boolean; level: number; whitelisted: boolean; active: boolean }[]; whitelist_enabled: boolean }[]

  test.beforeEach(async ({ page }) => {
    saves = []
    await page.route("**/api/instances/alpha/users/sync", (route) =>
      route.fulfill({
        json: {
          status: "applied",
          saved: true,
          applied_live: true,
          retry_recommended: false,
          restart_required: false,
          restart_only: false,
          summary: "Permissions saved and applied to the running server.",
          failed_commands: [],
          pending_commands: [],
        },
      }),
    )
    await page.route("**/api/instances/alpha/users", (route) => {
      if (route.request().method() === "PUT") {
        saves.push(route.request().postDataJSON())
        return route.fulfill({
          json: {
            message: "Permissions saved and applied to the running server.",
            restart_required: false,
            live_sync: {
              status: "applied",
              saved: true,
              applied_live: true,
              retry_recommended: false,
              restart_required: false,
              restart_only: false,
              summary: "Permissions saved and applied to the running server.",
              failed_commands: [],
              pending_commands: [],
            },
          },
        })
      }
      return route.fulfill({
        headers: { "X-Whitelist-Enabled": "true" },
        json: [
          { name: "Alex", uuid: "a", level: 0, is_op: false, whitelisted: true, active: true },
          { name: "Steve", uuid: "s", level: 4, is_op: true, whitelisted: true, active: true },
        ],
      })
    })
    await openEdit(page)
    await page.getByRole("button", { name: "User Management", exact: true }).click()
    await expect(page.getByText("Alex", { exact: true })).toBeVisible()
  })

  const playerRow = (page: Page, name: string) => page.getByRole("row").filter({ has: page.getByText(name, { exact: true }) })

  async function save(page: Page) {
    await page.getByRole("button", { name: "Save User Configuration" }).click()
    await expect(page.getByText("Permissions saved and applied to the running server.")).toBeVisible()
    return saves[0]
  }

  test("adds a player and saves them on the whitelist", async ({ page }) => {
    await page.getByPlaceholder("Minecraft Gamertag...").fill("Herobrine")
    await page.getByRole("button", { name: "Add Player" }).click()
    await expect(playerRow(page, "Herobrine")).toBeVisible()
    const body = await save(page)
    expect(body.whitelist_enabled).toBe(true)
    expect(body.users.map((u) => u.name)).toEqual(["Alex", "Steve", "Herobrine"])
  })

  test("removing a player drops them from the save", async ({ page }) => {
    await playerRow(page, "Steve").getByTitle("Remove player").click()
    await expect(playerRow(page, "Steve")).toHaveCount(0)
    const body = await save(page)
    expect(body.users.map((u) => u.name)).toEqual(["Alex"])
  })

  test("operator level and access are saved", async ({ page }) => {
    await page.getByLabel("Permission for Alex").selectOption("4")
    await playerRow(page, "Steve").getByTitle("Click to deactivate player access").click()
    await expect(playerRow(page, "Steve").getByText("DEACTIVATED")).toBeVisible()
    const body = await save(page)
    expect(body.users).toEqual([
      expect.objectContaining({ name: "Alex", is_op: true, level: 4 }),
      expect.objectContaining({ name: "Steve", active: false }),
    ])
  })

  test("Discard Changes reloads the saved list", async ({ page }) => {
    await playerRow(page, "Steve").getByTitle("Remove player").click()
    await page.getByRole("button", { name: "Discard Changes" }).click()
    await expect(playerRow(page, "Steve")).toBeVisible()
    expect(saves).toEqual([])
  })
})

test.describe("Mods tab files", () => {
  const MOD = { filename: "apple.jar", id: "apple", name: "Apple Mod", version: "1.0", enabled: true, size: 1, modified: 0, modified_str: "", source: "local" }

  test.beforeEach(async ({ page }) => {
    await page.route("**/api/instances/alpha/mods", (route) => route.fulfill({ json: [MOD] }))
    await openEdit(page)
    await page.getByRole("button", { name: "Mods", exact: true }).click()
    await expect(page.getByRole("row", { name: /Apple Mod/ })).toBeVisible()
  })

  test("Add File uploads a mod jar", async ({ page }) => {
    let upload = ""
    await page.route("**/api/instances/alpha/mods/upload", (route) => {
      upload = route.request().postData() || ""
      return route.fulfill({ json: { ok: true } })
    })
    const chooser = page.waitForEvent("filechooser")
    await page.getByRole("button", { name: "Add File" }).click()
    await (await chooser).setFiles({ name: "banana.jar", mimeType: "application/java-archive", buffer: Buffer.from("PK") })
    await expect(page.getByText('Mod "banana.jar" uploaded.')).toBeVisible()
    expect(upload).toContain('filename="banana.jar"')
  })

  test("Export List copies the mod list", async ({ page, context }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"])
    await page.getByRole("button", { name: "Export List" }).click()
    await expect(page.getByText("Copied a list of 1 mod to the clipboard.")).toBeVisible()
    expect(await page.evaluate(() => navigator.clipboard.readText())).toBe("Apple Mod (1.0) [Enabled]")
  })

  test("Export List works over plain HTTP, without navigator.clipboard", async ({ page }) => {
    await withoutClipboard(page)
    await page.getByRole("button", { name: "Export List" }).click()
    await expect(page.getByText("Copied a list of 1 mod to the clipboard.")).toBeVisible()
    expect(await page.evaluate(() => (window as any).copied)).toBe("Apple Mod (1.0) [Enabled]")
  })
})
