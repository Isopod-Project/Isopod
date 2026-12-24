import { test, expect, MOCK_INSTANCES } from "./fixtures"

test.describe("Add Instance modal", () => {
  test.beforeEach(async ({ page }) => {
    await page.goto("/")
    await expect(page.getByText("Alpha Server").first()).toBeVisible()
    await page.getByRole("button", { name: /Add Instance/ }).click()
    await expect(page.getByText("Server Type")).toBeVisible()
  })

  test("opens on the Custom tab without runtime errors", async ({ page, errors }) => {
    await expect(page.getByRole("button", { name: "Custom", exact: true })).toBeVisible()
    await expect(page.getByRole("button", { name: "Import", exact: true })).toBeVisible()
    await expect(page.getByRole("button", { name: "Modrinth", exact: true })).toBeVisible()
    await expect(page.getByRole("button", { name: "CurseForge", exact: true })).toBeVisible()
    expect(errors.problems).toEqual([])
  })

  test("Import tab shows the archive import view", async ({ page }) => {
    await page.getByRole("button", { name: "Import", exact: true }).click()
    await expect(page.locator('input[type="file"]').first()).toBeAttached()
  })

  test("a launcher instance says what came of it", async ({ page }) => {
    await page.route("**/api/instances/import", (route) => route.fulfill({ json: { id: "alpha", note: "It runs Fabric 0.15.7 for Minecraft 1.20.1." } }))
    await page.getByRole("button", { name: "Import", exact: true }).click()
    await expect(page.getByText("a Prism Launcher or MultiMC instance")).toBeVisible()
    await page.locator('input[type="file"][accept=".zip"]').setInputFiles({ name: "pack.zip", mimeType: "application/zip", buffer: Buffer.from("PK") })
    await page.getByRole("button", { name: /Next/ }).click()
    await page.getByRole("checkbox", { name: /accept the Minecraft EULA/ }).check()
    await page.getByRole("button", { name: "Create Instance" }).click()
    await expect(page.getByRole("alertdialog", { name: "Instance Imported" })).toContainText("It runs Fabric 0.15.7")
  })

  test("Modrinth tab loads the modpack search", async ({ page, errors }) => {
    await page.getByRole("button", { name: "Modrinth", exact: true }).click()
    await expect(page.getByRole("button", { name: "Modrinth", exact: true })).toBeVisible()
    expect(errors.problems).toEqual([])
  })
})

test.describe("Add Instance CurseForge", () => {
  test("CurseForge tab loads the modpack search", async ({ page, errors }) => {
    await page.goto("/")
    await expect(page.getByText("Alpha Server").first()).toBeVisible()
    await page.getByRole("button", { name: /Add Instance/ }).click()
    await page.getByRole("button", { name: "CurseForge", exact: true }).click()
    await expect(page.getByPlaceholder("Search curseforge modpacks...")).toBeVisible()
    expect(errors.problems).toEqual([])
  })

  test("CurseForge tab shows why the search failed", async ({ page, errors }) => {
    errors.expect(/503/, /Search error/)
    await page.route("**/api/mods/search/curseforge*", (route) =>
      route.fulfill({ status: 503, json: { detail: "CURSEFORGE_API_KEY is not set" } }),
    )
    await page.goto("/")
    await expect(page.getByText("Alpha Server").first()).toBeVisible()
    await page.getByRole("button", { name: /Add Instance/ }).click()
    await page.getByRole("button", { name: "CurseForge", exact: true }).click()
    await expect(page.getByRole("alert")).toContainText("CURSEFORGE_API_KEY is not set")
  })
})

test.describe("Add Instance group", () => {
  let created: Record<string, unknown>[]
  let imported: string[]

  test.beforeEach(async ({ page }) => {
    created = []
    imported = []
    await page.route("**/api/groups", (route) => route.fulfill({ json: ["No group", "Survival"] }))
    await page.route("**/api/instances", (route) => {
      if (route.request().method() !== "POST") {
        if (!imported.length) return route.fallback()
        return route.fulfill({ json: [...MOCK_INSTANCES, { ...MOCK_INSTANCES[0], id: "new-server", name: "Imported World" }] })
      }
      created.push(route.request().postDataJSON())
      return route.fulfill({ json: { id: "new-server", name: "New Server" } })
    })
    await page.route("**/api/instances/import", (route) => {
      imported.push(route.request().postData() || "")
      return route.fulfill({ json: { id: "new-server", warning: "Dropped volumes." } })
    })
    await page.goto("/")
    await expect(page.getByText("Alpha Server").first()).toBeVisible()
    await page.getByRole("button", { name: /Add Instance/ }).click()
  })

  const group = (page: import("@playwright/test").Page) => page.getByRole("combobox", { name: "Group" })

  const createCustom = async (page: import("@playwright/test").Page) => {
    await page.getByPlaceholder("e.g. My Modded World").fill("New Server")
    await page.getByRole("button", { name: /Next/ }).click()
    await page.getByRole("checkbox", { name: /accept the Minecraft EULA/ }).check()
    await page.getByRole("button", { name: "Create Instance" }).click()
  }

  test("lists existing groups and creates the instance in the chosen one", async ({ page }) => {
    await expect(group(page).locator("option")).toHaveText(["No group", "Survival", "+ New Group..."])
    await group(page).selectOption("Survival")
    await createCustom(page)
    await expect.poll(() => created.map((c) => c.group)).toEqual(["Survival"])
  })

  test("a server in a new group shows up without a reload", async ({ page }) => {
    await page.route("**/api/instances", (route) => {
      if (route.request().method() === "POST" || !created.length) return route.fallback()
      return route.fulfill({ json: [...MOCK_INSTANCES, { ...MOCK_INSTANCES[0], id: "new-server", name: "New Server", group: "Creative" }] })
    })
    await group(page).selectOption("+ New Group...")
    await page.getByRole("textbox").last().fill("Creative")
    await page.getByRole("button", { name: "OK" }).click()
    await createCustom(page)
    // The mocked group list never has it, like the one loaded before the server was created
    await expect(page.getByRole("main").getByText("New Server")).toBeVisible()
    await expect(page.getByRole("main").getByText("Creative")).toBeVisible()
  })

  test("+ New Group... prompts for a name and selects it", async ({ page }) => {
    await group(page).selectOption("+ New Group...")
    await page.getByRole("textbox").last().fill("Creative")
    await page.getByRole("button", { name: "OK" }).click()
    await expect(group(page)).toHaveValue("Creative")
    await createCustom(page)
    await expect.poll(() => created.map((c) => c.group)).toEqual(["Creative"])
  })

  test("imports go to the chosen group", async ({ page }) => {
    await page.getByRole("button", { name: "Import", exact: true }).click()
    await page.locator('input[type="file"]').first().setInputFiles({ name: "world.zip", mimeType: "application/zip", buffer: Buffer.from("PK") })
    await group(page).selectOption("Survival")
    await page.getByRole("button", { name: /Next/ }).click()
    await page.getByRole("checkbox", { name: /accept the Minecraft EULA/ }).check()
    await page.getByRole("button", { name: "Create Instance" }).click()
    await expect.poll(() => imported.length).toBe(1)
    await expect(page.getByText("Imported with changes", { exact: true })).toBeVisible()
    await expect(page.getByText("Imported World", { exact: true }).first()).toBeVisible()
    expect(imported[0]).toMatch(/name="group"\r\n\r\nSurvival\r\n/)
    // The server keeps the name in the export unless another is typed (#332)
    expect(imported[0]).not.toContain('name="name"')
  })

  test("imports get the name that's typed", async ({ page }) => {
    await page.getByRole("button", { name: "Import", exact: true }).click()
    await page.locator('input[type="file"]').first().setInputFiles({ name: "My_SMP-1.zip", mimeType: "application/zip", buffer: Buffer.from("PK") })
    const name = page.getByPlaceholder("Leave empty to keep the name it has")
    await expect(name).toHaveValue("")
    await name.fill("Bob's SMP")
    await page.getByRole("button", { name: /Next/ }).click()
    await page.getByRole("checkbox", { name: /accept the Minecraft EULA/ }).check()
    await page.getByRole("button", { name: "Create Instance" }).click()
    await expect.poll(() => imported.length).toBe(1)
    expect(imported[0]).toMatch(/name="name"\r\n\r\nBob's SMP\r\n/)
  })

  test("the group resets when the window is reopened", async ({ page }) => {
    await group(page).selectOption("Survival")
    await page.getByRole("button", { name: "Cancel" }).click()
    await page.getByRole("button", { name: /Add Instance/ }).click()
    await expect(group(page)).toHaveValue("No group")
  })
})

test.describe("Add Instance EULA", () => {
  let created: Record<string, unknown>[]
  let imported: string[]

  test.beforeEach(async ({ page }) => {
    created = []
    imported = []
    await page.route("**/api/instances", (route) => {
      if (route.request().method() !== "POST") return route.fallback()
      created.push(route.request().postDataJSON())
      return route.fulfill({ json: { id: "new-server", name: "New Server" } })
    })
    await page.route("**/api/instances/import", (route) => {
      imported.push(route.request().postData() || "")
      return route.fulfill({ json: { id: "new-server", message: "Instance imported successfully" } })
    })
    await page.goto("/")
    await expect(page.getByText("Alpha Server").first()).toBeVisible()
    await page.getByRole("button", { name: /Add Instance/ }).click()
  })

  const eula = (page: import("@playwright/test").Page) => page.getByRole("checkbox", { name: /accept the Minecraft EULA/ })
  const create = (page: import("@playwright/test").Page) => page.getByRole("button", { name: "Create Instance" })

  test("Create stays disabled until the EULA is accepted, then sends the acceptance", async ({ page }) => {
    await page.getByPlaceholder("e.g. My Modded World").fill("New Server")
    await page.getByRole("button", { name: /Next/ }).click()
    await expect(eula(page)).not.toBeChecked()
    await expect(page.getByRole("link", { name: "Minecraft EULA" })).toHaveAttribute("href", "https://aka.ms/MinecraftEULA")
    await expect(create(page)).toBeDisabled()
    await eula(page).check()
    await create(page).click()
    await expect.poll(() => created.length).toBe(1)
    expect(created[0].eula_accepted).toBe(true)
  })

  test("imports send the acceptance", async ({ page }) => {
    await page.getByRole("button", { name: "Import", exact: true }).click()
    await page.locator('input[type="file"]').first().setInputFiles({ name: "world.zip", mimeType: "application/zip", buffer: Buffer.from("PK") })
    await page.getByRole("button", { name: /Next/ }).click()
    await expect(create(page)).toBeDisabled()
    await eula(page).check()
    await create(page).click()
    await expect.poll(() => imported.length).toBe(1)
    expect(imported[0]).toMatch(/name="eula_accepted"\r\n\r\ntrue\r\n/)
  })

  test("the acceptance resets when the window is reopened", async ({ page }) => {
    await page.getByPlaceholder("e.g. My Modded World").fill("New Server")
    await page.getByRole("button", { name: /Next/ }).click()
    await eula(page).check()
    await page.getByRole("button", { name: "Cancel" }).click()
    await page.getByRole("button", { name: /Add Instance/ }).click()
    await page.getByPlaceholder("e.g. My Modded World").fill("New Server")
    await page.getByRole("button", { name: /Next/ }).click()
    await expect(eula(page)).not.toBeChecked()
  })
})

test.describe("Add Instance server settings", () => {
  test("an out-of-range value blocks Create until fixed (#296)", async ({ page }) => {
    const created: { properties: Record<string, string> }[] = []
    await page.route("**/api/server-properties/fields*", (route) => route.fulfill({ json: { fields: [
      { key: "view-distance", env: "VIEW_DISTANCE", label: "View distance", type: "number", default: "10", help: "", options: null, min: 2, max: 32, max_length: null },
    ] } }))
    await page.route("**/api/instances", (route) => {
      if (route.request().method() !== "POST") return route.fallback()
      created.push(route.request().postDataJSON())
      return route.fulfill({ json: { id: "new-server", name: "New Server" } })
    })
    await page.goto("/")
    await expect(page.getByText("Alpha Server").first()).toBeVisible()
    await page.getByRole("button", { name: /Add Instance/ }).click()
    await page.getByPlaceholder("e.g. My Modded World").fill("New Server")
    await page.getByRole("button", { name: /Next/ }).click()
    await page.getByRole("checkbox", { name: /accept the Minecraft EULA/ }).check()
    const advanced = page.getByRole("button", { name: /Advanced: server settings/ })
    const create = page.getByRole("button", { name: "Create Instance" })
    const viewDistance = page.getByLabel("View distance")
    await advanced.click()
    await viewDistance.fill("999")
    await expect(viewDistance).toHaveAccessibleDescription("View distance must be between 2 and 32.")
    await expect(create).toBeDisabled()
    // Still named with the section closed
    await advanced.click()
    await expect(page.getByRole("alert")).toHaveText("View distance must be between 2 and 32.")

    await advanced.click()
    await viewDistance.fill("12")
    await expect(page.getByText(/must be/)).toHaveCount(0)
    await create.click()
    await expect.poll(() => created.map((c) => c.properties)).toEqual([{ VIEW_DISTANCE: "12" }])
  })
})

test.describe("Add Instance icon rejection (#223)", () => {
  test("surfaces backend icon rejection after creating a custom instance", async ({ page, errors }) => {
    errors.expect(/400/)
    await page.route("**/api/instances", (route) => {
      if (route.request().method() !== "POST") return route.fallback()
      return route.fulfill({ json: { id: "new-server", name: "New Server" } })
    })
    await page.route("**/api/instances/new-server/icon", (route) =>
      route.fulfill({ status: 400, json: { detail: "Invalid icon data." } }),
    )
    await page.goto("/")
    await expect(page.getByText("Alpha Server").first()).toBeVisible()
    await page.getByRole("button", { name: /Add Instance/ }).click()
    await page.getByPlaceholder("e.g. My Modded World").fill("New Server")
    await page.locator('input[type="file"][accept*="image/x-icon"]').last().setInputFiles({
      name: "evil.svg",
      mimeType: "image/svg+xml",
      buffer: Buffer.from("<svg/>"),
    })
    await page.getByRole("button", { name: /Next/ }).click()
    await page.getByRole("checkbox", { name: /accept the Minecraft EULA/ }).check()
    await page.getByRole("button", { name: "Create Instance" }).click()
    await expect(page.getByText("Icon Upload Failed")).toBeVisible()
    await expect(page.getByText(/custom icon was rejected: Invalid icon data\./)).toBeVisible()
  })
})
