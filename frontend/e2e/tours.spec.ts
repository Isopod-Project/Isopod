import type { Locator, Page } from "@playwright/test"
import { test, expect, MOCK_INSTANCES } from "./fixtures"

const release = "v0.6.0"
const welcomeSave = { seen: ["welcome"], last_version: release }
const updateSave = { seen: ["whats-new-v0.6.0"], last_version: release }
const welcomeSteps = ["Add a server", "Your servers", "Start and stop", "Edit a server", "Settings", "Help"]
const offer = (page: Page) => page.getByTestId("tour-offer")
const tour = (page: Page) => page.getByTestId("spotlight-tour")
const card = (page: Page) => tour(page).getByRole("dialog")
const button = (area: Locator, name: string) => area.getByRole("button", { name, exact: true })
const settingsHeading = (page: Page) => page.getByRole("heading", { name: "Application Settings" })

async function mockTours(page: Page, lastVersion: string | null = null, currentVersion = release, seen: string[] = []) {
  let state = { seen, last_version: lastVersion, current_version: currentVersion }
  const puts: unknown[] = []
  await page.route("**/api/tours", (route) => {
    if (route.request().method() === "PUT") {
      const update = route.request().postDataJSON()
      puts.push(update)
      state = { ...state, ...update }
    }
    return route.fulfill({ json: state })
  })
  return puts
}

async function startWelcome(page: Page) {
  const puts = await mockTours(page)
  await page.goto("/")
  await expect(offer(page).getByRole("heading", { name: "Welcome to Isopod" })).toBeVisible()
  await button(offer(page), "Take the tour").click()
  await expect(card(page)).toBeVisible()
  return puts
}

async function completeSteps(page: Page, titles: string[]) {
  for (const [index, title] of titles.entries()) {
    await expect(card(page).getByRole("heading", { name: title, exact: true })).toBeVisible()
    await expect(card(page).getByText(`${index + 1} of ${titles.length}`, { exact: true })).toBeVisible()
    await button(card(page), index === titles.length - 1 ? "Done" : "Next").click()
  }
  await expect(tour(page)).toHaveCount(0)
}

async function expectHighlighted(page: Page, target: Locator) {
  await expect(target).toBeVisible()
  await expect.poll(async () => {
    const ring = await page.getByTestId("tour-spotlight").boundingBox()
    const box = await target.boundingBox()
    return !!ring && !!box && box.x >= ring.x && box.y >= ring.y
      && box.x + box.width <= ring.x + ring.width && box.y + box.height <= ring.y + ring.height
  }).toBe(true)
}

const waitForTourRead = (page: Page) =>
  page.waitForResponse((r) => r.url().endsWith("/api/tours") && r.request().method() === "GET")

test.describe("Spotlight tours (#302)", () => {
  test("accepting the welcome offer saves it and walks through all six steps", async ({ page }) => {
    const puts = await startWelcome(page)
    await expect.poll(() => puts).toEqual([welcomeSave])
    await completeSteps(page, welcomeSteps)
  })

  test("skipping the welcome offer persists across reload", async ({ page }) => {
    const puts = await mockTours(page)
    await page.goto("/")
    await button(offer(page), "Skip").click()
    await expect.poll(() => puts).toEqual([welcomeSave])
    await expect(offer(page)).toBeHidden()
    const [read] = await Promise.all([waitForTourRead(page), page.reload()])
    expect(await read.json()).toEqual({ ...welcomeSave, current_version: release })
    await expect(page.getByRole("main").getByText(MOCK_INSTANCES[0].name)).toBeVisible()
    await expect(offer(page)).toBeHidden()
  })

  test("Back and arrow keys navigate, and Escape closes the tour", async ({ page }) => {
    await startWelcome(page)
    const heading = card(page).getByRole("heading")
    await expect(button(card(page), "Back")).toBeDisabled()
    await button(card(page), "Next").click()
    await expect(heading).toHaveText("Your servers")
    await button(card(page), "Back").click()
    await expect(heading).toHaveText("Add a server")
    await page.keyboard.press("ArrowRight")
    await expect(heading).toHaveText("Your servers")
    await page.keyboard.press("ArrowLeft")
    await expect(heading).toHaveText("Add a server")
    await page.keyboard.press("Escape")
    await expect(tour(page)).toBeHidden()
    await expect(settingsHeading(page)).toBeHidden()
  })

  test("Next receives focus and Tab cycles within the card", async ({ page }) => {
    await startWelcome(page)
    await expect(button(card(page), "Next")).toBeFocused()
    for (const name of ["Skip tour", "Skip", "Next", "Skip tour"]) {
      await page.keyboard.press("Tab")
      await expect(button(card(page), name)).toBeFocused()
    }
  })

  test("the spotlight blocks clicks on Add Instance", async ({ page }) => {
    await startWelcome(page)
    await page.getByRole("button", { name: "Add Instance", exact: true }).click({ force: true })
    await expect(page.getByPlaceholder("e.g. My Modded World")).toBeHidden()
    await expect(card(page)).toBeVisible()
  })

  test("an empty server list leaves four welcome steps", async ({ page }) => {
    await page.route("**/api/instances", (route) => route.fulfill({ json: [] }))
    await startWelcome(page)
    await completeSteps(page, ["Add a server", "Your servers", "Settings", "Help"])
  })

  test("replaying from General closes Settings and starts the welcome tour without saving", async ({ page }) => {
    const puts = await mockTours(page, release, release, ["welcome"])
    await Promise.all([waitForTourRead(page), page.goto("/")])
    await page.getByRole("button", { name: "Settings", exact: true }).click()
    await expect(settingsHeading(page)).toBeVisible()
    await page.getByRole("button", { name: "Replay Walkthrough" }).click()
    await expect(settingsHeading(page)).toBeHidden()
    await expect(card(page).getByRole("heading", { name: "Add a server" })).toBeVisible()
    await expect(card(page).getByText("1 of 6")).toBeVisible()
    expect(puts).toEqual([])
  })

  test("walking through in Console view highlights the server navigation list", async ({ page }) => {
    await page.route("**/api/settings", (route) => route.fulfill({ json: { theme: "Dark", layout: "console", defaultWhitelistUsers: [] } }))
    await startWelcome(page)
    await button(card(page), "Next").click()
    await expect(card(page).getByRole("heading", { name: "Your servers", exact: true })).toBeVisible()
    await button(card(page), "Next").click()
    await expect(card(page).getByRole("heading", { name: "Start and stop", exact: true })).toBeVisible()
    const serversNav = page.getByRole("navigation", { name: "Servers" })
    await expect(serversNav).toBeVisible()
    await button(card(page), "Back").click()
    await expect(card(page).getByRole("heading", { name: "Your servers", exact: true })).toBeVisible()
    await expectHighlighted(page, serversNav)
    await button(card(page), "Next").click()
    for (const title of welcomeSteps.slice(2)) {
      await expect(card(page).getByRole("heading", { name: title, exact: true })).toBeVisible()
      await button(card(page), title === welcomeSteps[welcomeSteps.length - 1] ? "Done" : "Next").click()
    }
    await expect(tour(page)).toHaveCount(0)
  })

  test("accepting the upgrade tour highlights Settings and then Replay Walkthrough", async ({ page }) => {
    const puts = await mockTours(page, "v0.5.0")
    await page.goto("/")
    await expect(offer(page).getByRole("heading", { name: "What's new in v0.6.0" })).toBeVisible()
    await button(offer(page), "Take a quick tour").click()
    await expect.poll(() => puts).toEqual([updateSave])
    await expect(card(page).getByRole("heading", { name: "Dashboard walkthrough" })).toBeVisible()
    await expectHighlighted(page, page.getByRole("button", { name: "Settings", exact: true }))
    await button(card(page), "Next").click()
    await expect(card(page).getByRole("heading", { name: "Replay it any time" })).toBeVisible()
    await expectHighlighted(page, page.getByRole("button", { name: "Replay Walkthrough" }))
    await button(card(page), "Done").click()
    await expect(tour(page)).toHaveCount(0)
  })

  test("dismissing an upgrade records the tour without starting it", async ({ page }) => {
    const puts = await mockTours(page, "v0.5.0")
    await page.goto("/")
    await button(offer(page), "Dismiss").click()
    await expect.poll(() => puts).toEqual([updateSave])
    await expect(offer(page)).toBeHidden()
    await expect(tour(page)).toBeHidden()
  })

  test("a new install on the update release gets only the welcome offer", async ({ page }) => {
    await mockTours(page)
    await page.goto("/")
    await expect(offer(page).getByRole("heading", { name: "Welcome to Isopod" })).toBeVisible()
    await expect(page.getByRole("heading", { name: "What's new in v0.6.0" })).toBeHidden()
  })

  test("an unchanged version neither offers a tour nor writes progress", async ({ page }) => {
    let puts = 0
    page.on("request", (r) => {
      if (r.url().endsWith("/api/tours") && r.method() === "PUT") puts++
    })
    await Promise.all([waitForTourRead(page), page.goto("/")])
    await page.waitForTimeout(1000)
    await expect(offer(page)).toBeHidden()
    expect(puts).toBe(0)
  })

  test("an upgrade without a tour saves only the running version", async ({ page }) => {
    const puts = await mockTours(page, release, "v0.6.1")
    await page.goto("/")
    await expect.poll(() => puts).toEqual([{ last_version: "v0.6.1" }])
    await expect(offer(page)).toBeHidden()
  })

  test("the light theme renders a white tour card", async ({ page }) => {
    await page.route("**/api/settings", (route) => route.fulfill({ json: { theme: "Light", defaultWhitelistUsers: [] } }))
    await startWelcome(page)
    await expect(page.locator("html")).toHaveAttribute("data-theme", "light")
    await expect(card(page)).toHaveCSS("background-color", "rgb(255, 255, 255)")
  })

  test("the tour card fits a narrow viewport", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 800 })
    await startWelcome(page)
    const box = await card(page).boundingBox()
    expect(box).toBeTruthy()
    expect(box!.x).toBeGreaterThanOrEqual(0)
    expect(box!.x + box!.width).toBeLessThanOrEqual(390)
  })

  test("a tour service failure leaves the dashboard usable", async ({ page, errors }) => {
    errors.expect(/500/)
    await page.route("**/api/tours", (route) => route.fulfill({ status: 500, json: { detail: "Unavailable" } }))
    const [read] = await Promise.all([waitForTourRead(page), page.goto("/")])
    expect(read.status()).toBe(500)
    const alpha = page.getByRole("main").getByText(MOCK_INSTANCES[0].name, { exact: true })
    await expect(alpha).toBeVisible()
    await alpha.click()
    await expect(page.locator('[data-tour="server-edit"]')).toBeVisible()
    await expect(offer(page)).toBeHidden()
  })
})
