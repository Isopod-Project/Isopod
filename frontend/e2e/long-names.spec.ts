import { test, expect, MOCK_INSTANCES } from "./fixtures"
import type { Locator, Page } from "@playwright/test"

// Long names with no spaces must stay inside their boxes, with the
// close and action buttons still on screen (#115).
const LONG = "A".repeat(120)
const LONG_FILE = `${"B".repeat(120)}.properties`

async function openFiles(page: Page) {
  await page.route("**/api/instances", (route) => route.fulfill({ json: [{ ...MOCK_INSTANCES[0], name: LONG }] }))
  await page.route("**/api/instances/alpha/files?**", (route) =>
    route.fulfill({ json: { path: ".", items: [{ name: LONG_FILE, is_dir: false, size: 12, modified: 0, ext: ".properties" }] } }),
  )
  await page.route("**/api/instances/alpha/file/content?**", (route) => route.fulfill({ json: { content: "motd=Hi" } }))
  await page.goto("/")
  await page.getByRole("main").getByText(LONG, { exact: true }).click()
  await page.locator("aside").getByRole("button", { name: "Files", exact: true }).click()
}

// The element's box sits inside the box, and the text is clipped rather than spilling.
async function staysInside(element: Locator, box: Locator) {
  const inner = (await element.boundingBox())!
  const outer = (await box.boundingBox())!
  expect(inner.x).toBeGreaterThanOrEqual(outer.x - 1)
  expect(inner.x + inner.width).toBeLessThanOrEqual(outer.x + outer.width + 1)
}

for (const width of [1440, 900]) {
  test.describe(`long names at ${width}px`, () => {
    test.beforeEach(async ({ page }) => {
      await page.setViewportSize({ width, height: 900 })
      await openFiles(page)
    })

    test("the edit window header truncates the instance name and keeps Close visible", async ({ page }) => {
      const heading = page.getByRole("heading", { name: `Editing: ${LONG}` })
      await expect(heading).toBeVisible()
      await expect(heading).toHaveAttribute("title", `Editing: ${LONG}`)
      const header = heading.locator("xpath=ancestor::div[contains(@class,'justify-between')][1]")
      const close = header.getByTitle("Close", { exact: true })
      await expect(close).toBeInViewport()
      await staysInside(heading, header)
      await staysInside(close, header)
      await close.click()
      await expect(heading).toHaveCount(0)
    })

    test("the file viewer truncates the file name and keeps its buttons visible", async ({ page }) => {
      await page.locator("div.grid.grid-cols-12").filter({ has: page.getByText(LONG_FILE, { exact: true }) }).dblclick()
      await expect(page.getByText("motd=Hi")).toBeVisible()
      const name = page.getByTitle(LONG_FILE, { exact: true }).last()
      const download = page.getByTitle("Download file")
      const bar = download.locator("xpath=ancestor::div[contains(@class,'justify-between')][1]")
      await staysInside(name, bar)
      await staysInside(download, bar)
      await expect(download).toBeInViewport()
      await download.locator("xpath=following-sibling::button").click()
      await expect(page.getByText("motd=Hi")).toBeHidden()
    })
  })
}
