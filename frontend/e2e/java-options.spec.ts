import type { Page } from "@playwright/test"
import { test, expect } from "./fixtures"

type Env = Record<string, string>

async function openConfiguration(page: Page, environment: Env, answer?: { status: number; detail: string }) {
  const puts: { environment: Env }[] = []
  await page.route("**/api/instances/*/config", (route) => {
    if (route.request().method() === "PUT") {
      puts.push(route.request().postDataJSON())
      return answer
        ? route.fulfill({ status: answer.status, json: { detail: answer.detail } })
        : route.fulfill({ json: { message: "Config updated" } })
    }
    return route.fulfill({ json: { image: "itzg/minecraft-server", environment, restart_policy: "always" } })
  })
  await page.goto("/")
  await page.getByText("Alpha Server").first().click()
  await page.getByRole("button", { name: "Edit" }).first().click()
  await page.getByRole("button", { name: "Configuration" }).click()
  return puts
}

async function save(page: Page) {
  await page.getByRole("button", { name: "Save Changes" }).click()
  await page.getByRole("alertdialog").getByRole("button", { name: "Save", exact: true }).click()
}

test.describe("Java launch options (#56)", () => {
  test("a preset, initial RAM and arguments are saved as the image's variables", async ({ page }) => {
    const puts = await openConfiguration(page, { TYPE: "PAPER", VERSION: "1.21.4", MEMORY: "4G" })
    await expect(page.getByLabel("Preset")).toHaveValue("default")
    await page.getByLabel("Preset").selectOption("aikar")
    await page.getByLabel("Initial RAM").fill("2g")
    await page.getByLabel("Custom Java arguments").fill("-Dfirst=1\n-Dsecond=$x")
    await save(page)

    await expect.poll(() => puts.length).toBe(1)
    expect(puts[0].environment).toMatchObject({
      MEMORY: "4G", INIT_MEMORY: "2G", USE_AIKAR_FLAGS: "true", JVM_OPTS: "-Dfirst=1 -Dsecond=$x",
    })
    // RAM doesn't move with the initial RAM, or the other way round
    await expect(page.getByLabel("RAM", { exact: true })).toHaveValue("4G")
    await expect(page.getByLabel("Custom Java arguments")).toHaveValue("-Dfirst=1 -Dsecond=$x")
  })

  test("Isopod's own argument isn't shown, and taking everything back leaves no changes", async ({ page }) => {
    const own = "--add-opens java.base/sun.misc=ALL-UNNAMED"
    await openConfiguration(page, { TYPE: "FABRIC", VERSION: "1.21.4", MEMORY: "4G", JVM_OPTS: own })
    const args = page.getByLabel("Custom Java arguments")
    await expect(args).toHaveValue("")
    await args.pressSequentially("-Da=1 -Db=2")
    await expect(args).toHaveValue("-Da=1 -Db=2")
    await expect(page.locator(`input[value="${own} -Da=1 -Db=2"]`)).toHaveCount(1)
    await args.fill("")
    await expect(page.locator(`input[value="${own}"]`)).toHaveCount(1)
  })

  test("an initial RAM above the server's RAM is pointed out", async ({ page }) => {
    await openConfiguration(page, { TYPE: "PAPER", VERSION: "1.21.4", MEMORY: "2G" })
    const initial = page.getByLabel("Initial RAM")
    await initial.fill("3G")
    await expect(page.getByText("More than the server's RAM (2G).")).toBeVisible()
    await initial.fill("lots")
    await expect(page.getByText("Use a size like 2G or 512M")).toBeVisible()
    await initial.fill("256M")
    await expect(initial).toHaveAttribute("aria-invalid", "false")
  })

  test("leaving Low RAM takes back only the initial RAM it filled in", async ({ page }) => {
    await openConfiguration(page, { TYPE: "PAPER", VERSION: "1.21.4", MEMORY: "2G" })
    const preset = page.getByLabel("Preset")
    const initial = page.getByLabel("Initial RAM")
    await preset.selectOption("low-ram")
    await expect(initial).toHaveValue("512M")
    await preset.selectOption("default")
    await expect(initial).toHaveValue("")
    await initial.fill("512M")
    await preset.selectOption("low-ram")
    await preset.selectOption("aikar")
    await expect(initial).toHaveValue("512M")
  })

  test("a refused argument says why and keeps what was typed", async ({ page, errors }) => {
    errors.expect(/status of 400/)
    const detail = "Set the server's memory with RAM and Initial RAM instead of -Xmx8G."
    await openConfiguration(page, { TYPE: "PAPER", VERSION: "1.21.4", MEMORY: "2G" }, { status: 400, detail })
    await page.getByLabel("Custom Java arguments").fill("-Xmx8G")
    await save(page)
    await expect(page.getByRole("alertdialog")).toContainText(detail)
    await page.getByRole("alertdialog").getByRole("button", { name: "OK" }).click()
    await expect(page.getByLabel("Custom Java arguments")).toHaveValue("-Xmx8G")
  })

  test("Bedrock servers don't have them", async ({ page }) => {
    await openConfiguration(page, { TYPE: "BEDROCK", VERSION: "LATEST" })
    await expect(page.getByLabel("Restart automatically")).toBeVisible()
    await expect(page.getByText("Java launch options")).toHaveCount(0)
  })
})
