import { test, expect } from "./fixtures"

// Dashboard login (#143). The backend is mocked, so these tests check the dashboard's side:
// which screen it shows for each /api/auth/status answer, and what it sends.

const LOGGED_OUT = { setup_required: false, authenticated: false, username: null }
const LOGGED_IN = { setup_required: false, authenticated: true, username: "admin", role: "admin", access: {} }

// 401s are logged by the browser as failed resources; these tests cause them on purpose.
const UNAUTHORIZED = /status of 401/

test.describe("Login", () => {
  test("first run asks for the setup code and an admin account, then opens the dashboard", async ({ page, errors }) => {
    errors.expect(/status of 403/)
    let status = { setup_required: true, authenticated: false, username: null as string | null }
    let sent: { setup_code?: string } | null = null
    await page.route("**/api/auth/status", (route) => route.fulfill({ json: status }))
    await page.route("**/api/auth/setup", async (route) => {
      sent = route.request().postDataJSON()
      if (sent?.setup_code !== "7T7D-RFHR-PKDG") {
        return route.fulfill({ status: 403, json: { detail: "Wrong setup code. Run docker logs isopod on the machine running Isopod." } })
      }
      status = LOGGED_IN
      await route.fulfill({ json: { username: "admin" } })
    })

    await page.goto("/")
    await expect(page.getByRole("heading", { name: "Set up Isopod" })).toBeVisible()
    await expect(page.getByLabel("Setup code")).toBeFocused()
    await page.getByLabel("Setup code").fill("AAAA-AAAA-AAAA")
    await page.getByLabel("Username").fill("admin")
    await page.getByLabel("Password", { exact: true }).fill("correct horse")
    await page.getByLabel("Confirm password").fill("different")
    await page.getByRole("button", { name: "Create account" }).click()
    await expect(page.getByText("Passwords don't match.")).toBeVisible()
    expect(sent).toBeNull()

    await page.getByLabel("Confirm password").fill("correct horse")
    await page.getByRole("button", { name: "Create account" }).click()
    await expect(page.getByText(/Wrong setup code/)).toBeVisible()

    await page.getByLabel("Setup code").fill("  7T7D-RFHR-PKDG ")
    await page.getByRole("button", { name: "Create account" }).click()
    await expect(page.getByRole("main").getByText("Alpha Server")).toBeVisible()
    expect(sent).toEqual({ username: "admin", password: "correct horse", setup_code: "7T7D-RFHR-PKDG" })
  })

  test("logs in, shows a wrong password, and logs out", async ({ page, errors }) => {
    errors.expect(UNAUTHORIZED)
    let status: typeof LOGGED_OUT | typeof LOGGED_IN = LOGGED_OUT
    await page.route("**/api/auth/status", (route) => route.fulfill({ json: status }))
    await page.route("**/api/auth/login", async (route) => {
      const { password } = route.request().postDataJSON()
      if (password !== "correct horse") return route.fulfill({ status: 401, json: { detail: "Wrong username or password." } })
      status = LOGGED_IN
      await route.fulfill({ json: { username: "admin" } })
    })
    let loggedOut = false
    await page.route("**/api/auth/logout", async (route) => {
      loggedOut = true
      status = LOGGED_OUT
      await route.fulfill({ json: { ok: true } })
    })

    await page.goto("/")
    await expect(page.getByRole("heading", { name: "Log in to Isopod" })).toBeVisible()
    await expect(page.getByText("Alpha Server")).toHaveCount(0)

    await page.getByLabel("Username").fill("admin")
    await page.getByLabel("Password").fill("wrong")
    await page.getByRole("button", { name: "Log in" }).click()
    await expect(page.getByText("Wrong username or password.")).toBeVisible()

    await page.getByLabel("Password").fill("correct horse")
    await page.getByRole("button", { name: "Log in" }).click()
    await expect(page.getByRole("main").getByText("Alpha Server")).toBeVisible()

    await page.getByRole("button", { name: "Settings", exact: true }).click()
    await page.getByRole("button", { name: "Account" }).click()
    await expect(page.getByText("Logged in as admin")).toBeVisible()
    await page.getByRole("button", { name: "Log out" }).click()
    await expect(page.getByRole("heading", { name: "Log in to Isopod" })).toBeVisible()
    expect(loggedOut).toBe(true)
  })

  test("Settings lists the active logins and signs others out", async ({ page }) => {
    const login = (id: string, device: string, extra = {}) => ({ id, device, created: 1766000000, last_used: 1766300000, current: false, ...extra })
    let logins = [login("a1", "Firefox on Windows", { current: true }), login("b2", "Safari on iPhone"), login("c3", "Unknown device", { last_used: null }), login("d4", "Chrome on Linux")]
    const calls: string[] = []
    await page.route("**/api/auth/sessions**", (route) => route.fulfill({ json: logins }))
    await page.route("**/api/auth/sessions/*", (route) => {
      const id = new URL(route.request().url()).pathname.split("/").pop()!
      calls.push(`${route.request().method()} ${id}`)
      logins = logins.filter((l) => l.current || (id !== "end-others" && l.id !== id))
      return route.fulfill({ json: { ok: true } })
    })
    await page.goto("/")
    await page.getByRole("button", { name: "Settings", exact: true }).click()
    await page.getByRole("button", { name: "Account" }).click()
    const list = page.getByRole("region", { name: "Active logins" })
    await expect(list.getByRole("listitem")).toHaveCount(4)
    await expect(list.getByRole("listitem").filter({ hasText: "Firefox on Windows" })).toContainText("This browser")
    await expect(list.getByRole("listitem").filter({ hasText: "Firefox on Windows" }).getByRole("button")).toHaveCount(0)
    await expect(list.getByRole("listitem").filter({ hasText: "Unknown device" })).toContainText("Not used since the last update")

    // In a narrow window, buttons move below the text instead of over it or out of the card
    await page.setViewportSize({ width: 500, height: 800 })
    const row = list.getByRole("listitem").filter({ hasText: "Safari on iPhone" })
    const [card, all, one, text] = await Promise.all([list, list.getByRole("button", { name: "Sign out everywhere else" }),
      row.getByRole("button"), row.getByText(/Last used/)].map(async (l) => (await l.boundingBox())!))
    expect(all.x + all.width).toBeLessThanOrEqual(card.x + card.width)
    expect(one.x + one.width).toBeLessThanOrEqual(card.x + card.width)
    expect(one.x >= text.x + text.width || one.y >= text.y + text.height).toBe(true)
    await page.setViewportSize({ width: 1280, height: 720 })

    await list.getByRole("button", { name: "Sign out Safari on iPhone" }).click()
    await expect(list.getByRole("listitem")).toHaveCount(3)
    await list.getByRole("button", { name: "Sign out everywhere else" }).click()
    await expect(list.getByRole("listitem")).toHaveCount(1)
    await expect(list.getByRole("button")).toHaveCount(0)
    expect(calls).toEqual(["DELETE b2", "POST end-others"])
  })

  test("a list of logins that doesn't load can be retried", async ({ page, errors }) => {
    errors.expect(/status of 503/)
    let broken = true
    await page.route("**/api/auth/sessions", (route) => broken
      ? route.fulfill({ status: 503, json: { detail: "Can't read the login file." } })
      : route.fulfill({ json: [{ id: "a1", device: "Firefox on Windows", created: 1766000000, last_used: 1766300000, current: true }] }))
    await page.goto("/")
    await page.getByRole("button", { name: "Settings", exact: true }).click()
    await page.getByRole("button", { name: "Account" }).click()
    await expect(page.getByText("Can't read the login file.")).toBeVisible()
    broken = false
    await page.getByRole("button", { name: "Retry" }).click()
    await expect(page.getByText("This browser")).toBeVisible()
    await expect(page.getByText("Can't read the login file.")).toHaveCount(0)
  })

  test("a console refused because its login ended shows the login screen", async ({ page, errors }) => {
    errors.expect(UNAUTHORIZED, /EventSource/)
    await page.goto("/")
    await page.getByText("Alpha Server").first().click()
    await expect(page.getByRole("button", { name: "Edit" }).first()).toBeVisible()
    await page.route("**/console/stream", (route) => route.fulfill({ status: 401, json: { detail: "Not logged in." } }))
    await page.route("**/api/instances", (route) => route.fulfill({ status: 401, json: { detail: "Not logged in." } }))
    await page.getByRole("button", { name: "Edit" }).first().click()
    await expect(page.getByRole("heading", { name: "Log in to Isopod" })).toBeVisible()
  })

  test("an API call rejected as unauthenticated returns to the login screen", async ({ page, errors }) => {
    errors.expect(UNAUTHORIZED)
    await page.goto("/")
    await expect(page.getByRole("main").getByText("Alpha Server")).toBeVisible()

    // The session expires or is revoked: the backend starts answering 401
    await page.route("**/api/instances", (route) => route.fulfill({ status: 401, json: { detail: "Not logged in." } }))
    await page.evaluate(() => fetch("/api/instances"))
    await expect(page.getByRole("heading", { name: "Log in to Isopod" })).toBeVisible()
  })
})
