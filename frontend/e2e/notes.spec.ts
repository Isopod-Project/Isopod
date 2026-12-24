import { type Page } from "@playwright/test"
import { test, expect, MOCK_INSTANCES } from "./fixtures"

// Notes in the Edit window (#53)

/** Like the backend: keeps the notes, and refuses to overwrite newer ones. */
async function mockNotes(page: Page, text = "") {
  // hold: a request waits for it before it's answered
  const server = { text, revision: text ? 1 : 0, saves: 0, broken: false, status: 500, hold: undefined as Promise<void> | undefined }
  await page.route("**/api/instances", (route) => route.fulfill({ json: MOCK_INSTANCES.map((i) => ({ ...i, has_compose: true })) }))
  await page.route("**/api/instances/*/notes", async (route) => {
    const { broken, hold } = server
    await hold
    if (broken) return route.fulfill({ status: server.status, json: { detail: "Couldn't save notes.md in the server's folder." } })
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
    "[![badge](https://example.com/badge)](https://example.com/docs)", "", "[site](https://example.com) [bad](javascript:alert(1)) ![map](https://example.com/map.png)", "",
    "<img src=x onerror=alert(1)><script>alert(1)</script>",
  ].join("\n"))
  const outside: string[] = []
  page.on("request", (r) => { if (new URL(r.url()).hostname !== "localhost" || r.url().endsWith("/x")) outside.push(r.url()) })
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
  await expect(preview.getByRole("link", { name: "badge" })).toHaveAttribute("href", "https://example.com/docs")
  await expect(preview.getByRole("link")).toHaveCount(3)
  await expect(preview.getByText("bad", { exact: true })).toBeVisible()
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

/** Until `release` is called, the notes' requests wait. */
function hold(server: Awaited<ReturnType<typeof mockNotes>>) {
  let release = () => {}
  server.hold = new Promise<void>((resolve) => { release = resolve })
  return () => { server.hold = undefined; release() }
}

test("nothing can be typed while the other notes are loading", async ({ page, errors }) => {
  errors.expect(/409/)
  const server = await mockNotes(page, "old")
  await start(page)
  await page.getByRole("button", { name: "Write" }).click()
  Object.assign(server, { text: "theirs", revision: 5 })
  await box(page).fill("mine")
  const load = page.getByRole("button", { name: "Load the others" })
  await expect(load).toBeVisible()
  const release = hold(server)
  await load.click()
  await expect(load).toBeDisabled()
  await expect(page.getByRole("button", { name: "Keep mine" })).toBeDisabled()
  await expect(box(page)).not.toBeEditable()
  release()
  await expect(box(page)).toHaveValue("theirs")
  await expect(box(page)).toBeEditable()
})

test("a change that's undone while it's being saved is still followed up", async ({ page, errors }) => {
  errors.expect(/500/)
  const server = await mockNotes(page, "A")
  await start(page)
  await page.getByRole("button", { name: "Write" }).click()
  const release = hold(server)
  const sent = page.waitForRequest((r) => r.method() === "PUT")
  await box(page).fill("B")
  await sent
  await box(page).fill("A")
  server.broken = true
  await page.keyboard.press("Escape")
  release()
  // B arrived, and A couldn't be saved after it
  await expect(page.getByText("Your last changes to the notes aren't saved.")).toBeVisible()
  expect(server.text).toBe("B")
})

test("closing and opening the tab while it loads asks once", async ({ page }) => {
  const server = await mockNotes(page, "hello")
  let loads = 0
  page.on("request", (r) => { if (r.url().endsWith("/notes")) loads++ })
  const release = hold(server)
  await start(page)
  await expect(page.getByText("Loading notes…")).toBeVisible()
  await page.getByRole("dialog").getByRole("button", { name: "Backups", exact: true }).click()
  await page.getByRole("dialog").getByRole("button", { name: "Notes", exact: true }).click()
  await expect(page.getByText("Loading notes…")).toBeVisible()
  release()
  await expect(page.getByTestId("notes-preview")).toHaveText("hello")
  expect(loads).toBe(1)
})

/** Types something, fails to save it, and closes the window. */
async function leaveUnsaved(page: Page, server: Awaited<ReturnType<typeof mockNotes>>) {
  await start(page)
  await expect(box(page)).toBeVisible()
  server.broken = true
  await box(page).fill("draft")
  await expect(page.getByText("Not saved:")).toBeVisible()
  await page.keyboard.press("Escape")
  await page.getByRole("button", { name: "OK" }).click()
  server.broken = false
}

test("unsaved notes go along when the server is renamed", async ({ page, errors }) => {
  errors.expect(/500/)
  const server = await mockNotes(page)
  await leaveUnsaved(page, server)
  await page.route("**/api/instances/alpha/rename", (route) => route.fulfill({ json: { id: "gamma" } }))
  await page.route("**/api/instances", (route) => route.fulfill({ json: [{ ...MOCK_INSTANCES[0], id: "gamma", name: "Gamma", has_compose: true }] }))
  const saved = page.waitForRequest((r) => r.method() === "PUT" && r.url().endsWith("/api/instances/gamma/notes"))
  await page.getByRole("main").getByText("Alpha Server").click({ button: "right" })
  await page.getByRole("menuitem", { name: "Rename" }).click()
  await page.locator("#dialog-input").fill("Gamma")
  await page.keyboard.press("Enter")
  expect((await saved).postDataJSON().text).toBe("draft")
})

test("unsaved notes of a deleted server aren't given to a new one with its ID", async ({ page, errors }) => {
  errors.expect(/500/)
  const server = await mockNotes(page)
  await leaveUnsaved(page, server)
  await page.route("**/api/instances/alpha", (route) => route.fulfill({ json: { message: "Deleted" } }))
  await page.getByRole("complementary").getByRole("button", { name: "Delete", exact: true }).click()
  await page.getByRole("alertdialog").or(page.getByRole("dialog")).getByRole("button", { name: /Delete/ }).last().click()
  await expect(page.getByRole("dialog")).toHaveCount(0)
  // The list still has a server with that ID
  await page.getByRole("main").getByText("Alpha Server").click()
  await openNotes(page)
  await expect(page.getByText("Saves by itself")).toBeVisible()
  await expect(box(page)).toHaveValue("")
  expect(server.saves).toBe(0)
})

test("after logging in again, the dashboard says which notes aren't saved", async ({ page, errors }) => {
  errors.expect(/401/)
  const server = await mockNotes(page, "old")
  await page.route("**/api/auth/login", (route) => route.fulfill({ json: { username: "admin" } }))
  await start(page)
  await page.getByRole("button", { name: "Write" }).click()
  Object.assign(server, { broken: true, status: 401 })
  await box(page).fill("draft")
  await page.getByLabel("Username").fill("admin")
  server.broken = false
  await page.getByLabel("Password", { exact: true }).fill("correct horse battery")
  await page.keyboard.press("Enter")
  await expect(page.getByText("Your last changes to the notes of alpha aren't saved.")).toBeVisible()
  await page.getByRole("button", { name: "OK" }).click()
  await page.getByRole("main").getByText("Alpha Server").click()
  await openNotes(page)
  await expect(box(page)).toHaveValue("draft")
  await expect(page.getByText("Saved", { exact: true })).toBeVisible()
  expect(server.text).toBe("draft")
})

test("the next user doesn't get someone else's unsaved notes", async ({ page, errors }) => {
  errors.expect(/401/)
  const server = await mockNotes(page, "old")
  let username = "admin"
  await page.route("**/api/auth/status", (route) => route.fulfill({ json: { setup_required: false, authenticated: true, username, role: "admin", access: {} } }))
  await page.route("**/api/auth/login", (route) => route.fulfill({ json: { username } }))
  const logIn = async () => {
    await page.getByLabel("Username").fill(username)
    await page.getByLabel("Password", { exact: true }).fill("correct horse battery")
    await page.keyboard.press("Enter")
  }
  await start(page)
  await page.getByRole("button", { name: "Write" }).click()
  Object.assign(server, { broken: true, status: 401 })
  await box(page).fill("draft")
  await page.getByLabel("Username").waitFor()
  server.broken = false
  username = "kim"
  await logIn()
  await page.getByRole("main").getByText("Alpha Server").click()
  await openNotes(page)
  await expect(page.getByTestId("notes-preview")).toContainText("old")
  await expect(page.getByText("aren't saved")).toHaveCount(0)
  expect(server.text).toBe("old")
  // Whoever wrote them still has them
  await page.getByRole("dialog").getByTitle("Close").click()
  await page.getByRole("button", { name: "Settings", exact: true }).click()
  await page.getByTestId("settings-tabs").getByRole("button", { name: "Account" }).click()
  await page.getByRole("button", { name: "Log out", exact: true }).click()
  username = "admin"
  await logIn()
  await expect(page.getByText("Your last changes to the notes of alpha aren't saved.")).toBeVisible()
})

test("a wide table scrolls by itself on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 })
  await mockNotes(page, "| Date | Changed by whom | Modification | Description | Reference |\n|-|-|-|-|-|\n| 2026-12-20 | Administrator | Lithium | Performance | Changelog |")
  await start(page)
  const table = page.getByRole("group", { name: "Table" })
  await expect(table).toBeVisible()
  expect(await table.evaluate((e) => e.scrollWidth > e.clientWidth)).toBe(true)
  expect(await page.getByTestId("notes-preview").evaluate((e) => e.scrollWidth <= e.clientWidth)).toBe(true)
})
