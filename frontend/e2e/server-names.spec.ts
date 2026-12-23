import { test, expect, MOCK_INSTANCES } from "./fixtures"

// Names are shown exactly as typed, and never as HTML (#332)
const NAME = `McDonald's SMP (1.21) <img src=x onerror="document.title='oops'"> & Co`

test("a name is shown as typed on the tile, in the side panel and in every dialog", async ({ page }) => {
  await page.route("**/api/instances", (route) => route.fulfill({ json: [{ ...MOCK_INSTANCES[0], id: "mcdonald-s-smp", name: NAME, has_compose: true }] }))
  await page.route("**/api/trash", (route) => route.fulfill({ json: { days: 7, servers: [
    { token: "a".repeat(16), id: "mcdonald-s-smp", name: NAME, deleted_at: 0, removed_at: Date.now(), backups: 0, size: 1, error: null, restorable: true }] } }))
  await page.goto("/")
  const main = page.getByRole("main")
  const aside = page.locator("aside")
  await main.getByText(NAME, { exact: true }).click()
  await expect(aside.getByText(NAME, { exact: true })).toBeVisible()

  await main.getByText(NAME, { exact: true }).click({ button: "right" })
  await page.getByRole("menuitem", { name: "Rename" }).click()
  await expect(page.locator(`input[value*="McDonald"]`)).toHaveValue(NAME)
  await page.keyboard.press("Escape")

  await aside.getByRole("button", { name: "Edit" }).click()
  await expect(page.getByRole("heading", { name: `Editing: ${NAME}` })).toBeVisible()
  await page.keyboard.press("Escape")
  for (const action of ["Delete", "Export"]) {
    await aside.getByRole("button", { name: action }).click()
    await expect(page.getByText(NAME).last()).toBeVisible()
    await expect(page.getByText(NAME)).toHaveCount(3)
    await page.keyboard.press("Escape")
    await expect(page.getByText(NAME)).toHaveCount(2)
  }

  await page.getByRole("button", { name: /^Settings$/ }).click()
  await page.getByRole("button", { name: "Deleted Servers" }).click()
  await expect(page.getByRole("listitem").getByText(NAME, { exact: true })).toBeVisible()
  await expect(page.locator("img[src=x]")).toHaveCount(0)
  await expect(page).not.toHaveTitle("oops")
})
