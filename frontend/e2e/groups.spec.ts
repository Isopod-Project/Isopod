import { test, expect, MOCK_INSTANCES } from "./fixtures"
import type { Page } from "@playwright/test"

const header = (page: Page, name: string) => page.getByRole("region", { name, exact: true }).getByRole("button").first()
const tile = (page: Page, name: string) => page.getByRole("main").getByTestId("server-tile").filter({ hasText: name })

test.describe("Groups on the dashboard", () => {
  let servers: typeof MOCK_INSTANCES

  test.beforeEach(async ({ page }) => {
    const [alpha, beta] = MOCK_INSTANCES
    servers = [alpha, { ...beta, group: "Survival" }, { ...beta, id: "gamma", name: "Gamma Server", group: "Survival" }].map((s) => ({ ...s, has_compose: true }))
    await page.route("**/api/instances", (route) => route.request().method() === "GET" ? route.fulfill({ json: servers }) : route.fallback())
    await page.route("**/api/groups", (route) => route.fulfill({ json: [...new Set(["No group", ...servers.map((s) => s.group)])] }))
    await page.route("**/api/instances/*/status", (route) => {
      const id = new URL(route.request().url()).pathname.split("/")[3]
      return route.fulfill({ json: { instance_id: id, is_running: id === "beta", is_ready: id === "beta", containers: [], crash: id === "gamma" ? { state: "crashed", exit_code: 1 } : null } })
    })
    await page.goto("/")
    await expect(tile(page, "Beta Server")).toBeVisible()
  })

  test("a header folds its group away, says what's going on inside, and that lasts", async ({ page, errors }) => {
    const survival = header(page, "Survival")
    await expect(survival).toHaveAttribute("aria-expanded", "true")
    await expect(survival).not.toContainText("running")
    await survival.click()
    await expect(survival).toHaveAttribute("aria-expanded", "false")
    await expect(tile(page, "Beta Server")).toHaveCount(0)
    await expect(survival).toContainText("2 servers")
    await expect(survival).toContainText("1 running")
    await expect(survival).toContainText("1 crashed")
    await expect(tile(page, "Alpha Server")).toBeVisible()

    await header(page, "Servers").press("Enter")
    await expect(tile(page, "Alpha Server")).toHaveCount(0)

    // Also with the first server selected by itself
    await page.reload()
    await expect(survival).toHaveAttribute("aria-expanded", "false")
    await expect(header(page, "Servers")).toHaveAttribute("aria-expanded", "false")
    await expect(page.getByRole("complementary").getByText("Alpha Server").first()).toBeVisible()
    await survival.click()
    await expect(tile(page, "Beta Server")).toBeVisible()
    expect(errors.problems).toEqual([])
  })

  test("on a phone, a collapsed group's name and buttons don't cover each other", async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 740 })
    await page.reload() // Without a server that's open, which would cover the dashboard
    const survival = page.getByRole("region", { name: "Survival", exact: true })
    await header(page, "Survival").click()
    await expect(header(page, "Survival")).toContainText("1 crashed")
    const parts = await survival.evaluate((region) => {
      const boxes = [...region.querySelectorAll("button > span, button[title]")].map((e) => e.getBoundingClientRect())
      const overlaps = boxes.some((a, i) => boxes.slice(i + 1).some((b) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1))
      return { overlaps, name: boxes[0].width, fits: boxes.every((b) => b.right <= window.innerWidth) }
    })
    expect(parts).toMatchObject({ overlaps: false, fits: true })
    expect(parts.name).toBeGreaterThan(40)
  })

  test("a renamed group stays collapsed, and ungrouping forgets it", async ({ page }) => {
    const move = (from: string, to: string) => { servers = servers.map((s) => s.group === from ? { ...s, group: to } : s) }
    await page.route("**/api/groups/Survival/rename", (route) => {
      move("Survival", route.request().postDataJSON().new_name)
      return route.fulfill({ json: {} })
    })
    await page.route("**/api/groups/Creative", (route) => { move("Creative", "No group"); return route.fulfill({ json: {} }) })
    const region = (name: string) => page.getByRole("region", { name, exact: true })

    await region("Survival").getByRole("button", { name: "Rename" }).click()
    await page.getByRole("alertdialog").getByRole("button", { name: "Cancel" }).click()
    await expect(header(page, "Survival")).toHaveAttribute("aria-expanded", "true")

    await header(page, "Survival").click()
    await region("Survival").getByRole("button", { name: "Rename" }).click()
    await page.getByRole("alertdialog").getByRole("textbox").fill("Creative")
    await page.keyboard.press("Enter")
    await expect(header(page, "Creative")).toHaveAttribute("aria-expanded", "false")

    await region("Creative").getByRole("button", { name: "Ungroup" }).click()
    await page.getByRole("alertdialog").getByRole("button", { name: "Ungroup" }).click()
    await expect(tile(page, "Beta Server")).toBeVisible()
    expect(await page.evaluate(() => localStorage.getItem("isopod_collapsed_groups"))).toBeNull()
  })

  test("a new server in a collapsed group opens it", async ({ page }) => {
    await page.route("**/api/instances", (route) => {
      if (route.request().method() !== "POST") return route.fallback()
      const made = { ...MOCK_INSTANCES[0], id: "delta", name: "Delta Server", group: "Survival" }
      servers = [...servers, made]
      return route.fulfill({ json: made })
    })
    await header(page, "Survival").click()
    await page.getByRole("button", { name: "Add Instance" }).click()
    await page.getByRole("combobox", { name: "Group" }).selectOption("Survival")
    await page.getByPlaceholder("e.g. My Modded World").fill("Delta Server")
    await page.getByRole("button", { name: /Next/ }).click()
    await page.getByRole("checkbox", { name: /accept the Minecraft EULA/ }).check()
    await page.getByRole("button", { name: "Create Instance" }).click()
    await expect(tile(page, "Delta Server")).toBeVisible()
  })
})
