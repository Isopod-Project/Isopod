import { type Page } from "@playwright/test"
import { test, expect, MOCK_INSTANCES } from "./fixtures"

// Notes in the Edit window (#53)

/** Like the backend: keeps the notes, and refuses to overwrite newer ones. */
async function mockNotes(page: Page, text = "") {
  const server = { text, revision: text ? 1 : 0, saves: 0, broken: false }
  await page.route("**/api/instances", (route) => route.fulfill({ json: MOCK_INSTANCES.map((i) => ({ ...i, has_compose: true })) }))
  await page.route("**/api/instances/alpha/notes", async (route) => {
    if (server.broken) return route.fulfill({ status: 500, json: { detail: "Couldn't save notes.md in the server's folder." } })
    if (route.request().method() === "GET") return route.fulfill({ json: { text: server.text, revision: String(server.revision) } })
    const sent = route.request().postDataJSON()
    if (sent.revision !== String(server.revision)) return route.fulfill({ status: 409, json: { detail: "These notes were changed somewhere else." } })
    server.text = sent.text
    server.saves++
    return route.fulfill({ json: { revision: String(++server.revision) } })
  })
  return server
}

async function openNotes(page: Page) {
  await page.getByRole("complementary").getByRole("button", { name: "Edit", exact: true }).click()
  await page.getByRole("dialog").getByRole("button", { name: "Notes", exact: true }).click()
}

async function start(page: Page) {
  await page.goto("/")
  await page.getByRole("main").getByText("Alpha Server").click()
  await openNotes(page)
}

const box = (page: Page) => page.getByRole("textbox", { name: "Notes" })

test("notes save by themselves and are there again", async ({ page }) => {
  const server = await mockNotes(page)
  await start(page)
  await expect(page.getByText("Saves by itself")).toBeVisible()
  await box(page).fill("# Plans")
  await expect(page.getByText("Saving…")).toBeVisible()
  await expect(page.getByText("Saved", { exact: true })).toBeVisible()
  expect(server.text).toBe("# Plans")

  // Closing right after typing saves the rest, without a question
  await box(page).press("End")
  await box(page).pressSequentially(" for May")
  await page.keyboard.press("Escape")
  await expect(page.getByRole("dialog")).toHaveCount(0)
  await expect.poll(() => server.text).toBe("# Plans for May")

  await openNotes(page)
  await expect(page.getByTestId("notes-preview").getByRole("heading", { name: "Plans for May" })).toBeVisible()
})

test("a template fills empty notes", async ({ page }) => {
  const server = await mockNotes(page)
  await start(page)
  await page.getByRole("button", { name: "Setup checklist" }).click()
  await expect(box(page)).toBeFocused()
  await expect(page.getByRole("button", { name: "Setup checklist" })).toHaveCount(0)
  await expect.poll(() => server.text).toContain("- [ ] Forward the port")
  await page.getByRole("button", { name: "Preview" }).click()
  await expect(page.getByTestId("notes-preview").getByRole("checkbox")).toHaveCount(4)
})

test("the preview shows Markdown, and HTML as text", async ({ page, errors }) => {
  await mockNotes(page, [
    "# Title", "**bold** `code` ~~gone~~", "- one", "  - inner", "- [x] done", "", "1. first", "", "```", "a <b>", "```", "",
    "| Mod | Version |", "| --- | --- |", "| Create | 6 |", "",
    "[site](https://example.com) [bad](javascript:alert(1)) ![map](https://example.com/map.png)", "",
    "<img src=x onerror=alert(1)><script>alert(1)</script>",
  ].join("\n"))
  const outside: string[] = []
  page.on("request", (r) => { if (r.url().includes("example.com") || r.url().endsWith("/x")) outside.push(r.url()) })
  page.on("dialog", (d) => { errors.problems.push(`dialog: ${d.message()}`); return d.dismiss() })
  await start(page)
  const preview = page.getByTestId("notes-preview")
  await expect(preview.getByRole("heading", { name: "Title" })).toBeVisible()
  await expect(preview.locator("strong")).toHaveText("bold")
  await expect(preview.locator("ul ul li")).toHaveText("inner")
  await expect(preview.getByRole("checkbox")).toBeChecked()
  await expect(preview.locator("ol li")).toHaveText("first")
  await expect(preview.locator("pre")).toHaveText("a <b>")
  await expect(preview.getByRole("cell", { name: "Create" })).toBeVisible()
  await expect(preview.getByRole("link", { name: "site" })).toHaveAttribute("rel", "noopener noreferrer")
  await expect(preview.getByRole("link", { name: "map" })).toHaveAttribute("href", "https://example.com/map.png")
  await expect(preview.getByRole("link")).toHaveCount(2)
  await expect(preview.getByText("bad")).toBeVisible()
  await expect(preview.locator("img, script")).toHaveCount(0)
  await expect(preview).toContainText("<img src=x onerror=alert(1)>")
  expect(outside).toEqual([])
})

for (const [button, kept] of [["Keep mine", "mine"], ["Load the others", "theirs"]] as const) {
  test(`notes changed in another window: ${button}`, async ({ page, errors }) => {
    errors.expect(/409/)
    const server = await mockNotes(page, "old")
    await start(page)
    await page.getByRole("button", { name: "Write" }).click()
    server.text = "theirs"
    server.revision++
    await box(page).fill("mine")
    await expect(page.getByRole("alert")).toContainText("changed somewhere else")
    expect(server.text).toBe("theirs")
    await page.getByRole("button", { name: button }).click()
    await expect(page.getByRole("alert")).toHaveCount(0)
    await expect(box(page)).toHaveValue(kept)
    await expect.poll(() => server.text).toBe(kept)
    // And saving goes on
    await box(page).fill("next")
    await expect.poll(() => server.text).toBe("next")
  })
}

test("notes that can't be saved aren't lost", async ({ page, errors }) => {
  errors.expect(/500/)
  const server = await mockNotes(page, "old")
  await start(page)
  await page.getByRole("button", { name: "Write" }).click()
  server.broken = true
  await box(page).fill("important")
  await expect(page.getByText("Not saved: Couldn't save notes.md")).toBeVisible()
  await page.keyboard.press("Escape")
  await expect(page.getByText("Your last changes to the notes aren't saved.")).toBeVisible()
  await page.getByRole("button", { name: "OK" }).click()

  await openNotes(page)
  await expect(box(page)).toHaveValue("important")
  server.broken = false
  await page.getByRole("button", { name: "Try again" }).click()
  await expect(page.getByText("Saved", { exact: true })).toBeVisible()
  expect(server.text).toBe("important")
})

test("notes that can't be loaded can be tried again", async ({ page, errors }) => {
  errors.expect(/500/)
  const server = await mockNotes(page, "hello")
  server.broken = true
  await start(page)
  await expect(page.getByRole("alert")).toContainText("Couldn't load the notes")
  await expect(box(page)).toHaveCount(0)
  server.broken = false
  await page.getByRole("button", { name: "Try again" }).click()
  await expect(page.getByTestId("notes-preview")).toHaveText("hello")
})
