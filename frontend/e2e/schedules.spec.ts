import type { Page } from "@playwright/test"
import { test, expect } from "./fixtures"

// The Schedules tab in the Edit window (#63)

test.use({ timezoneId: "America/New_York", locale: "en-US" })

const NEXT = Date.UTC(2026, 11, 25, 9) / 1000
const NIGHTLY = {
  id: "a".repeat(32), name: "Nightly", action: "restart", command: "", cron: "0 4 * * *", timezone: "America/New_York",
  every: null, unit: null, enabled: true, next_at: NEXT, last: null,
}
const SAVE_ALL = {
  id: "b".repeat(32), name: "", action: "command", command: "save-all", cron: null, timezone: null,
  every: 30, unit: "minutes", enabled: true, next_at: NEXT, last: { time: NEXT - 60, result: "failed", text: "Done on 1 of 2 servers. Beta: The server didn't take the command." },
}

// Some tests have Isopod refuse something
test.beforeEach(({ errors }) => errors.expect(/status of 400/))

type Saved = Record<string, unknown> & { id: string }

/** Like the backend, for the server and for all servers. */
async function mockSchedules(page: Page, lists: { server: Saved[]; all: Saved[] } = { server: [], all: [] }) {
  const server = { ...lists, refuse: "", hold: undefined as Promise<void> | undefined, sent: [] as { method: string; path: string; body: Record<string, unknown> | null }[] }
  await page.route(/\/api\/(instances\/alpha\/)?schedules(\/[a-z0-9]+)?$/, async (route) => {
    const { pathname } = new URL(route.request().url())
    const method = route.request().method()
    if (pathname.endsWith("/preview")) {
      const { cron } = route.request().postDataJSON()
      return cron === "nope" ? route.fulfill({ status: 400, json: { detail: "A cron expression has five parts." } }) : route.fulfill({ json: { next: [NEXT, NEXT + 86400] } })
    }
    if (method === "GET") return route.fulfill({ json: { server: server.server, all: server.all } })
    const body = route.request().postDataJSON()
    server.sent.push({ method, path: pathname, body })
    await server.hold
    if (server.refuse) return route.fulfill({ status: 400, json: { detail: server.refuse } })
    const scope = pathname.includes("/instances/") ? "server" : "all"
    const id = pathname.split("schedules/")[1]
    if (method === "POST") server[scope] = [...server[scope], { ...NIGHTLY, ...body, id: "c".repeat(32) }]
    else if (method === "PUT") server[scope] = server[scope].map((s) => (s.id === id ? { ...s, ...body } : s))
    else server[scope] = server[scope].filter((s) => s.id !== id)
    return route.fulfill({ json: {} })
  })
  await page.goto("/")
  await page.getByText("Alpha Server").first().click()
  await page.getByRole("button", { name: "Edit" }).first().click()
  await page.getByRole("button", { name: "Schedules", exact: true }).click()
  return server
}

test("a nightly restart is added", async ({ page }) => {
  const server = await mockSchedules(page)
  await expect(page.getByText("No schedules yet.")).toBeVisible()
  await page.getByRole("button", { name: "New Schedule" }).click()
  await expect(page.getByText("Next: Fri, Dec 25, 4:00 AM")).toBeVisible()
  await page.getByLabel("Time", { exact: true }).fill("05:30")
  for (const day of ["Saturday", "Sunday"]) await page.getByRole("button", { name: day }).click()
  await page.getByLabel("Name (optional)").fill("Weekday restart")
  await page.getByRole("button", { name: "Add Schedule" }).click()
  await expect(page.getByText("Monday to Friday at 5:30 AM")).toBeVisible()
  await expect(page.getByRole("form")).toHaveCount(0)
  expect(server.sent).toEqual([{ method: "POST", path: "/api/instances/alpha/schedules", body: {
    name: "Weekday restart", action: "restart", command: "", enabled: true, cron: "30 5 * * 1,2,3,4,5", timezone: "America/New_York", every: null, unit: null,
  } }])
})

test("a command for all servers every so often", async ({ page }) => {
  const server = await mockSchedules(page)
  await page.getByRole("button", { name: "New Schedule" }).click()
  await page.getByLabel("Action", { exact: true }).selectOption("Run a console command")
  await page.getByLabel("For", { exact: true }).selectOption("All servers")
  await page.getByLabel("When").selectOption("Every so often")
  await page.getByLabel("How many").fill("15")
  await page.getByLabel("Unit").selectOption("minutes")
  await page.getByRole("button", { name: "Add Schedule" }).click()
  await expect(page.getByRole("alert")).toHaveText("Type the command to run.")
  expect(server.sent).toEqual([])
  await page.getByLabel("Command", { exact: true }).fill("save-all")
  await page.getByRole("button", { name: "Add Schedule" }).click()
  await expect(page.getByRole("region", { name: "All servers" }).getByText("save-all")).toBeVisible()
  expect(server.sent[0]).toMatchObject({ path: "/api/schedules", body: { action: "command", command: "save-all", every: 15, unit: "minutes", cron: null } })
})

test("mistakes are shown, and what was typed stays", async ({ page }) => {
  const server = await mockSchedules(page)
  await page.getByRole("button", { name: "New Schedule" }).click()
  await page.getByLabel("When").selectOption("Cron expression")
  await page.getByLabel("Cron expression").fill("nope")
  await expect(page.getByText("A cron expression has five parts.")).toBeVisible()
  server.refuse = "A cron expression has five parts."
  await page.getByRole("button", { name: "Add Schedule" }).click()
  await expect(page.getByRole("alert")).toHaveText("A cron expression has five parts.")
  await expect(page.getByLabel("Cron expression")).toHaveValue("nope")
  await expect(page.getByText("A cron expression has five parts.")).toHaveCount(1)
  await page.getByRole("button", { name: "Cancel" }).click()
  await expect(page.getByText("No schedules yet.")).toBeVisible()
})
test("schedules are listed, turned off, changed and deleted", async ({ page }) => {
  const server = await mockSchedules(page, { server: [NIGHTLY], all: [SAVE_ALL] })
  const own = page.getByRole("region", { name: "This server" })
  const shared = page.getByRole("region", { name: "All servers" })
  await expect(own.getByText("Every day at 4:00 AM · Restart the server")).toBeVisible()
  await expect(shared.getByText("Every 30 minutes")).toBeVisible()
  await expect(shared.getByText(/^Failed .*Beta: The server didn't take the command\.$/)).toBeVisible()

  await own.getByRole("switch").click()
  await expect(own.getByText("Off", { exact: true })).toBeVisible()
  expect(server.sent[0]).toMatchObject({ method: "PUT", body: { enabled: false, cron: "0 4 * * *", name: "Nightly" } })

  // Changing it leaves it off
  await own.getByRole("button", { name: "Edit Nightly" }).click()
  await expect(page.getByLabel("Time", { exact: true })).toHaveValue("04:00")
  await expect(page.getByLabel("For", { exact: true })).toBeDisabled()
  await page.getByLabel("Action", { exact: true }).selectOption("Stop the server")
  await page.getByRole("button", { name: "Save Schedule" }).click()
  await expect(own.getByText("Every day at 4:00 AM · Stop the server")).toBeVisible()
  expect(server.sent[1]).toMatchObject({ method: "PUT", body: { enabled: false, action: "stop" } })

  await shared.getByRole("button", { name: "Delete save-all" }).click()
  await expect(page.getByRole("alertdialog")).toContainText("It's for all servers.")
  await page.getByRole("alertdialog").getByRole("button", { name: "Delete" }).click()
  await expect(shared.getByText("save-all")).toHaveCount(0)
  expect(server.sent[2]).toMatchObject({ method: "DELETE", path: `/api/schedules/${SAVE_ALL.id}` })
})

test("a schedule in another time zone says so and keeps it", async ({ page }) => {
  const server = await mockSchedules(page, { server: [{ ...NIGHTLY, timezone: "Asia/Calcutta" }], all: [] })
  await expect(page.getByText("Every day at 4:00 AM (Asia/Calcutta)")).toBeVisible()
  await page.getByRole("button", { name: "Edit Nightly" }).click()
  await expect(page.getByLabel("Time zone")).toHaveValue("Asia/Calcutta")
  await page.getByRole("button", { name: "Save Schedule" }).click()
  await expect(page.getByRole("form")).toHaveCount(0)
  expect(server.sent[0].body).toMatchObject({ timezone: "Asia/Calcutta" })
})

test("a failed change is reported and the list stays as it was", async ({ page }) => {
  const server = await mockSchedules(page, { server: [NIGHTLY], all: [] })
  server.refuse = "The disk is full."
  await page.getByRole("switch", { name: "Nightly" }).click()
  await expect(page.getByRole("alertdialog")).toContainText("The disk is full.")
  await page.getByRole("alertdialog").getByRole("button").first().click()
  await expect(page.getByRole("switch", { name: "Nightly" })).toBeChecked()
})

test("another form can't open until the first is saved", async ({ page }) => {
  const server = await mockSchedules(page, { server: [NIGHTLY], all: [SAVE_ALL] })
  let answer = () => {}
  server.hold = new Promise((resolve) => { answer = resolve })
  await page.getByRole("button", { name: "Edit Nightly" }).click()
  await page.getByRole("button", { name: "Save Schedule" }).click()
  await expect(page.getByRole("button", { name: "Edit save-all" })).toBeDisabled()
  await expect(page.getByRole("button", { name: "Cancel" })).toBeDisabled()
  answer()
  await expect(page.getByRole("form")).toHaveCount(0)
  await expect(page.getByRole("button", { name: "Edit save-all" })).toBeEnabled()
})
