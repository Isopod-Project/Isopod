import { test, expect } from "./fixtures"
import type { Page } from "@playwright/test"

// Dashboard users and what they may do (#64). The backend enforces it; this checks what the dashboard shows and asks for.

type Granted = Record<string, string[]>
const OWNER = { id: "owner", username: "admin", owner: true, you: true, role: "admin", access: {}, invited: false, invite_expires: null, last_used: 1792756800 }
const KIM = { id: "00000000000000aa", username: "kim", owner: false, you: false, role: "operator", access: { alpha: ["control"] } as Granted, invited: false, invite_expires: null, last_used: null }
const FORBIDDEN = /403 \(Forbidden\)/

/** Logs in as someone who isn't an admin, and collects what they ask Isopod for. */
async function as(page: Page, role: string, access: Granted, layout = "instance") {
  const asked: string[] = []
  page.on("request", (r) => { const url = new URL(r.url()); if (url.pathname.startsWith("/api/")) asked.push(`${r.method()} ${url.pathname}${url.search}`) })
  await page.route("**/api/auth/status", (route) => route.fulfill({ json: { setup_required: false, authenticated: true, username: "kim", role, access } }))
  // Statuses are only asked for with a Compose file
  await page.route("**/api/instances", (route) => route.fulfill({ json: ["alpha", "beta"].filter((id) => access["*"] || access[id]).map((id) => (
    { id, name: id === "alpha" ? "Alpha Server" : "Beta Server", path: "", has_compose: true, status: "Valid", group: "Friends" })) }))
  // What Isopod leaves of the settings for them
  await page.route("**/api/settings", (route) => route.fulfill({ json: { theme: "Dark", language: "English", autoRefresh: false, showSnapshots: false, layout, bedrockAddress: "", lanAddress: "" } }))
  await page.route("**/api/resources", (route) => route.fulfill({ json: { instances: {} } }))
  await page.route("**/api/system/info", (route) => route.fulfill({ json: { version: "v9.9.9", is_docker: true } }))
  return asked
}
const running = (page: Page, more = {}) => page.route("**/api/instances/*/status", (route) => route.fulfill({
  json: { instance_id: "alpha", is_running: true, is_ready: true, containers: [{ state: "running" }], port: 25565, public_ip: "203.0.113.7", version: "1.21.1", type: "PAPER", ...more } }))
const panel = (page: Page) => page.locator("aside")

test.describe("What the dashboard shows", () => {
  test("a viewer sees servers and can't do anything with them", async ({ page }) => {
    await running(page, {
      crash: { state: "crashed", time: 1792756800, exit_code: 1, oom_killed: false }, pending_snapshot: { name: "a.zip", reason: "Before an update", created: 1 },
      modpack_update: { current: "1", latest: "2" },
    })
    await page.route("**/api/instances/*/players", (route) => route.fulfill({ json: { available: true, online: 1, max: 20, players: ["Steve"] } }))
    const asked = await as(page, "viewer", { "*": [] })
    await page.goto("/")
    await expect(panel(page).getByRole("heading", { name: "Alpha Server" })).toBeVisible()
    await expect(panel(page).getByText("Steve")).toBeVisible()
    await expect(panel(page).getByRole("group", { name: "Server addresses" })).toContainText("203.0.113.7")
    await expect(page.getByText("v9.9.9")).toBeVisible()
    for (const name of ["Add Instance", "All Files", "Ungroup", "Rename", "Edit", "Files", "Export", "Delete", "Start", "Stop", "Restart", "Force Kill", "View Crash Report", "Dismiss", "Restore previous state", "View Update"]) {
      await expect(page.getByRole("button", { name, exact: true }), name).toHaveCount(0)
    }
    await expect(page.getByRole("button", { name: /ctions for/ })).toHaveCount(0)
    await page.getByRole("main").getByText("Alpha Server").click({ button: "right" })
    await expect(page.getByRole("menu")).toHaveCount(0)
    await expect(page.getByRole("button", { name: "Change icon" })).toBeDisabled()
    // Nor does it ask for what it would be refused
    const needless = asked.filter((r) => !/^GET \/api\/(auth\/status|instances|groups|resources|settings|health|system\/info|meta\/versions|instances\/\w+\/(status|players|disk))(\?|$)/.test(r))
    expect(needless).toEqual([])
  })

  test("an operator gets the actions and tabs of each server", async ({ page }) => {
    await running(page)
    const asked = await as(page, "operator", { alpha: ["control", "console"], beta: ["files"] })
    await page.goto("/")
    await panel(page).getByRole("button", { name: "Stop", exact: true }).waitFor()
    await panel(page).getByRole("button", { name: "Edit", exact: true }).click()
    const window = page.getByRole("dialog", { name: "Editing: Alpha Server" })
    const tabs = window.locator(".modal-nav").getByRole("button")
    await expect(tabs).toHaveText(["Console", "Schedules", "User Management"])
    await expect(window.getByRole("button", { name: "Save Changes" })).toHaveCount(0)
    await window.getByTitle("Close").click()

    await page.getByRole("main").getByText("Beta Server").click()
    await expect(panel(page).getByRole("button", { name: "Stop", exact: true })).toHaveCount(0)
    await panel(page).getByRole("button", { name: "Edit", exact: true }).click()
    // Opens on what there is, in the only folder they get at
    await expect(page.getByRole("dialog", { name: "Editing: Beta Server" }).locator(".modal-nav").getByRole("button")).toHaveText(["Files"])
    await expect.poll(() => asked).toContain("GET /api/instances/beta/files?path=data")
    expect(asked.filter((r) => /\/config|\/mods|\/beta\/(console|users)|\/tours|check-updates|system\/disk/.test(r))).toEqual([])
  })

  test("the menu of a server and of several has only what's allowed", async ({ page }) => {
    await as(page, "operator", { alpha: ["control"], beta: ["control", "configure"] })
    await page.goto("/")
    await page.getByRole("button", { name: "Actions for Alpha Server", exact: true }).click()
    await expect(page.getByRole("menuitem")).toHaveText(["Select", "Start", "Restart", "Stop", "Force Kill"])
    await page.keyboard.press("Escape")
    await page.getByRole("button", { name: "Actions for Beta Server", exact: true }).click()
    await expect(page.getByRole("menuitem")).toHaveText(["Change Icon", "Select", "Start", "Restart", "Stop", "Force Kill", "Edit..."])
    await page.keyboard.press("Escape")
    await page.getByRole("main").getByText("Alpha Server").click({ modifiers: ["ControlOrMeta"] })
    await page.getByRole("main").getByText("Beta Server").click({ modifiers: ["ControlOrMeta"] })
    await expect(page.getByRole("toolbar", { name: "Selected servers" }).getByRole("button")).toHaveText(["Start", "Stop", "Restart", ""])
  })

  test("Settings only has the language and the account", async ({ page }) => {
    await as(page, "operator", { "*": ["control"] })
    await page.goto("/")
    await page.getByRole("button", { name: "Settings", exact: true }).click()
    await expect(page.getByTestId("settings-tabs").getByRole("button")).toHaveText(["Language", "Account"])
    await expect(page.getByText("Logged in as kim")).toBeVisible()
    await expect(page.getByRole("button", { name: "Save Settings" })).toHaveCount(0)
  })

  test("someone without a server is told why there's nothing", async ({ page }) => {
    await as(page, "operator", {})
    await page.goto("/")
    await expect(page.getByText("hasn't given you access to a server yet")).toBeVisible()
    await expect(page.getByRole("button", { name: "Add Instance" })).toHaveCount(0)
  })

  test("Console view falls back to the panel where there's no tab to show", async ({ page }) => {
    await as(page, "operator", { alpha: ["control"], beta: ["backups"] }, "console")
    await page.goto("/")
    await expect(panel(page).getByRole("button", { name: "Start" })).toBeVisible()
    await expect(page.getByTestId("console-view")).toHaveCount(0)
    await page.getByRole("main").getByText("Beta Server").click()
    await expect(page.getByRole("tab")).toHaveText(["Backups"])
  })

  test("a refusal shows what changed", async ({ page, errors }) => {
    errors.expect(FORBIDDEN, /You don't have permission/)
    await as(page, "operator", { alpha: ["control"] })
    await page.goto("/")
    await panel(page).getByRole("button", { name: "Start" }).waitFor()
    await as(page, "viewer", { alpha: [] })
    await page.route("**/api/instances/alpha/start", (route) => route.fulfill({ status: 403, json: { detail: "You don't have permission to do this." } }))
    await panel(page).getByRole("button", { name: "Start" }).click()
    await expect(page.getByText("You don't have permission to do this.")).toBeVisible()
    await expect(panel(page).getByRole("button", { name: "Start" })).toHaveCount(0)
  })

  test("a server that's taken away goes, and nothing asks for it anymore", async ({ page, errors }) => {
    errors.expect(FORBIDDEN)
    await as(page, "operator", { alpha: ["files"], beta: ["control"] })
    await page.goto("/")
    await panel(page).getByRole("button", { name: "Edit", exact: true }).click()
    await page.getByRole("dialog", { name: "Editing: Alpha Server" }).waitFor()
    const asked = await as(page, "operator", { beta: ["control"] })
    let refused = 0
    await page.route("**/api/instances/alpha/**", (route) => { refused++; return route.fulfill({ status: 403, json: { detail: "No" } }) })
    // The open window asks for the status every few seconds
    await expect(panel(page).getByRole("heading", { name: "Beta Server" })).toBeVisible({ timeout: 15_000 })
    await expect(page.getByRole("dialog")).toHaveCount(0)
    await expect(page.getByText("Alpha Server")).toHaveCount(0)
    expect(asked).toContain("GET /api/groups")
    const before = refused
    await page.waitForTimeout(3500)
    expect(refused).toBe(before)
  })

  test("the Edit window closes when nothing in it is allowed anymore", async ({ page, errors }) => {
    errors.expect(FORBIDDEN, /Failed to fetch files/)
    await as(page, "operator", { alpha: ["files"] })
    await page.goto("/")
    await panel(page).getByRole("button", { name: "Edit", exact: true }).click()
    const window = page.getByRole("dialog", { name: "Editing: Alpha Server" })
    await window.waitFor()
    await as(page, "viewer", { alpha: [] })
    await page.route("**/api/instances/alpha/files**", (route) => route.fulfill({ status: 403, json: { detail: "No" } }))
    await window.getByTitle("Refresh", { exact: false }).first().click()
    await expect(window).toHaveCount(0)
    // Nor is there an empty strip where the actions were
    const details = panel(page).getByText("Version", { exact: true })
    const above = panel(page).getByRole("heading", { name: "Alpha Server" })
    expect((await details.boundingBox())!.y - (await above.boundingBox())!.y).toBeLessThan(330)
  })

  test("without Start and stop, saving doesn't restart and a rollback that must stop the server is off", async ({ page }) => {
    await running(page, { pending_snapshot: { name: "a.zip", reason: "Before an update", created: 1 } })
    await page.route("**/api/instances/*/config", (route) => route.fulfill({ json: { image: "itzg/minecraft-server", environment: { VERSION: "1.21.4" }, restart_policy: "always" } }))
    const asked = await as(page, "operator", { "*": ["configure", "backups"] })
    await page.goto("/")
    await expect(panel(page).getByRole("button", { name: "Restore previous state" })).toBeDisabled()
    await expect(panel(page).getByText("The server has to be stopped first")).toBeVisible()
    await panel(page).getByRole("button", { name: "Edit", exact: true }).click()
    const window = page.getByRole("dialog", { name: "Editing: Alpha Server" })
    await window.locator(".modal-nav").getByRole("button", { name: "Configuration" }).click()
    await window.getByLabel("Restart automatically").selectOption("on-failure")
    await window.getByRole("button", { name: "Save Changes" }).click()
    const question = page.getByRole("alertdialog")
    await expect(question).toContainText("the next time the server starts")
    await question.getByRole("button", { name: "Save", exact: true }).click()
    await expect(page.getByText("Saved. Changes apply on next launch.")).toBeVisible()
    expect(asked).toContain("PUT /api/instances/alpha/config")
    expect(asked.filter((r) => /\/(restart|stop)$/.test(r))).toEqual([])
  })

  test("a backup can only be downloaded with Files", async ({ page }) => {
    const backup = { name: "world.zip", size: 1, created: 1792756800 }
    await page.route("**/api/instances/*/backups", (route) => route.fulfill({ json: { settings: { enabled: false, interval_hours: 24, keep: 5, snapshot_keep: 3, on_start: false }, backups: [backup], snapshots: [], worlds: ["world"], location: "" } }))
    await as(page, "operator", { alpha: ["backups"], beta: ["backups", "files"] }, "console")
    await page.goto("/")
    await expect(page.getByTitle("Delete backup")).toBeVisible()
    await expect(page.getByTitle("Download backup")).toHaveCount(0)
    await page.getByRole("main").getByText("Beta Server").click()
    await page.getByRole("tab", { name: "Backups" }).click()
    await expect(page.getByTitle("Download backup")).toBeVisible()
  })
})

test.describe("Managing users", () => {
  async function open(page: Page, users: object[] = [OWNER, KIM]) {
    const sent: { method: string; path: string; body: unknown }[] = []
    await page.route("**/api/auth/users**", async (route) => {
      const request = route.request(), method = request.method()
      if (method === "GET") return route.fulfill({ json: users })
      const path = new URL(request.url()).pathname
      sent.push({ method, path, body: request.postDataJSON() })
      if (method === "DELETE") { users.pop(); return route.fulfill({ json: { ok: true } }) }
      const user = { ...KIM, ...request.postDataJSON(), ...(method === "POST" ? { invited: true, invite_expires: 1893456000, code: "the-code" } : {}) }
      users.splice(1, 1, user)
      return route.fulfill({ json: user })
    })
    await page.goto("/")
    await page.getByRole("button", { name: "Settings", exact: true }).click()
    await page.getByTestId("settings-tabs").getByRole("button", { name: "Users" }).click()
    return sent
  }
  const list = (page: Page) => page.getByRole("list", { name: "Users" }).locator("> li")

  test("invites an operator for one server", async ({ page }) => {
    const sent = await open(page, [OWNER])
    await expect(list(page)).toHaveCount(1)
    await expect(list(page).getByRole("button")).toHaveCount(0)
    await page.getByRole("button", { name: "Invite User" }).click()
    await expect(page.getByLabel("Username")).toBeFocused()
    await page.keyboard.type("kim")
    // Starts and stops, and runs commands, unless changed
    const all = page.getByRole("group", { name: "What they can do on all servers" })
    await expect(all.getByRole("checkbox", { checked: true })).toHaveCount(2)
    await page.getByRole("radio", { name: "Only these servers" }).check()
    const create = page.getByRole("button", { name: "Create Invite Link" })
    await expect(create).toBeDisabled()
    await page.getByRole("checkbox", { name: "Beta Server" }).check()
    const beta = page.getByRole("group", { name: "What they can do on Beta Server" })
    await beta.getByRole("checkbox", { name: /^Console/ }).uncheck()
    await expect(page.getByText("run their own code")).toHaveCount(0)
    await beta.getByRole("checkbox", { name: /^Files/ }).check()
    await expect(page.getByText("run their own code")).toBeVisible()
    await create.click()
    await expect(page.getByLabel("Invite link", { exact: true }).getByRole("textbox")).toHaveValue(/^http:\/\/[^/]+\/#invite=the-code$/)
    expect(sent).toEqual([{ method: "POST", path: "/api/auth/users", body: { username: "kim", role: "operator", access: { beta: ["control", "files"] } } }])
    await expect(list(page).nth(1)).toContainText("The link works until")
    await page.getByRole("button", { name: "Done" }).click()
    await expect(page.getByRole("region", { name: "Invite link" })).toHaveCount(0)
  })

  test("a server can have the name of something every object has", async ({ page }) => {
    await page.route("**/api/instances", (route) => route.fulfill({ json: [{ id: "constructor", name: "Constructor", path: "", has_compose: false, status: "Valid", group: "" }] }))
    await open(page, [OWNER])
    await page.getByRole("button", { name: "Invite User" }).click()
    await page.getByRole("radio", { name: "Only these servers" }).check()
    const box = page.getByRole("checkbox", { name: "Constructor" })
    await expect(box).not.toBeChecked()
    await box.check()
    await expect(page.getByRole("group", { name: "What they can do on Constructor" }).getByRole("checkbox", { checked: true })).toHaveCount(2)
  })

  test("a taken name is said and what was entered stays", async ({ page, errors }) => {
    errors.expect(/409/)
    await open(page, [OWNER])
    await page.route("**/api/auth/users", (route) => route.fulfill({ status: 409, json: { detail: "There's already a user with this name." } }))
    await page.getByRole("button", { name: "Invite User" }).click()
    await page.getByLabel("Username").fill("admin")
    await page.getByRole("button", { name: "Create Invite Link" }).click()
    await expect(page.getByRole("alert")).toHaveText("There's already a user with this name.")
    await expect(page.getByLabel("Username")).toHaveValue("admin")
  })

  test("changes, resets and deletes a user", async ({ page }) => {
    const sent = await open(page)
    await expect(list(page).nth(1)).toContainText("Alpha Server: Start and stop")
    await page.getByRole("button", { name: "Edit kim" }).click()
    await page.getByRole("radio", { name: /^Viewer/ }).check()
    await expect(page.getByRole("group", { name: /What they can do/ })).toHaveCount(0)
    await page.getByRole("button", { name: "Save", exact: true }).click()
    await expect(list(page).nth(1)).toContainText("Viewer")

    await page.getByRole("button", { name: "Reset kim's password" }).click()
    await page.getByRole("button", { name: "Reset password", exact: true }).click()
    await expect(page.getByRole("textbox", { name: "Invite link" })).toHaveValue(/#invite=the-code$/)
    await page.getByRole("button", { name: "Delete kim" }).click()
    await page.getByRole("button", { name: "Delete user" }).click()
    await expect(list(page)).toHaveCount(1)
    await expect(page.getByRole("textbox", { name: "Invite link" })).toHaveCount(0)
    expect(sent.map((s) => `${s.method} ${s.path}`)).toEqual([
      `PUT /api/auth/users/${KIM.id}`, `POST /api/auth/users/${KIM.id}/reset`, `DELETE /api/auth/users/${KIM.id}`])
    expect(sent[0].body).toMatchObject({ role: "viewer" })
  })
})

test.describe("Invite link", () => {
  test("sets a password, logs in and goes from the address", async ({ page }) => {
    let accepted: unknown = null
    await page.route("**/api/auth/status", (route) => route.fulfill({ json: accepted
      ? { setup_required: false, authenticated: true, username: "kim", role: "viewer", access: { "*": [] } }
      : { setup_required: false, authenticated: false, username: null } }))
    await page.route("**/api/auth/invite", (route) => route.fulfill({ json: { username: "kim" } }))
    await page.route("**/api/auth/invite/accept", (route) => { accepted = route.request().postDataJSON(); return route.fulfill({ json: { ok: true } }) })
    await page.goto("/#invite=the-code")
    await expect(page.getByText("You log in as kim")).toBeVisible()
    await page.getByLabel("Password", { exact: true }).fill("battery staple")
    await page.getByLabel("Confirm password").fill("something else")
    await page.getByRole("button", { name: "Set password and log in" }).click()
    await expect(page.getByRole("alert")).toHaveText("Passwords don't match.")
    expect(accepted).toBeNull()
    await page.getByLabel("Confirm password").fill("battery staple")
    await page.getByRole("button", { name: "Set password and log in" }).click()
    await expect(page.getByRole("main").getByText("Alpha Server")).toBeVisible()
    expect(accepted).toEqual({ code: "the-code", password: "battery staple" })
    expect(new URL(page.url()).hash).toBe("")
  })

  test("says when it's used up, also in a tab that shows Isopod already", async ({ page, errors }) => {
    errors.expect(/404/)
    await page.route("**/api/auth/invite", (route) => route.fulfill({ status: 404, json: { detail: "This link isn't valid anymore." } }))
    await page.goto("/")
    await expect(page.getByRole("main").getByText("Alpha Server")).toBeVisible()
    await page.evaluate(() => { window.location.hash = "#invite=old" })
    await expect(page.getByRole("alert")).toHaveText("This link isn't valid anymore.")
    await page.getByRole("button", { name: "Back to the dashboard" }).click()
    await expect(page.getByRole("main").getByText("Alpha Server")).toBeVisible()
  })
})
