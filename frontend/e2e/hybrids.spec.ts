import { test, expect, MOCK_INSTANCES } from "./fixtures"
import type { Page } from "@playwright/test"

test.describe("Mohist, Youer and Ketting in Add Instance (#87)", () => {
  test("warns about them, and offers a version that has builds", async ({ page }) => {
    const created: Record<string, unknown>[] = []
    await page.route("**/api/instances", (route) => {
      if (route.request().method() !== "POST") return route.fallback()
      created.push(route.request().postDataJSON())
      return route.fulfill({ json: { id: "new-server", name: "New Server" } })
    })
    await page.route("**/api/meta/versions", (route) => route.fulfill({ json: { versions: [{ id: "1.21.1", type: "release" }, { id: "1.20.1", type: "release" }] } }))
    await page.route(/\/api\/meta\/loaders\/mohist/i, (route) =>
      route.fulfill({ json: route.request().url().includes("1.20.1") ? [{ id: "1060", stable: true }, { id: "1059", stable: true }] : [] }))
    await page.goto("/")
    await page.getByRole("button", { name: /Add Instance/ }).click()
    for (const type of ["YOUER", "KETTING", "MOHIST"]) await expect(page.getByRole("button", { name: type, exact: true })).toBeVisible()
    await page.getByRole("button", { name: "MOHIST", exact: true }).click()
    const note = page.getByRole("note")
    await expect(note).toContainText("Forge mods and Paper, Spigot or Bukkit plugins")
    await expect(note).toContainText("best-effort: some mods and plugins don't work")
    await expect(note).toContainText("Mohist has no builds for Minecraft 1.21.1.")
    await note.getByRole("button", { name: "Use 1.20.1" }).click()
    await expect(note).not.toContainText("no builds")
    await page.getByText("1059", { exact: true }).click()
    await page.getByPlaceholder("e.g. My Modded World").fill("New Server")
    await page.getByRole("button", { name: /Next/ }).click()
    await page.getByRole("checkbox", { name: /accept the Minecraft EULA/ }).check()
    await page.getByRole("button", { name: "Create Instance" }).click()
    await expect.poll(() => created.length).toBe(1)
    expect(created[0]).toMatchObject({ template: "mohist", version: "1.20.1", loader_version: "1059" })
  })
})

test.describe("A server that runs mods and plugins (#87)", () => {
  type Plugin = { filename: string; id: string; name: string; version: string; enabled: boolean; icon_url: null; summary: null; url: null }
  const plugin = (id: string, name: string, enabled = true): Plugin =>
    ({ filename: `${name}.jar${enabled ? "" : ".disabled"}`, id, name, version: "1.0", enabled, icon_url: null, summary: null, url: null })
  let plugins: Plugin[]
  let environment: Record<string, string>
  let sent: { action: string; body: Record<string, unknown> }[]

  async function open(page: Page, tab: string, type = "MOHIST", version = "1.20.1") {
    plugins = [plugin("vault", "Vault")]
    sent = []
    environment = { VERSION: version, TYPE: type }
    await page.route("**/api/instances/*/config", (route) => {
      if (route.request().method() !== "PUT") return route.fulfill({ json: { image: "itzg/minecraft-server:java17", environment } })
      sent.push({ action: "config", body: route.request().postDataJSON() })
      return route.fulfill({ json: { message: "Config updated", image: "itzg/minecraft-server:java17", corrected: { VERSION: "1.20.1" } } })
    })
    await page.route("**/api/instances/*/mods", (route) => route.fulfill({ json: [{ filename: "jei.jar", id: "jei", name: "Just Enough Items", version: "1", enabled: true, source: "file" }] }))
    await page.route("**/api/instances/*/plugins", (route) => route.fulfill({ json: plugins }))
    await page.route("**/api/instances/*/plugins/*", (route) => {
      const action = route.request().url().split("/").pop()!
      const body = action === "upload" ? {} : route.request().postDataJSON()
      sent.push({ action, body })
      if (action === "install" && body.project_id === "bad") return route.fulfill({ status: 409, json: { detail: "Bad has no plugin file for Mohist 1.20.1. Nothing was installed." } })
      if (action === "install") plugins = [...plugins, plugin(body.project_id, "Shops")]
      if (action === "toggle") plugins = plugins.map(p => p.filename === body.filename ? plugin(p.id, p.name, body.enabled) : p)
      if (action === "delete") plugins = plugins.filter(p => p.filename !== body.filename)
      return route.fulfill({ json: {} })
    })
    await page.goto("/")
    await page.getByText("Alpha Server").first().click()
    await page.getByRole("button", { name: "Edit" }).first().click()
    await page.getByRole("button", { name: tab, exact: true }).click()
  }

  test("has a list of mods and one of plugins", async ({ page }) => {
    await open(page, "Mods")
    await expect(page.getByText("Just Enough Items")).toBeVisible()
    const lists = page.getByRole("group", { name: "Mods or plugins" })
    await expect(lists.getByRole("button", { name: "mods" })).toHaveAttribute("aria-pressed", "true")
    await lists.getByRole("button", { name: "plugins" }).click()
    await expect(page.getByRole("heading", { name: "Plugins (1 installed)" })).toBeVisible()
    await expect(page.getByText("Just Enough Items")).toHaveCount(0)

    await page.getByRole("switch", { name: "Enable Vault" }).click()
    await expect(page.getByRole("switch", { name: "Enable Vault" })).toHaveAttribute("aria-checked", "false")
    await page.getByRole("button", { name: "Remove Vault" }).click()
    await page.getByRole("alertdialog").getByRole("button", { name: "Remove" }).click()
    await expect(page.getByText("No plugins installed.")).toBeVisible()
    expect(sent).toEqual([
      { action: "toggle", body: { filename: "Vault.jar", enabled: false } },
      { action: "delete", body: { filename: "Vault.jar.disabled" } },
    ])
  })

  test("a selected mod isn't removed with Delete from the list of plugins", async ({ page }) => {
    await open(page, "Mods")
    await page.getByText("Just Enough Items").click()
    await page.getByRole("button", { name: "plugins", exact: true }).click()
    await expect(page.getByRole("heading", { name: /^Plugins/ })).toBeVisible()
    await page.keyboard.press("Delete")
    await expect(page.getByRole("alertdialog")).toHaveCount(0)
    await page.getByRole("button", { name: "mods", exact: true }).click()
    await expect(page.getByRole("button", { name: "Remove", exact: true })).toBeDisabled()
  })

  test("finds and installs plugins, and says why one can't be", async ({ page, errors }) => {
    errors.expect(/409/)
    const searches: URLSearchParams[] = []
    await open(page, "Mods")
    await page.route("**/api/mods/search/modrinth?*", (route) => {
      searches.push(new URL(route.request().url()).searchParams)
      return route.fulfill({ json: [["shops", "Shops"], ["bad", "Bad"], ["vault", "Vault"]].map(([id, name]) =>
        ({ id, name, summary: "A plugin", icon_url: null, author: "someone", downloads: 1000, url: `https://modrinth.com/plugin/${id}` })) })
    })
    await page.getByRole("button", { name: "plugins", exact: true }).click()
    await page.getByRole("button", { name: "Download Plugins" }).click()
    await expect(page.getByRole("listitem").filter({ hasText: "Vault" })).toContainText("Installed")
    expect(Object.fromEntries(searches[0])).toEqual({ q: "", class_type: "plugin", loader: "MOHIST", mc_version: "1.20.1" })
    await page.getByLabel("Search plugins").fill("shop")
    await page.getByLabel("Search plugins").press("Enter")
    await expect.poll(() => searches.at(-1)?.get("q")).toBe("shop")
    await page.getByRole("button", { name: "Install Shops" }).click()
    await expect(page.getByRole("listitem").filter({ hasText: "Shops" })).toContainText("Installed")
    await page.getByRole("button", { name: "Install Bad" }).click()
    await expect(page.getByRole("alertdialog")).toContainText("Bad has no plugin file for Mohist 1.20.1")
    await page.getByRole("alertdialog").getByRole("button", { name: "OK" }).click()
    await page.getByRole("button", { name: "Back to Plugins" }).click()
    await expect(page.getByRole("heading", { name: "Plugins (2 installed)" })).toBeVisible()

    await page.getByTestId("plugin-file-input").setInputFiles({ name: "mine.jar", mimeType: "application/java-archive", buffer: Buffer.from("x") })
    await expect.poll(() => sent.at(-1)?.action).toBe("upload")
  })

  test("a slow first answer doesn't replace the list from after a change", async ({ page }) => {
    await open(page, "Mods")
    let answerFirst = () => {}
    const waiting = new Promise<void>((go) => { answerFirst = go })
    let requests = 0
    await page.route("**/api/instances/*/plugins", async (route) => {
      requests++
      // The development build asks twice when the list opens
      const early = sent.length === 0
      if (early) await waiting
      await route.fulfill({ json: early ? [] : plugins })
    })
    const late = page.waitForResponse(async (response) => response.url().endsWith("/plugins") && (await response.text()) === "[]")
    await page.getByRole("button", { name: "plugins", exact: true }).click()
    await expect.poll(() => requests).toBeGreaterThan(0)
    await page.getByTestId("plugin-file-input").setInputFiles({ name: "mine.jar", mimeType: "application/java-archive", buffer: Buffer.from("x") })
    await expect(page.getByRole("heading", { name: "Plugins (1 installed)" })).toBeVisible()
    answerFirst()
    await late
    await page.waitForTimeout(200)
    await expect(page.getByRole("heading", { name: "Plugins (1 installed)" })).toBeVisible()
  })

  test("isn't offered Minecraft's newest version, which it has no builds for", async ({ page }) => {
    await page.route("**/api/instances", (route) => route.fulfill({ json: MOCK_INSTANCES.map((inst) => ({ ...inst, has_compose: true })) }))
    await page.route("**/api/meta/versions", (route) => route.fulfill({ json: { versions: [{ id: "1.21.1", type: "release" }, { id: "1.20.1", type: "release" }] } }))
    for (const [type, offers] of [["FORGE", 1], ["MOHIST", 0]] as const) {
      await page.route("**/api/instances/*/status", (route) => route.fulfill({ json: { instance_id: "alpha", is_running: false, is_ready: false, containers: [], type, version: "1.20.1" } }))
      await page.goto("/")
      await page.getByText("Alpha Server").first().click()
      await expect(page.getByRole("complementary").getByText("1.20.1", { exact: true })).toBeVisible()
      await expect(page.getByRole("button", { name: "Update to 1.21.1" })).toHaveCount(offers)
    }
  })

  test("other servers have one list", async ({ page }) => {
    await open(page, "Mods", "FORGE")
    await expect(page.getByText("Just Enough Items")).toBeVisible()
    await expect(page.getByRole("group", { name: "Mods or plugins" })).toHaveCount(0)
  })

  test("changing a server to one shows the version it got", async ({ page }) => {
    await page.route(/\/api\/meta\/loaders\/mohist/i, (route) => route.fulfill({ json: [{ id: "1060", stable: true }] }))
    await open(page, "Loaders", "FORGE", "latest")
    await page.getByText("Mohist", { exact: true }).click()
    await expect(page.getByRole("note").filter({ hasText: "best-effort" })).toBeVisible()
    await page.getByText("1060", { exact: true }).click()
    await page.getByRole("button", { name: "Save Changes" }).click()
    await page.getByRole("alertdialog").getByRole("button", { name: "Save", exact: true }).click()
    await expect.poll(() => sent.length).toBe(1)
    expect(sent[0].body.environment).toMatchObject({ TYPE: "MOHIST", MOHIST_BUILD: "1060" })
    await expect(page.getByRole("button", { name: "Save Changes" })).toBeDisabled()
    await page.getByRole("button", { name: "Versions", exact: true }).click()
    await expect(page.getByPlaceholder("latest")).toHaveValue("1.20.1")
  })
})
