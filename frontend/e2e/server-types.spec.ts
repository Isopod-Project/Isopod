import { test, expect } from "./fixtures"
import type { Page } from "@playwright/test"

const PURPUR_BUILDS = [
  { id: "2416", stable: true },
  { id: "2415", stable: true },
]

test.describe("Purpur and Folia in Add Instance", () => {
  let created: Record<string, unknown>[]

  test.beforeEach(async ({ page }) => {
    created = []
    await page.route("**/api/instances", (route) => {
      if (route.request().method() !== "POST") return route.fallback()
      created.push(route.request().postDataJSON())
      return route.fulfill({ json: { id: "new-server", name: "New Server" } })
    })
    await page.route(/\/api\/meta\/loaders\/purpur/i, (route) => route.fulfill({ json: PURPUR_BUILDS }))
    await page.route(/\/api\/meta\/loaders\/folia/i, (route) => route.fulfill({ json: [] }))
    await page.goto("/")
    await expect(page.getByText("Alpha Server").first()).toBeVisible()
    await page.getByRole("button", { name: /Add Instance/ }).click()
    await expect(page.getByText("Server Type")).toBeVisible()
  })

  test("creates a Purpur server pinned to the chosen build", async ({ page }) => {
    await page.getByRole("button", { name: "PURPUR", exact: true }).click()
    await page.getByText("2415", { exact: true }).click()
    await page.getByPlaceholder("e.g. My Modded World").fill("New Server")
    await page.getByRole("button", { name: /Next/ }).click()
    await page.getByRole("checkbox", { name: /accept the Minecraft EULA/ }).check()
    await page.getByRole("button", { name: "Create Instance" }).click()

    await expect.poll(() => created.length).toBe(1)
    expect(created[0]).toMatchObject({ template: "purpur", loader_version: "2415" })
  })

  test("Spigot has no builds to pick, and says which versions can't be built (#45)", async ({ page }) => {
    let builds: { id: string; stable: boolean }[] = [{ id: "latest", stable: true }]
    await page.route(/\/api\/meta\/loaders\/spigot/i, (route) => route.fulfill({ json: builds }))
    await page.getByRole("button", { name: "SPIGOT", exact: true }).click()
    const note = page.getByRole("note")
    await expect(note).toContainText("builds it at its first start")
    await expect(note).not.toContainText("can't build")
    await expect(page.getByRole("radiogroup", { name: "Loader version" })).toHaveCount(0)
    await page.getByPlaceholder("e.g. My Modded World").fill("New Server")
    await page.getByRole("button", { name: /Next/ }).click()
    await page.getByRole("checkbox", { name: /accept the Minecraft EULA/ }).check()
    await page.getByRole("button", { name: "Create Instance" }).click()
    await expect.poll(() => created.length).toBe(1)
    expect(created[0]).toMatchObject({ template: "spigot" })

    builds = []
    await page.getByRole("button", { name: /Add Instance/ }).click()
    await page.getByRole("button", { name: "SPIGOT", exact: true }).click()
    await expect(note).toContainText("Isopod can't build Spigot for")
  })

  test("a slow answer for another version doesn't hide that this one can't be built (#45)", async ({ page }) => {
    let answerFirst = () => {}
    const waiting = new Promise<void>((go) => { answerFirst = go })
    const answered: string[] = []
    await page.route("**/api/meta/versions", (route) => route.fulfill({ json: { versions: [{ id: "1.21.1", type: "release" }, { id: "1.18.2", type: "release" }] } }))
    await page.reload()
    await page.getByRole("button", { name: /Add Instance/ }).click()
    await page.route(/\/api\/meta\/loaders\/spigot/i, async (route) => {
      const first = answered.push(route.request().url()) === 1
      if (first) await waiting
      await route.fulfill({ json: first ? [{ id: "latest", stable: true }] : [] })
    })
    await page.getByRole("button", { name: "SPIGOT", exact: true }).click()
    await expect.poll(() => answered.length).toBe(1)
    await page.getByRole("radiogroup", { name: "Minecraft version" }).getByText("1.18.2").click()
    const note = page.getByRole("note")
    await expect(note).toContainText("Isopod can't build Spigot for Minecraft 1.18.2")
    const late = page.waitForResponse((response) => response.url() === answered[0])
    answerFirst()
    await (await late).finished()
    await page.waitForTimeout(200)
    await expect(note).toContainText("Isopod can't build Spigot for")
  })

  test("Folia warns about plugins and says when the version has no builds", async ({ page }) => {
    await expect(page.getByRole("note")).toHaveCount(0)
    await page.getByRole("button", { name: "FOLIA", exact: true }).click()
    const note = page.getByRole("note")
    await expect(note).toContainText("Most Paper plugins don't work on it")
    await expect(note).toContainText("Folia has no builds for Minecraft")
  })
})

test.describe("Plugin server types in the Edit window", () => {
  let puts: { environment: Record<string, string> }[]

  async function openEdit(page: Page, type: string, tab: string) {
    puts = []
    await page.route("**/api/instances/*/config", (route) => {
      if (route.request().method() === "PUT") {
        puts.push(route.request().postDataJSON())
        return route.fulfill({ json: { message: "Config updated", image: "itzg/minecraft-server:java21-jdk" } })
      }
      return route.fulfill({ json: { image: "itzg/minecraft-server", environment: { VERSION: "1.21.4", TYPE: type } } })
    })
    await page.route(/\/api\/meta\/loaders\/purpur/i, (route) => route.fulfill({ json: PURPUR_BUILDS }))
    await page.goto("/")
    await page.getByText("Alpha Server").first().click()
    await page.getByRole("button", { name: "Edit" }).first().click()
    await page.getByRole("button", { name: tab, exact: true }).click()
  }

  test("switching to Purpur saves the build in PURPUR_BUILD", async ({ page }) => {
    await openEdit(page, "PAPER", "Loaders")
    await page.getByText("Purpur", { exact: true }).click()
    await page.getByText("2416", { exact: true }).click()
    await page.getByRole("button", { name: "Save Changes" }).click()
    await page.getByRole("alertdialog").getByRole("button", { name: "Save", exact: true }).click()

    await expect.poll(() => puts.length).toBe(1)
    expect(puts[0].environment).toMatchObject({ TYPE: "PURPUR", PURPUR_BUILD: "2416" })
    expect(puts[0].environment).not.toHaveProperty("LOADER_VERSION")
  })

  test("Spigot has a note in place of the build list in the Edit window (#45)", async ({ page }) => {
    await page.route(/\/api\/meta\/loaders\/spigot/i, (route) => route.fulfill({ json: [] }))
    await openEdit(page, "PAPER", "Loaders")
    await page.getByText("Spigot", { exact: true }).click()
    await expect(page.getByRole("note").filter({ hasText: "Isopod can't build Spigot for Minecraft 1.21.4" })).toBeVisible()
    await expect(page.getByText("Latest Recommended")).toHaveCount(0)
    await page.getByRole("button", { name: "Save Changes" }).click()
    await page.getByRole("alertdialog").getByRole("button", { name: "Save", exact: true }).click()
    await expect.poll(() => puts.length).toBe(1)
    expect(puts[0].environment).toMatchObject({ TYPE: "SPIGOT" })

    // The backend picked another image, and the next save has it
    await page.getByRole("button", { name: "Versions", exact: true }).click()
    await page.getByPlaceholder("latest").fill("1.21.11")
    await page.getByRole("button", { name: "Save Changes" }).click()
    await page.getByRole("alertdialog").getByRole("button", { name: "Save", exact: true }).click()
    await expect.poll(() => puts.length).toBe(2)
    expect(puts[1]).toMatchObject({ image: "itzg/minecraft-server:java21-jdk" })
  })

  for (const [type, one, other, folder] of [["PURPUR", "Plugin", "Mod", "data/plugins"], ["FABRIC", "Mod", "Plugin", "data/mods"]]) {
    test(`a ${type} server's texts all say ${one}s`, async ({ page }) => {
      const wrong = page.getByRole("dialog").or(page.locator("body")).getByText(new RegExp(`\\b${other}s?\\b`, "i"))
      let installed: object[] = []
      await page.route("**/api/instances/*/mods", (route) => route.fulfill({ json: installed }))
      await page.route("**/api/instances/*/mods/sync", (route) => route.fulfill({ json: { downloaded: ["a.jar"], failed: ["b"], reasons: { b: "gone" } } }))
      await page.route("**/api/mods/search/**", (route) => route.fulfill({ json: [] }))
      await openEdit(page, type, `${one}s`)
      await expect(page.getByText(`${one}s (0 installed)`)).toBeVisible()
      await expect(page.getByText(`No ${one.toLowerCase()}s installed. Click "Download ${one}s"`)).toBeVisible()
      await expect(wrong).toHaveCount(0)

      installed = [`Example ${other}`, "Second"].map((name) => ({ filename: `${name}.jar`, id: name, name, version: "1", enabled: true, size: 1, modified: 0, modified_str: "", source: "file" }))
      await page.getByRole("button", { name: "Check for Updates" }).click()
      await expect(page.getByText(`${one} Sync Incomplete`)).toBeVisible()
      await expect(page.getByText(`Downloaded 1 missing ${one.toLowerCase()}: a.jar.`)).toBeVisible()
      await page.getByRole("button", { name: "OK" }).click()

      await page.getByText(`Example ${other}`, { exact: true }).click()
      await page.getByRole("button", { name: "Remove", exact: true }).click()
      await expect(page.getByText(`Are you sure you want to remove "Example ${other}"? This will delete the ${one.toLowerCase()} file.`)).toBeVisible()
      await page.getByRole("button", { name: "Cancel" }).click()
      await expect(wrong).toHaveCount(1) // the name in the list

      await page.getByRole("button", { name: `Download ${one}s` }).click()
      await expect(page.getByRole("group", { name: `${one} source` })).toBeVisible()
      await expect(page.getByRole("button", { name: `Back to ${one}s` })).toBeVisible()
      await page.getByPlaceholder(`Search for ${one.toLowerCase()}s...`).fill("x")
      await expect(page.getByText(`No ${one.toLowerCase()}s found matching your query and filters.`)).toBeVisible()
      await expect(wrong).toHaveCount(0)

      await page.getByRole("button", { name: "Backups", exact: true }).click()
      await expect(page.getByText(`Taken automatically before you change the Minecraft version, loader, or ${one.toLowerCase()}s.`)).toBeVisible()
      await expect(wrong).toHaveCount(0)

      await page.getByRole("button", { name: `${one}s`, exact: true }).click()
      await page.getByRole("button", { name: `Back to ${one}s` }).click()
      const opened = page.waitForRequest((request) => new URL(request.url()).searchParams.get("path") === folder)
      await page.getByRole("button", { name: "View Folder" }).click()
      await opened
    })
  }

  test("an unsaved server type doesn't change whose files the Mods tab shows", async ({ page }) => {
    await openEdit(page, "FABRIC", "Loaders")
    await page.getByText("Fast server for Spigot/Bukkit plugins").click()
    await expect(page.getByText("Unsaved Changes")).toBeVisible()
    await page.getByRole("button", { name: "Mods", exact: true }).click()
    await expect(page.getByText("Mods (0 installed)")).toBeVisible()
    const opened = page.waitForRequest((request) => new URL(request.url()).searchParams.get("path") === "data/mods")
    await page.getByRole("button", { name: "View Folder" }).click()
    await opened
    await page.getByRole("button", { name: "Save Changes" }).click()
    await page.getByRole("alertdialog").getByRole("button", { name: "Save", exact: true }).click()
    await expect(page.getByRole("button", { name: "Plugins", exact: true })).toBeVisible()
  })

  for (const [from, to, label] of [["PAPER", "BEDROCK", "Add-ons"], ["BEDROCK", "PAPER", "Plugins"], ["BEDROCK", "FABRIC", "Mods"]]) {
    test(`switching from ${from} to ${to} says ${label} before its settings are loaded`, async ({ page }) => {
      const typeOf = (url: string) => url.includes("/alpha/") ? from : to
      let asked = false
      await page.route("**/api/instances/*/status", (route) => route.fulfill({ json: { instance_id: "x", is_running: false, is_ready: false, containers: [], type: typeOf(route.request().url()) } }))
      await page.route("**/api/instances/*/config", (route) => {
        if (route.request().url().includes("/beta/")) { asked = true; return new Promise(() => {}) } // never answers
        return route.fulfill({ json: { image: "itzg/minecraft-server", environment: { TYPE: from } } })
      })
      await page.goto("/")
      await page.getByText("Alpha Server").first().click()
      await page.getByRole("button", { name: "Edit" }).first().click()
      await expect(page.getByRole("button", { name: from === "BEDROCK" ? "Add-ons" : "Plugins", exact: true })).toBeVisible()
      await page.keyboard.press("Escape")
      await page.getByText("Beta Server").first().click()
      await page.getByRole("button", { name: "Edit" }).first().click()
      await expect.poll(() => asked).toBe(true)
      await expect(page.getByRole("button", { name: label, exact: true })).toBeVisible()
    })
  }
})
