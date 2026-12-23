import { test, expect, MOCK_INSTANCES } from "./fixtures"
import type { Page, Route } from "@playwright/test"

// Records POSTs to an instance action endpoint (start, stop, kill, rename...) and answers ok.
function recordPosts(page: Page, pattern: string) {
  const bodies: unknown[] = []
  page.route(pattern, (route: Route) => {
    if (route.request().method() !== "POST") return route.fallback()
    bodies.push(route.request().postDataJSON())
    return route.fulfill({ json: { id: "alpha" } })
  })
  return bodies
}

async function openDashboard(page: Page) {
  await page.goto("/")
  await expect(page.getByRole("main").getByText("Alpha Server")).toBeVisible()
}

const sidebar = (page: Page) => page.locator("aside")

test.describe("Sidebar actions on a stopped server", () => {
  test.beforeEach(async ({ page }) => {
    await openDashboard(page)
    await page.getByRole("main").getByText("Alpha Server").click()
  })

  test("Start starts the server and shows it starting", async ({ page }) => {
    const starts = recordPosts(page, "**/api/instances/alpha/start")
    await sidebar(page).getByRole("button", { name: "Start" }).click()
    await expect.poll(() => starts.length).toBe(1)
    await expect(sidebar(page).getByText("Starting...").first()).toBeVisible()
  })

  test("a failed start explains why", async ({ page, errors }) => {
    errors.expect(/Failed to load resource/, /Port 25565 is taken/)
    await page.route("**/api/instances/alpha/start", (route) =>
      route.fulfill({ status: 409, json: { detail: "Port 25565 is taken" } }),
    )
    await sidebar(page).getByRole("button", { name: "Start" }).click()
    await expect(page.getByText("Start Error: Port 25565 is taken")).toBeVisible()
    await page.getByRole("button", { name: "OK" }).click()
  })

  test("a start that couldn't update the resource packs says so", async ({ page }) => {
    await page.route("**/api/instances/alpha/start", (route) =>
      route.fulfill({ json: { message: "Started", warning: "The resource packs weren't updated.\nfaithful: It was changed." } }),
    )
    await sidebar(page).getByRole("button", { name: "Start" }).click()
    await expect(page.getByText("Started with a Warning")).toBeVisible()
    await expect(page.getByText("faithful: It was changed.")).toBeVisible()
    await page.getByRole("button", { name: "OK" }).click()
  })

  test("Stop during a long start calls it off without an error", async ({ page, errors }) => {
    errors.expect(/Failed to load resource/)
    let starting: Route | undefined
    await page.route("**/api/instances/alpha/start", (route) => { starting = route })
    await page.route("**/api/instances/alpha/stop", async (route) => {
      await starting?.fulfill({ status: 409, headers: { "X-Isopod-Interrupted": "start" }, json: { detail: "The start was called off by a newer request." } })
      return route.fulfill({ json: { message: "Stopped" } })
    })
    await sidebar(page).getByRole("button", { name: "Start" }).click()
    await sidebar(page).getByRole("button", { name: "Stop" }).click()
    await expect(sidebar(page).getByRole("button", { name: "Start" })).toBeVisible()
    // The status refresh after a stop
    await expect(sidebar(page).getByText("Stopping...")).toHaveCount(0)
    await expect(page.getByText("Start Error")).toHaveCount(0)
  })

  test("Edit opens the Edit window on the Console tab", async ({ page }) => {
    await sidebar(page).getByRole("button", { name: "Edit" }).click()
    await expect(page.getByRole("heading", { name: "Editing: Alpha Server" })).toBeVisible()
    await expect(page.getByRole("textbox", { name: "Console command" })).toBeVisible()
  })

  test("Files opens the Edit window on the Files tab", async ({ page }) => {
    await sidebar(page).getByRole("button", { name: "Files", exact: true }).click()
    await expect(page.getByTitle("New Folder")).toBeVisible()
  })

  test("Delete asks first, and Cancel keeps the instance", async ({ page }) => {
    let deletes = 0
    await page.route("**/api/instances/alpha", (route) => {
      if (route.request().method() !== "DELETE") return route.fallback()
      deletes++
      return route.fulfill({ json: {} })
    })
    await sidebar(page).getByRole("button", { name: "Delete" }).click()
    await expect(page.getByRole("heading", { name: "Delete Alpha Server?" })).toBeVisible()
    await page.getByRole("button", { name: "Cancel" }).click()
    expect(deletes).toBe(0)

    await sidebar(page).getByRole("button", { name: "Delete" }).click()
    await page.getByRole("dialog").getByRole("button", { name: "Delete" }).click()
    await expect.poll(() => deletes).toBe(1)
    await expect(page.getByText("Select an instance to view actions and details.")).toBeVisible()
  })

  test("Export lets you choose what to include and downloads the archive", async ({ page }) => {
    let exportUrl = ""
    let ready = () => {}
    const prepared = new Promise<void>((resolve) => { ready = resolve })
    await page.route(/\/api\/instances\/alpha\/export\?/, async (route) => {
      expect(route.request().method()).toBe("POST")
      exportUrl = route.request().url()
      await prepared
      return route.fulfill({ json: { download: "/api/instances/alpha/export/token" } })
    })
    await page.route("**/api/instances/alpha/export/token", (route) =>
      route.fulfill({ body: "PK", headers: { "Content-Disposition": 'attachment; filename="Alpha Server.zip"' } }))
    await sidebar(page).getByRole("button", { name: "Export" }).click()
    await expect(page.getByText("Export Instance")).toBeVisible()
    await page.getByText("Mods", { exact: true }).click()
    await page.getByText("Server Logs", { exact: true }).click()
    await page.getByRole("button", { name: "Export" }).last().click()

    await expect.poll(() => exportUrl).not.toBe("")
    const params = new URL(exportUrl).searchParams
    expect(Object.fromEntries(params)).toEqual({ world: "true", mods: "false", configs: "true", plugins: "true", logs: "true" })

    // The dialog says it's working on it, and a stray Escape doesn't call it off
    await expect(page.getByRole("button", { name: "Preparing…" })).toBeDisabled()
    await page.keyboard.press("Escape")
    await expect(page.getByText(/Preparing the export/)).toBeVisible()
    const download = page.waitForEvent("download")
    ready()
    expect((await download).suggestedFilename()).toBe("Alpha Server.zip")
    await expect(page.getByText("Export Instance")).toBeHidden()
  })

  test("a failed export says why and stays in the dashboard", async ({ page, errors }) => {
    errors.expect(/Failed to load resource/)
    await page.route(/\/api\/instances\/alpha\/export\?/, (route) =>
      route.fulfill({ status: 500, json: { detail: "Couldn't export the server: No space left on device" } }))
    await sidebar(page).getByRole("button", { name: "Export" }).click()
    await page.getByRole("button", { name: "Export" }).last().click()
    await expect(page.getByText("Couldn't export the server: No space left on device")).toBeVisible()
    await page.getByRole("button", { name: "OK" }).click()
    // The choices are still there to try again
    await expect(page.getByText("Export Instance")).toBeVisible()
    await expect(page.getByRole("button", { name: "Export" }).last()).toBeEnabled()
  })

  test("Cancel calls off an export that is being prepared", async ({ page, errors }) => {
    errors.expect(/Failed to load resource/)
    await page.route(/\/api\/instances\/alpha\/export\?/, () => {})
    await sidebar(page).getByRole("button", { name: "Export" }).click()
    const aborted = page.waitForEvent("requestfailed", (req) => req.url().includes("/export?"))
    await page.getByRole("button", { name: "Export" }).last().click()
    await expect(page.getByRole("button", { name: "Preparing…" })).toBeVisible()
    await page.getByRole("button", { name: "Cancel" }).click()
    await aborted
    await expect(page.getByText("Export Instance")).toBeHidden()
    await expect(page.getByText("Export Failed")).toHaveCount(0)
    await sidebar(page).getByRole("button", { name: "Export" }).click()
    await expect(page.getByRole("button", { name: "Export" }).last()).toBeEnabled()
  })

  test("Export Cancel closes without downloading", async ({ page }) => {
    await sidebar(page).getByRole("button", { name: "Export" }).click()
    await page.getByRole("button", { name: "Cancel" }).click()
    await expect(page.getByText("Export Instance")).toBeHidden()
  })

  test("clicking the icon asks for an image and uploads it", async ({ page }) => {
    let uploaded = false
    await page.route("**/api/instances/alpha/icon", (route) => {
      uploaded = true
      return route.fulfill({ json: {} })
    })
    const chooser = page.waitForEvent("filechooser")
    await sidebar(page).getByTitle("Click to change icon").click()
    await (await chooser).setFiles({ name: "icon.png", mimeType: "image/png", buffer: Buffer.from("png") })
    await expect.poll(() => uploaded).toBe(true)
  })
})

test.describe("Sidebar actions on a running server", () => {
  test.beforeEach(async ({ page }) => {
    await page.route("**/api/instances/*/status", (route) =>
      route.fulfill({ json: { instance_id: "alpha", is_running: true, is_ready: true, containers: [] } }),
    )
    await page.route("**/api/instances", (route) =>
      route.fulfill({ json: MOCK_INSTANCES.map((inst) => ({ ...inst, has_compose: true })) }),
    )
    await openDashboard(page)
    await page.getByRole("main").getByText("Alpha Server").click()
  })

  test("Stop sends a safe stop", async ({ page }) => {
    const stops = recordPosts(page, "**/api/instances/alpha/stop")
    await sidebar(page).getByRole("button", { name: "Stop" }).click()
    await expect.poll(() => stops.length).toBe(1)
  })

  test("Restart is one request, so it doesn't need the tab to stay open", async ({ page }) => {
    const calls: string[] = []
    for (const action of ["stop", "start", "restart"]) {
      await page.route(`**/api/instances/alpha/${action}`, (route) => {
        calls.push(action)
        return route.fulfill({ json: {} })
      })
    }
    await sidebar(page).getByRole("button", { name: "Restart" }).click()
    await expect.poll(() => calls).toEqual(["restart"])
  })

  test("Force Kill asks for confirmation before killing", async ({ page }) => {
    const kills = recordPosts(page, "**/api/instances/alpha/kill")
    await sidebar(page).getByRole("button", { name: "Force Kill" }).click()
    await expect(page.getByText("Are you sure you want to forcefully kill this server?")).toBeVisible()
    await page.getByRole("button", { name: "Cancel" }).click()
    expect(kills).toHaveLength(0)

    await sidebar(page).getByRole("button", { name: "Force Kill" }).click()
    await page.getByRole("alertdialog").getByRole("button", { name: "Force kill", exact: true }).click()
    await expect.poll(() => kills.length).toBe(1)
  })

  test("the sidebar and Edit footer offer the same controls", async ({ page }) => {
    const footer = page.getByRole("region", { name: "Server controls" })
    await sidebar(page).getByRole("button", { name: "Edit" }).click()
    for (const name of ["Restart", "Stop", "Force Kill"]) {
      await expect(sidebar(page).getByRole("button", { name, exact: true })).toBeAttached()
      await expect(footer.getByRole("button", { name, exact: true })).toBeVisible()
    }
  })

  for (const action of ["Stop", "Force Kill", "Restart"]) {
    test(`${action} shows an indeterminate bar with no percentage`, async ({ page }) => {
      // Never answers, so the server stays mid-transition.
      await page.route(/\/api\/instances\/alpha\/(stop|kill)$/, () => {})
      await sidebar(page).getByRole("button", { name: action, exact: true }).click()
      if (action === "Force Kill") await page.getByRole("alertdialog").getByRole("button", { name: "Force kill", exact: true }).click()
      const bar = sidebar(page).getByRole("progressbar")
      await expect(bar).toBeVisible()
      await expect(bar).not.toHaveAttribute("aria-valuenow")
      await expect(sidebar(page).getByText(/\d+%$/)).toHaveCount(0)
    })
  }

  test("a status check Docker can't answer keeps the last known status", async ({ page, errors }) => {
    errors.expect(/Failed to load resource/)
    await expect(sidebar(page).getByText("Online").first()).toBeVisible()
    let refused = 0
    await page.route("**/api/instances/*/status", (route) => {
      refused++
      return route.fulfill({ status: 504, json: { detail: "Docker didn't answer in time while checking server status." } })
    })
    await sidebar(page).getByRole("button", { name: "Edit" }).click()
    await expect.poll(() => refused).toBeGreaterThan(0)
    await expect(sidebar(page).getByText("Online").first()).toBeAttached()
  })

  test("a percentage reported by the server is shown", async ({ page }) => {
    await page.route("**/api/instances/*/status", (route) =>
      route.fulfill({
        json: { instance_id: "alpha", is_running: true, is_ready: false, startup_status: "Loading mods...", startup_percent: 30, containers: [] },
      }),
    )
    await page.reload()
    await page.getByRole("main").getByText("Alpha Server").click()
    await expect(sidebar(page).getByRole("progressbar")).toHaveAttribute("aria-valuenow", "30")
    await expect(sidebar(page).getByText("30%")).toBeVisible()
  })
})

test.describe("Instance context menu", () => {
  const menu = (page: Page) => page.locator(".z-\\[1000\\]").filter({ hasText: "Rename" })

  test.beforeEach(async ({ page }) => {
    await page.route("**/api/groups", (route) => route.fulfill({ json: ["No group", "Survival"] }))
    await openDashboard(page)
    await page.getByRole("main").getByText("Alpha Server").click({ button: "right" })
    await expect(menu(page)).toBeVisible()
  })

  test("opens on right-click with the instance's name and selects it", async ({ page }) => {
    await expect(menu(page)).toContainText("Alpha Server")
    await expect(page.getByRole("heading", { name: "Alpha Server" })).toBeVisible()
  })

  test("clicking elsewhere closes it", async ({ page }) => {
    await page.getByRole("main").click({ position: { x: 5, y: 5 } })
    await expect(menu(page)).toBeHidden()
  })

  test("Rename sends the new name", async ({ page }) => {
    const renames = recordPosts(page, "**/api/instances/alpha/rename")
    await menu(page).getByRole("menuitem", { name: "Rename" }).click()
    const input = page.locator("#dialog-input")
    await expect(input).toHaveValue("Alpha Server")
    await input.fill("Renamed Server")
    await input.press("Enter")
    await expect.poll(() => renames).toEqual([{ name: "Renamed Server" }])
  })

  test("a refused rename explains why", async ({ page, errors }) => {
    errors.expect(/Failed to load resource/)
    await page.route("**/api/instances/alpha/rename", (route) =>
      route.fulfill({ status: 400, json: { detail: "Instance with that name already exists" } }),
    )
    await menu(page).getByRole("menuitem", { name: "Rename" }).click()
    await page.locator("#dialog-input").fill("Beta Server")
    await page.locator("#dialog-input").press("Enter")
    await expect(page.getByText("Instance with that name already exists")).toBeVisible()
  })

  test("Rename with the same name sends nothing", async ({ page }) => {
    const renames = recordPosts(page, "**/api/instances/alpha/rename")
    await menu(page).getByRole("menuitem", { name: "Rename" }).click()
    await page.getByRole("button", { name: "OK" }).click()
    await expect(page.locator("#dialog-input")).toHaveCount(0)
    expect(renames).toEqual([])
  })

  test("Change Group moves the server to the chosen group", async ({ page }) => {
    const moves = recordPosts(page, "**/api/instances/alpha/group")
    await menu(page).getByRole("menuitem", { name: "Change Group..." }).click()
    await page.locator("#dialog-select").selectOption("Survival")
    await page.getByRole("button", { name: "OK" }).click()
    await expect.poll(() => moves).toEqual([{ group: "Survival" }])
  })

  test("Change Group can create a new group", async ({ page }) => {
    const moves = recordPosts(page, "**/api/instances/alpha/group")
    await menu(page).getByRole("menuitem", { name: "Change Group..." }).click()
    await page.locator("#dialog-select").selectOption("+ New Group...")
    await page.getByRole("button", { name: "OK" }).click()
    await page.locator("#dialog-input").fill("Creative")
    await page.getByRole("button", { name: "OK" }).click()
    await expect.poll(() => moves).toEqual([{ group: "Creative" }])
  })

  test("Change Icon asks for an image", async ({ page }) => {
    const chooser = page.waitForEvent("filechooser")
    await menu(page).getByRole("menuitem", { name: "Change Icon" }).click()
    expect((await chooser).isMultiple()).toBe(false)
  })

  test("Start starts the server; Restart, Stop and Force Kill are disabled while it is offline", async ({ page }) => {
    const starts = recordPosts(page, "**/api/instances/alpha/start")
    await expect(menu(page).getByRole("menuitem", { name: "Restart" })).toBeDisabled()
    await expect(menu(page).getByRole("menuitem", { name: "Stop" })).toBeDisabled()
    await expect(menu(page).getByRole("menuitem", { name: "Force Kill" })).toBeDisabled()
    await menu(page).getByRole("menuitem", { name: "Start", exact: true }).click()
    await expect.poll(() => starts.length).toBe(1)
    await expect(menu(page)).toBeHidden()
  })

  test("Edit... opens the Edit window", async ({ page }) => {
    await menu(page).getByRole("menuitem", { name: "Edit..." }).click()
    await expect(page.getByRole("heading", { name: "Editing: Alpha Server" })).toBeVisible()
  })

  test("Files opens the instance's files", async ({ page }) => {
    await menu(page).getByRole("menuitem", { name: "Files", exact: true }).click()
    await expect(page.getByTitle("New Folder")).toBeVisible()
  })

  test("Export... opens the Export window", async ({ page }) => {
    await menu(page).getByRole("menuitem", { name: "Export..." }).click()
    await expect(page.getByText("Export Instance")).toBeVisible()
  })

  test("Duplicate suggests a name and creates the copy", async ({ page }) => {
    const copies = recordPosts(page, "**/api/instances/alpha/duplicate")
    await menu(page).getByRole("menuitem", { name: "Duplicate" }).click()
    await expect(page.locator("#dialog-input")).toHaveValue("Copy of Alpha Server")
    await page.getByRole("button", { name: "OK" }).click()
    await expect.poll(() => copies).toEqual([{ name: "Copy of Alpha Server" }])
  })

  test("Delete asks before deleting", async ({ page }) => {
    await menu(page).getByRole("menuitem", { name: "Delete" }).click()
    await expect(page.getByRole("heading", { name: "Delete Alpha Server?" })).toBeVisible()
  })
})

test.describe("Instance context menu on a running server", () => {
  test.beforeEach(async ({ page }) => {
    await page.route("**/api/instances/*/status", (route) =>
      route.fulfill({ json: { instance_id: "alpha", is_running: true, is_ready: true, containers: [] } }),
    )
    await page.route("**/api/instances", (route) =>
      route.fulfill({ json: MOCK_INSTANCES.map((inst) => ({ ...inst, has_compose: true })) }),
    )
    await openDashboard(page)
    await page.getByRole("main").getByText(MOCK_INSTANCES[0].name).click({ button: "right" })
  })

  test("Restart, Stop and Force Kill are offered, Start is disabled", async ({ page }) => {
    const stops = recordPosts(page, "**/api/instances/alpha/stop")
    const menu = page.locator(".z-\\[1000\\]").filter({ hasText: "Rename" })
    await expect(menu.getByRole("menuitem", { name: "Start", exact: true })).toBeDisabled()
    await expect(menu.getByRole("menuitem", { name: "Restart" })).toBeEnabled()
    await expect(menu.getByRole("menuitem", { name: "Force Kill" })).toBeEnabled()
    await menu.getByRole("menuitem", { name: "Stop" }).click()
    await expect.poll(() => stops.length).toBe(1)
  })

  test("Rename asks to stop the server first", async ({ page }) => {
    const renames = recordPosts(page, "**/api/instances/alpha/rename")
    const menu = page.locator(".z-\\[1000\\]").filter({ hasText: "Rename" })
    await expect(menu.getByRole("menuitem", { name: "Stop" })).toBeEnabled()
    await menu.getByRole("menuitem", { name: "Rename" }).click()
    await expect(page.getByText("Stop the server before renaming it.")).toBeVisible()
    await expect(page.locator("#dialog-input")).toHaveCount(0)
    expect(renames).toEqual([])
  })
})
