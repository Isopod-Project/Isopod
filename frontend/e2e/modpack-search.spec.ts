import { test, expect } from "./fixtures"

// Only the answer to the latest search counts, also if an earlier one is slower (#411)
const hit = (name: string, provider: string) => ({ id: name, name, summary: "", author: "a", downloads: 1, provider })

test("a slow answer to an earlier search changes nothing", async ({ page, errors }) => {
  errors.expect(/status of 502/)
  // Each search waits until the test answers it
  const waiting: Record<string, (status: number, body: unknown) => Promise<void>> = {}
  await page.route("**/api/mods/search/*?*", (route) => {
    const url = new URL(route.request().url())
    waiting[`${url.pathname.split("/").pop()} ${url.searchParams.get("q")}`] = (status, body) => route.fulfill({ status, json: body })
  })
  const answer = async (search: string, status: number, body: unknown) => {
    await expect.poll(() => Object.keys(waiting)).toContain(search)
    const done = page.waitForResponse((res) => res.url().includes(`${search.split(" ")[0]}?q=${search.split(" ")[1]}&`))
    await waiting[search](status, body)
    await (await done).finished()
  }
  const pack = (name: string) => page.getByRole("button", { name, exact: true })
  const loading = page.getByText("Fetching modpacks...")

  await page.goto("/")
  await page.getByRole("button", { name: /Add Instance/ }).click()
  await page.getByRole("button", { name: "Modrinth", exact: true }).click()
  const search = page.getByRole("textbox", { name: "Search modpacks" })
  await search.fill("sky")
  await search.press("Enter")

  // An earlier one ends while the latest still loads
  await answer("modrinth ", 502, { detail: "Too slow" })
  await page.evaluate(() => new Promise(requestAnimationFrame))
  await expect(loading).toBeVisible()
  await expect(page.getByRole("alert")).toHaveCount(0)
  await answer("modrinth sky", 200, [hit("Sky Pack", "modrinth")])
  await expect(pack("Sky Pack")).toBeVisible()
  await expect(loading).toHaveCount(0)

  // And after the latest, from another service
  await search.fill("late")
  await search.press("Enter")
  await page.getByRole("button", { name: "Technic", exact: true }).click()
  await answer("technic ", 200, [hit("Tekkit 2", "technic")])
  await expect(pack("Tekkit 2")).toBeVisible()
  await answer("modrinth late", 200, [hit("Late Pack", "modrinth")])
  await page.evaluate(() => new Promise(requestAnimationFrame))
  await expect(pack("Tekkit 2")).toBeVisible()
  await expect(pack("Late Pack")).toHaveCount(0)
})
