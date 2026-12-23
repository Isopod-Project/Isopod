import { test, expect, MOCK_INSTANCES } from "./fixtures"
import type { Page } from "@playwright/test"

const status = { instance_id: "alpha", is_running: false, is_ready: false, containers: [] }

// Opens Edit with settings that only arrive when the returned function is called (#105)
async function openEditSlowly(page: Page, environment: Record<string, string>, type: string | undefined) {
  let release = () => {}
  const held = new Promise<void>((resolve) => { release = resolve })
  await page.route("**/api/instances", (route) => route.fulfill({ json: MOCK_INSTANCES.map((inst) => ({ ...inst, has_compose: true })) }))
  await page.route("**/api/instances/*/status", (route) => route.fulfill({ json: { ...status, type, version: type && environment.VERSION } }))
  await page.route("**/api/instances/alpha/config", async (route) => {
    await held
    return route.fulfill({ json: { image: "itzg/minecraft-server", environment } })
  })
  await page.goto("/")
  await page.getByRole("main").getByText("Alpha Server").click()
  await page.locator("aside").getByRole("button", { name: "Edit" }).click()
  await expect(page.getByRole("heading", { name: "Editing: Alpha Server" })).toBeVisible()
  return release
}

for (const [what, environment, type, loading, loaded] of [
  ["a Fabric server", { TYPE: "FABRIC", VERSION: "1.21.1" }, "FABRIC", "Fabric1.21.1", "Fabric1.21.1"],
  ["a modpack server", { TYPE: "MODRINTH", ISOPOD_MODPACK_LOADER: "NEOFORGE", VERSION: "1.21.1" }, "MODRINTH", "Modrinth pack1.21.1", "NeoForge · Modrinth pack1.21.1"],
  ["a server without a status yet", { TYPE: "PAPER", VERSION: "1.21.1" }, undefined, "Loading…", "Paper1.21.1"],
] as const) test(`Edit says nothing wrong about ${what} while its settings load`, async ({ page }) => {
  const release = await openEditSlowly(page, environment, type)
  const pill = page.getByTestId("server-type")
  await expect(pill).toHaveText(loading)
  await expect(page.getByText("Unsaved Changes")).toHaveCount(0)
  await expect(page.getByRole("button", { name: "Save Changes" })).toBeDisabled()
  release()
  await expect(pill).toHaveText(loaded)
  await expect(page.getByText("Unsaved Changes")).toHaveCount(0)
})

test("a new server with a deleted one's name doesn't show that one's type", async ({ page }) => {
  let deleted = false
  let config = 0
  const never = new Promise<void>(() => {})
  await page.route("**/api/instances", (route) => route.fulfill({ json: MOCK_INSTANCES.map((inst) => ({ ...inst, has_compose: true })) }))
  await page.route("**/api/instances/*/status", async (route) => {
    if (deleted) await never
    return route.fulfill({ json: { ...status, type: "VANILLA", version: "1.20.4" } })
  })
  await page.route("**/api/instances/alpha/config", async () => { config++; await never })
  await page.route("**/api/instances/alpha", (route) => { deleted = true; return route.fulfill({ json: {} }) })
  await page.goto("/")
  await page.getByRole("main").getByText("Alpha Server").click()
  const aside = page.locator("aside")
  await aside.getByRole("button", { name: "Delete", exact: true }).click()
  await page.getByRole("dialog").getByRole("button", { name: "Delete", exact: true }).click()
  await expect(page.getByRole("dialog")).toHaveCount(0)
  // The mocked list still has it, like one that was created again
  await page.getByRole("main").getByText("Alpha Server").click()
  await aside.getByRole("button", { name: "Edit" }).click()
  await expect(page.getByTestId("server-type")).toHaveText("Loading…")
  expect(config).toBeGreaterThan(0)
})

test("a dashboard without servers offers to add one (#110)", async ({ page }) => {
  await page.route("**/api/instances", (route) => route.fulfill({ json: [] }))
  await page.goto("/")
  const main = page.getByRole("main")
  await expect(main.getByText("No servers yet")).toBeVisible()
  await main.getByRole("button", { name: "Add Instance" }).click()
  await expect(page.getByPlaceholder("e.g. My Modded World")).toBeVisible()
})
