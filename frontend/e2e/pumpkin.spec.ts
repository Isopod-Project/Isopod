import { test, expect, MOCK_INSTANCES, consoleStream } from "./fixtures"

// Pumpkin servers (#88)
test.beforeEach(({ page }) => page.route("**/api/meta/loaders/PUMPKIN*", (route) => route.fulfill({ json: [{ id: "0.3.0", stable: false, minecraft: "26.4" }] })))

test("a new Pumpkin server says that it's experimental and only offers what it has", async ({ page }) => {
  const created: Record<string, unknown>[] = []
  const asked: string[] = []
  await page.route("**/api/instances", (route) => {
    if (route.request().method() !== "POST") return route.fallback()
    created.push(route.request().postDataJSON())
    return route.fulfill({ json: { id: "gourd", name: "Gourd" } })
  })
  await page.route("**/api/server-properties/fields*", (route) => {
    asked.push(new URL(route.request().url()).search)
    return route.fulfill({ json: { fields: [] } })
  })
  await page.goto("/")
  await page.getByRole("button", { name: /Add Instance/ }).click()
  await page.getByRole("button", { name: "PUMPKIN (EXPERIMENTAL)", exact: true }).click()
  await expect(page.getByRole("note")).toContainText("Keep backups")
  await expect(page.getByRole("heading", { name: "Minecraft Version" })).toHaveCount(0)
  await expect(page.getByPlaceholder("Port")).toHaveValue("25565")
  await expect(page.getByRole("button", { name: /^Latest/ })).toHaveAttribute("aria-pressed", "true")
  await page.getByRole("button", { name: /Stay on Pumpkin/ }).click()
  await page.getByPlaceholder("e.g. My Modded World").fill("Gourd")
  await page.getByRole("button", { name: /Next/ }).click()

  await expect(page.getByLabel("Difficulty")).toBeVisible()
  await expect(page.getByLabel("Level Type")).toHaveCount(0)
  await expect(page.getByText("Structures")).toHaveCount(0)
  await page.getByRole("checkbox", { name: /accept the Minecraft EULA/ }).check()
  // Once it is created, the form goes back to the default type
  expect(asked.at(-1)).toBe("?server_type=PUMPKIN")
  await page.getByRole("button", { name: "Create Instance" }).click()
  await expect.poll(() => created.length).toBe(1)
  expect(created[0]).toMatchObject({ template: "pumpkin", port: 25565, version: "26.4" })
})

test("choosing another type afterwards doesn't keep Pumpkin's version", async ({ page }) => {
  await page.goto("/")
  await page.getByRole("button", { name: /Add Instance/ }).click()
  await page.getByRole("button", { name: "PUMPKIN (EXPERIMENTAL)", exact: true }).click()
  await page.getByRole("button", { name: /Stay on Pumpkin/ }).click()
  await page.getByRole("button", { name: "VANILLA", exact: true }).click()
  await expect(page.getByRole("heading", { name: "Minecraft Version" })).toBeVisible()
  await page.getByRole("button", { name: "PUMPKIN (EXPERIMENTAL)", exact: true }).click()
  await expect(page.getByRole("button", { name: /^Latest/ })).toHaveAttribute("aria-pressed", "true")
})

test("the Edit window leaves out mods, Java and what Pumpkin can't do", async ({ page }) => {
  const puts: { environment: Record<string, string> }[] = []
  const environment = { TYPE: "PUMPKIN", VERSION: "latest", MEMORY: "1G", SEED: "42" }
  await page.route("**/api/instances/*/config", (route) => {
    if (route.request().method() !== "PUT") return route.fulfill({ json: { image: "ghcr.io/pumpkin-mc/pumpkin:0.3.0", port: 25565, environment } })
    puts.push(route.request().postDataJSON())
    return route.fulfill({ json: { message: "Config updated" } })
  })
  await page.route("**/api/instances/*/status", (route) => route.fulfill({
    json: { instance_id: "alpha", is_running: false, is_ready: false, containers: [], type: "PUMPKIN", version: "latest" } }))
  await page.goto("/")
  await page.getByText("Alpha Server").first().click()
  await page.getByRole("button", { name: "Edit" }).first().click()
  const tab = (name: string) => page.getByRole("button", { name, exact: true })
  await expect(tab("Versions")).toBeVisible()
  for (const name of ["Loaders", "Mods", "Plugins", "Resource Packs"]) await expect(tab(name)).toHaveCount(0)
  await expect(page.getByTestId("server-type")).toContainText("Pumpkin")

  await tab("World").click()
  await expect(page.getByPlaceholder("Random Seed")).toHaveValue("42")
  await expect(page.getByLabel("Level Type")).toHaveCount(0)
  await tab("Configuration").click()
  await expect(page.getByText("Pumpkin needs far less than a Java server")).toBeVisible()
  await expect(page.getByLabel("Sleep when empty")).toHaveCount(0)
  await expect(page.getByRole("heading", { name: "Java launch options" })).toHaveCount(0)

  await tab("Versions").click()
  await expect(page.getByRole("note")).toContainText("Experimental")
  await page.getByRole("button", { name: /Stay on Pumpkin/ }).click()
  await page.getByRole("button", { name: "Save Changes" }).click()
  await page.getByRole("alertdialog").getByRole("button", { name: "Save", exact: true }).click()
  await expect.poll(() => puts.length).toBe(1)
  expect(puts[0].environment).toEqual({ ...environment, VERSION: "26.4" })
})

for (const [type, offers] of [["PUMPKIN", 0], ["PAPER", 1]] as const) {
  test(`a newer Minecraft is ${offers ? "" : "not "}offered to a ${type} server`, async ({ page }) => {
    await page.route("**/api/instances", (route) => route.fulfill({ json: MOCK_INSTANCES.map((inst) => ({ ...inst, has_compose: true })) }))
    await page.route("**/api/meta/versions", (route) => route.fulfill({ json: { versions: [{ id: "26.5", type: "release" }, { id: "26.4", type: "release" }] } }))
    await page.route("**/api/instances/*/status", (route) => route.fulfill({
      json: { instance_id: "alpha", is_running: false, is_ready: false, containers: [], type, version: "26.4" } }))
    await page.goto("/")
    await page.getByText("Alpha Server").first().click()
    await expect(page.getByRole("complementary").getByText("26.4", { exact: true })).toBeVisible()
    await expect(page.getByRole("button", { name: "Update to 26.5" })).toHaveCount(offers)
  })
}

test("the Simplified console shows a Pumpkin server's start and messages", async ({ page }) => {
  const log = ["00:53:33  INFO Starting Pumpkin 0.3.0+26.4-26.70 Java Minecraft (Protocol 778)", "00:53:33  INFO Loaded 2 environment(s)",
    "00:53:33  INFO Server is now running. Connect using port: Java Edition: 0.0.0.0:25565", "00:54:10  INFO [Server] hello"].join("\n")
  await page.route("**/api/instances", (route) => route.fulfill({ json: MOCK_INSTANCES.map((inst) => ({ ...inst, has_compose: true })) }))
  await page.route("**/api/instances/alpha/console/stream", (route) => route.fulfill(consoleStream("run1", "running", log)))
  await page.goto("/")
  await page.getByText("Alpha Server").first().click()
  await page.getByRole("button", { name: "Edit" }).first().click()
  for (const line of ["Starting Pumpkin", "Server is now running", "[Server] hello"]) await expect(page.getByText(line)).toBeVisible()
  await expect(page.getByText("Loaded 2 environment(s)")).toHaveCount(0)
})
