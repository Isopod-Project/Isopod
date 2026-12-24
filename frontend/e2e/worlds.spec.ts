import { type Page, type Route } from "@playwright/test"
import { test, expect, MOCK_INSTANCES } from "./fixtures"

// Worlds and datapacks in the Edit window's World tab (#51)

const world = (name: string, more = {}) => ({
  name, folders: [name], in_use: false, exists: true, level_name: name, version: "1.21.1", modified: 1_700_000_000, size: 5 * 1024 * 1024, dimensions: {}, ...more,
})
const pack = (filename: string, more = {}) => ({
  filename, enabled: true, description: "", broken: false, project: null, name: null, icon_url: null, url: null, ...more,
})
const HIT = { id: "terralith", name: "Terralith", summary: "Better terrain", icon_url: null, author: "Starmute", downloads: 1000, url: "https://modrinth.com/datapack/terralith" }

type Sent = { path: string; body: Record<string, unknown> }

async function mock(page: Page, more: { running?: boolean; bedrock?: boolean; snapshots?: boolean; environment?: Record<string, string> } = {}) {
  const server = {
    worlds: [
      world("world", { in_use: true, level_name: "Our Realm", dimensions: { nether: { size: 2048 }, end: { size: 1024 } } }),
      world("old"),
    ],
    packs: { world: [pack("graves.zip", { description: "Keeps your things" })], old: [] } as Record<string, ReturnType<typeof pack>[]>,
    state: more.running ? "ready" : "stopped",
    sent: [] as Sent[],
    uploads: [] as string[],
    answer: { installed: ["new.zip"], active: true, problem: null as string | null },
    fail: "",
    puts: [] as { environment: Record<string, string> }[],
  }
  await page.route("**/api/instances", (route) => route.fulfill({
    json: MOCK_INSTANCES.map((i) => ({ ...i, has_compose: i.id === "alpha" })),
  }))
  if (more.running) await page.route("**/api/instances/alpha/status", (route) => route.fulfill({
    json: { instance_id: "alpha", is_running: true, is_ready: true, containers: [] },
  }))
  await page.route("**/api/instances/alpha/config", (route) => {
    if (route.request().method() === "PUT") server.puts.push(route.request().postDataJSON())
    return route.fulfill({ json: { image: "itzg/minecraft-server", ports: [], environment: more.environment ?? { TYPE: "PAPER", VERSION: "1.21.1" } } })
  })
  const refuse = (route: Route) => route.fulfill({ status: 409, json: { detail: server.fail } })
  const answers: Record<string, (body: Record<string, unknown>) => unknown> = {
    "worlds/reset": () => ({ snapshot: null }),
    "worlds/duplicate": (body) => { server.worlds.push(world(body.name as string)); return { name: body.name } },
    "worlds/export": () => ({ download: "/api/instances/alpha/worlds/export/once" }),
    "datapacks/toggle": (body) => {
      server.packs[body.world as string].find((p) => p.filename === body.filename)!.enabled = body.enabled as boolean
      return { filename: body.filename }
    },
    "datapacks/delete": (body) => { server.packs[body.world as string] = server.packs[body.world as string].filter((p) => p.filename !== body.filename); return {} },
    "datapacks/install": (body) => { server.packs[body.world as string].push(pack("terralith.zip", { name: HIT.name, url: HIT.url })); return server.answer },
  }
  for (const [path, answer] of Object.entries(answers)) {
    await page.route(`**/api/instances/alpha/${path}`, (route) => {
      const body = route.request().postDataJSON()
      server.sent.push({ path, body })
      return server.fail ? refuse(route) : route.fulfill({ json: answer(body) })
    })
  }
  await page.route("**/api/instances/alpha/datapacks/upload", (route) => {
    server.uploads.push(route.request().postDataBuffer()!.toString("latin1"))
    return server.fail ? refuse(route) : route.fulfill({ json: server.answer })
  })
  await page.route("**/api/instances/alpha/worlds", (route) => route.fulfill({ json: { worlds: server.worlds, bedrock: !!more.bedrock, snapshots: more.snapshots ?? true } }))
  await page.route("**/api/instances/alpha/datapacks?*", (route) => route.fulfill({
    json: { packs: server.packs[new URL(route.request().url()).searchParams.get("world")!], state: server.state },
  }))
  return server
}

async function open(page: Page) {
  await page.goto("/")
  await page.getByRole("main").getByText("Alpha Server").click()
  await page.getByRole("complementary").getByRole("button", { name: "Edit", exact: true }).click()
  await page.getByRole("dialog").getByRole("button", { name: "World", exact: true }).click()
  await expect(section(page)).toBeVisible()
}

const section = (page: Page) => page.getByRole("region", { name: "Worlds" })
const card = (page: Page, name: string) => section(page).getByRole("listitem", { name, exact: true })
const packs = (page: Page) => section(page).getByRole("list", { name: "Datapacks of world" })

test("shows the worlds, and the datapacks of the one in use", async ({ page }) => {
  await mock(page)
  await open(page)
  await expect(card(page, "world")).toContainText("In use")
  await expect(card(page, "world")).toContainText("Named Our Realm")
  await expect(card(page, "world")).toContainText("5 MB · Minecraft 1.21.1 · Saved")
  await expect(card(page, "old")).not.toContainText("In use")
  await expect(card(page, "old")).not.toContainText("Named")
  await expect(packs(page)).toContainText("Keeps your things")
  await expect(card(page, "old").getByTestId("datapacks")).toHaveCount(0)
  await card(page, "old").getByRole("button", { name: /Datapacks/ }).click()
  await expect(card(page, "old")).toContainText("No datapacks.")
})

test("resets a dimension after a confirmation", async ({ page }) => {
  const server = await mock(page)
  await open(page)
  await page.getByRole("button", { name: "Reset The End of world" }).click()
  const dialog = page.getByRole("alertdialog")
  await expect(dialog).toContainText("The dragon comes back too")
  await expect(dialog).toContainText("A snapshot is taken first")
  await dialog.getByRole("button", { name: "Cancel" }).click()
  expect(server.sent).toEqual([])

  await page.getByRole("button", { name: "Reset The Nether of world" }).click()
  await expect(dialog).not.toContainText("dragon")
  await dialog.getByRole("button", { name: "Reset The Nether" }).click()
  await expect(page.getByText("The Nether is reset.")).toBeVisible()
  expect(server.sent).toEqual([{ path: "worlds/reset", body: { world: "world", dimension: "nether", snapshot: true } }])
})

test("says that a reset can't be undone without snapshots", async ({ page }) => {
  await mock(page, { snapshots: false })
  await open(page)
  await page.getByRole("button", { name: "Reset The Nether of world" }).click()
  await expect(page.getByRole("alertdialog")).toContainText("this can't be undone")
})

test("a running server can't reset a dimension", async ({ page }) => {
  await mock(page, { running: true })
  await open(page)
  await expect(page.getByRole("button", { name: "Reset The Nether of world" })).toBeDisabled()
  await expect(section(page)).toContainText("Stop the server to reset a dimension.")
})

test("duplicates and exports a world", async ({ page }) => {
  const server = await mock(page)
  await open(page)
  await page.getByRole("button", { name: "Duplicate world", exact: true }).click()
  const dialog = page.getByRole("alertdialog")
  await expect(dialog.getByRole("textbox")).toHaveValue("world-copy")
  await dialog.getByRole("textbox").fill("creative")
  await dialog.getByRole("button", { name: "Duplicate" }).click()
  await expect(card(page, "creative")).toBeVisible()

  const download = page.waitForEvent("download")
  await page.getByRole("button", { name: "Export world", exact: true }).click()
  expect((await download).url()).toContain("/api/instances/alpha/worlds/export/once")
  expect(server.sent.map((s) => s.path)).toEqual(["worlds/duplicate", "worlds/export"])
})

test("says why something didn't work", async ({ page, errors }) => {
  errors.expect(/409/)
  const server = await mock(page)
  server.fail = "The server is busy with a backup."
  await open(page)
  await page.getByRole("button", { name: "Export old" }).click()
  await expect(page.getByRole("alertdialog")).toContainText("busy with a backup")
})

test("turns a datapack off and deletes it", async ({ page }) => {
  const server = await mock(page, { running: true })
  await open(page)
  await page.getByRole("switch", { name: "Enable graves" }).click()
  await expect(page.getByRole("switch", { name: "Enable graves" })).not.toBeChecked()
  await page.getByRole("button", { name: "Delete graves" }).click()
  await page.getByRole("alertdialog").getByRole("button", { name: "Delete" }).click()
  await expect(card(page, "world")).toContainText("No datapacks.")
  expect(server.sent).toEqual([
    { path: "datapacks/toggle", body: { world: "world", filename: "graves.zip", enabled: false } },
    { path: "datapacks/delete", body: { world: "world", filename: "graves.zip" } },
  ])
})

test("datapacks can't be switched while the server starts", async ({ page }) => {
  const server = await mock(page, { running: true })
  server.state = "busy"
  await open(page)
  await expect(page.getByRole("switch", { name: "Enable graves" })).toBeDisabled()
  await expect(section(page)).toContainText("isn't online yet")
})

test("asks a slow server again only after it answered", async ({ page }) => {
  await page.clock.install()
  const server = await mock(page, { running: true })
  server.state = "busy"
  await open(page)
  await expect(section(page)).toContainText("isn't online yet")
  let asked = 0
  let answer = () => {}
  const held = new Promise<void>((resolve) => { answer = resolve })
  await page.route("**/api/instances/alpha/datapacks?*", async (route) => { asked++; await held; return route.fallback() })
  await page.clock.runFor(6000)
  await expect.poll(() => asked).toBe(1)
  await page.clock.runFor(20_000)
  expect(asked).toBe(1)
  server.state = "ready"
  answer()
  await expect(page.getByRole("switch", { name: "Enable graves" })).toBeEnabled()
})

test("adds a datapack file, and says so if it isn't on", async ({ page }) => {
  const server = await mock(page, { running: true })
  await open(page)
  await page.getByTestId("datapack-file").setInputFiles({ name: "new.zip", mimeType: "application/zip", buffer: Buffer.from("PK") })
  await expect(page.getByText("new.zip is on.")).toBeVisible()
  expect(server.uploads[0]).toContain('filename="new.zip"')

  server.answer = { installed: ["new.zip"], active: false, problem: "The server couldn't read it." }
  await page.getByTestId("datapack-file").setInputFiles({ name: "new.zip", mimeType: "application/zip", buffer: Buffer.from("PK") })
  await expect(page.getByRole("alertdialog")).toContainText("it isn't on. The server couldn't read it.")
})

test("adds a dropped folder with the paths in it, without hidden files", async ({ page }) => {
  const server = await mock(page)
  await open(page)
  await expect(packs(page)).toBeVisible()
  // The browser only makes folder entries for a real drop
  await page.getByTestId("datapacks").evaluate((zone) => {
    const file = (name: string) => ({ isFile: true, name, file: (done: (f: File) => void) => done(new File(["{}"], name)) })
    const folder = (name: string, children: object[]) => {
      return { isFile: false, name, createReader: () => { const parts = [...children.map((c) => [c]), []]; return { readEntries: (done: (c: object[]) => void) => done(parts.shift()!) } } }
    }
    const entry = folder("my pack", [file("pack.mcmeta"), file(".DS_Store"), folder("data", [file("a.json"), file("b.json")])])
    const event = new Event("drop", { bubbles: true, cancelable: true })
    Object.defineProperty(event, "dataTransfer", { value: { types: ["Files"], items: [{ webkitGetAsEntry: () => entry }] } })
    zone.dispatchEvent(event)
  })
  await expect.poll(() => server.uploads.length).toBe(1)
  for (const path of ["my pack/pack.mcmeta", "my pack/data/a.json", "my pack/data/b.json"]) expect(server.uploads[0]).toContain(`filename="${path}"`)
  expect(server.uploads[0]).not.toContain("DS_Store")
})

test("installs a datapack from Modrinth", async ({ page }) => {
  const server = await mock(page)
  let asked = new URLSearchParams()
  await page.route("**/api/mods/search/modrinth?*", (route) => { asked = new URL(route.request().url()).searchParams; return route.fulfill({ json: [HIT] }) })
  await open(page)
  await page.getByRole("button", { name: "Browse Modrinth" }).click()
  await page.getByRole("searchbox", { name: "Search datapacks" }).fill("terra")
  await page.getByRole("button", { name: "Search", exact: true }).click()
  await page.getByRole("button", { name: "Install Terralith" }).click()
  await expect(page.getByTestId("datapack-search").getByText("Installed")).toBeVisible()
  expect(Object.fromEntries(asked)).toEqual({ q: "terra", class_type: "datapack", loader: "PAPER", mc_version: "1.21.1" })
  expect(server.sent).toEqual([{ path: "datapacks/install", body: { world: "world", project_id: "terralith" } }])
  await page.getByRole("button", { name: "Back", exact: true }).click()
  await expect(packs(page)).toContainText("Terralith")
})

test("another world's name is saved, and none again removes it", async ({ page }) => {
  const server = await mock(page, { environment: { TYPE: "PAPER", VERSION: "1.21.1", LEVEL: "old" } })
  await open(page)
  const save = async () => {
    await page.getByRole("button", { name: "Save Changes" }).click()
    await page.getByRole("alertdialog").getByRole("button", { name: "Save", exact: true }).click()
  }
  await expect(page.getByLabel("World Name")).toHaveValue("old")
  await page.getByLabel("World Name").fill("../new one")
  await expect(page.getByLabel("World Name")).toHaveValue("..new one")
  await page.getByLabel("World Name").fill("")
  await save()
  await expect.poll(() => server.puts.length).toBe(1)
  expect(server.puts[0].environment).not.toHaveProperty("LEVEL")
})

test("a Bedrock server shows its worlds without datapacks", async ({ page }) => {
  await mock(page, { bedrock: true, environment: { TYPE: "BEDROCK", VERSION: "LATEST" } })
  await open(page)
  await expect(card(page, "world")).toBeVisible()
  await expect(section(page).getByRole("button", { name: /Datapacks/ })).toHaveCount(0)
})
