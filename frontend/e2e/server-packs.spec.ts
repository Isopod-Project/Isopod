import { test, expect } from "./fixtures"
import type { Page } from "@playwright/test"

const CLIENT = "Isopod will use the client pack and filter out known client-only mods."

test.describe("CurseForge server packs", () => {
  let created: Record<string, unknown>[]

  const open = async (page: Page, others: { id: string; name: string }[] = []) => {
    created = []
    await page.route("**/api/instances", (route) => {
      if (route.request().method() !== "POST") return route.fallback()
      created.push(route.request().postDataJSON())
      return route.fulfill({ json: { id: "new-server" } })
    })
    await page.route("**/api/mods/search/curseforge*", (route) =>
      route.fulfill({ json: [{ id: "77", name: "Big Pack" }, ...others].map((pack) => ({ ...pack, summary: "", author: "a", downloads: 1, provider: "curseforge" })) }))
    await page.route("**/api/mods/curseforge/77/versions", (route) =>
      route.fulfill({ json: [
        { id: "1", name: "Big Pack 2", game_versions: ["1.20.1"], loaders: ["forge"], version_type: "release" },
        { id: "2", name: "Big Pack 1", game_versions: ["1.20.1"], loaders: ["forge"], version_type: "release" },
      ] }))
    await page.goto("/")
    await expect(page.getByText("Alpha Server").first()).toBeVisible()
    await page.getByRole("button", { name: /Add Instance/ }).click()
    await page.getByRole("button", { name: "CurseForge", exact: true }).click()
    await page.getByRole("button", { name: "Big Pack", exact: true }).click()
  }

  const nextWithEula = async (page: Page) => {
    await page.getByRole("button", { name: /Next/ }).click()
    await page.getByRole("checkbox", { name: /accept the Minecraft EULA/ }).check()
  }

  test("says before creating what each version is installed from", async ({ page }) => {
    await page.route("**/api/modpacks/server-pack?*", (route) => {
      const params = new URL(route.request().url()).searchParams
      expect(params.get("project")).toBe("77")
      return route.fulfill({ json: params.get("version") === "1"
        ? { source: "server", reason: null, size: 180 * 1024 ** 2 }
        : { source: "client", reason: "This pack has no server pack.", size: null } })
    })
    await open(page)
    await expect(page.getByText("Isopod will install this pack's server pack, the version its author made for servers (180 MB).")).toBeVisible()
    await page.getByRole("combobox", { name: "Modpack version" }).selectOption("2")
    await expect(page.getByText(`This pack has no server pack. ${CLIENT}`)).toBeVisible()
    await expect(page.getByText("Isopod will install this pack's server pack")).toHaveCount(0)
    await nextWithEula(page)
    await expect(page.getByText(`This pack has no server pack. ${CLIENT}`)).toBeVisible()
    await page.getByRole("button", { name: "Create Instance" }).click()
    await expect.poll(() => created.map((c) => [c.cf_id, c.modpack_version])).toEqual([["77", "2"]])
  })

  test("waits for the answer before the server can be created", async ({ page }) => {
    let answer = () => {}
    const asked = new Promise<void>((resolve) => { answer = resolve })
    await page.route("**/api/modpacks/server-pack?*", async (route) => {
      await asked
      await route.fulfill({ json: { source: "client", reason: "This pack has no server pack.", size: null } })
    })
    await open(page)
    await nextWithEula(page)
    await expect(page.getByText("Looking for a server pack...")).toBeVisible()
    await expect(page.getByRole("button", { name: "Create Instance" })).toBeDisabled()
    answer()
    await expect(page.getByText(CLIENT)).toBeVisible()
    await expect(page.getByRole("button", { name: "Create Instance" })).toBeEnabled()
  })

  test("a version of the pack picked before is never used for another", async ({ page }) => {
    let answer = () => {}
    const asked = new Promise<void>((resolve) => { answer = resolve })
    await page.route("**/api/modpacks/server-pack?*", (route) =>
      route.fulfill({ json: { source: "client", reason: "This pack has no server pack.", size: null } }))
    await page.route("**/api/mods/curseforge/88/versions", async (route) => {
      await asked
      await route.fulfill({ json: [{ id: "8", name: "Other 1", game_versions: ["1.20.1"], loaders: ["forge"], version_type: "release" }] })
    })
    await open(page, [{ id: "88", name: "Other Pack" }])
    const next = page.getByRole("button", { name: /Next/ })
    await expect(next).toBeEnabled()
    await page.getByRole("button", { name: "Other Pack", exact: true }).click()
    await expect(next).toBeDisabled()
    // Back to the first one, before the other's versions arrive
    await page.getByRole("button", { name: "Big Pack", exact: true }).click()
    await expect(page.getByRole("combobox", { name: "Modpack version" })).toHaveValue("1")
    const late = page.waitForResponse("**/api/mods/curseforge/88/versions")
    answer()
    await (await late).finished()
    await expect(page.getByRole("combobox", { name: "Modpack version" }).locator("option")).toHaveCount(2)
    await nextWithEula(page)
    await page.getByRole("button", { name: "Create Instance" }).click()
    await expect.poll(() => created.map((c) => [c.cf_id, c.modpack_version])).toEqual([["77", "1"]])
  })

  test("a failed check doesn't stop the server from being created", async ({ page, errors }) => {
    errors.expect(/502/)
    await page.route("**/api/modpacks/server-pack?*", (route) => route.fulfill({ status: 502, json: { detail: "no" } }))
    await open(page)
    await expect(page.getByText(`Isopod couldn't check whether this pack has a server pack. ${CLIENT}`)).toBeVisible()
    await nextWithEula(page)
    await expect(page.getByRole("button", { name: "Create Instance" })).toBeEnabled()
  })

  test("other new servers show nothing about it", async ({ page }) => {
    let asked = 0
    await page.route("**/api/modpacks/server-pack?*", (route) => { asked++; return route.fulfill({ json: {} }) })
    await page.goto("/")
    await page.getByRole("button", { name: /Add Instance/ }).click()
    await page.getByPlaceholder("e.g. My Modded World").fill("New Server")
    await nextWithEula(page)
    await expect(page.getByRole("button", { name: "Create Instance" })).toBeEnabled()
    expect(asked).toBe(0)
  })

  for (const [name, answer, text] of [
    ["server pack", { source: "server", reason: null }, "The modpack is installed from its server pack."],
    ["client pack", { source: "client", reason: "This pack has no server pack." },
     "The modpack is installed from the client pack, without known client-only mods. This pack has no server pack."],
    ["no modpack", { source: null, reason: null }, null],
  ] as const) {
    test(`the Mods tab says what it's installed from: ${name}`, async ({ page }) => {
      await page.route("**/api/instances/*/config", (route) =>
        route.fulfill({ json: { image: "itzg/minecraft-server", environment: { TYPE: "AUTO_CURSEFORGE", VERSION: "1.20.1" } } }))
      const answered = page.waitForResponse("**/modpack-source")
      await page.route("**/api/instances/*/modpack-source", (route) => route.fulfill({ json: answer }))
      await page.goto("/")
      await page.getByText("Alpha Server").first().click()
      await page.getByRole("button", { name: "Edit" }).first().click()
      await page.getByRole("button", { name: "Mods", exact: true }).click()
      await answered
      if (text) await expect(page.getByTestId("modpack-source")).toHaveText(text)
      else await expect(page.getByTestId("modpack-source")).toHaveCount(0)
    })
  }
})
