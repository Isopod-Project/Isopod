import { test, expect } from "./fixtures"

test("changing a mod on a running server says it needs a restart, until it's restarted or dismissed", async ({ page, errors }) => {
  const running = { instance_id: "alpha", is_running: true, is_ready: true, containers: [], type: "PAPER", version: "1.21" }
  let changed = false
  let enabled = true
  const calls: string[] = []
  await page.route("**/api/instances/*/status", (route) => route.fulfill({ json: { ...running, mods_changed: changed } }))
  await page.route("**/api/instances/*/config", (route) => route.fulfill({ json: { environment: { TYPE: "PAPER" }, image: "", port: 25565 } }))
  await page.route("**/api/instances/*/mods", (route) => route.fulfill({ json: [{ filename: enabled ? "a.jar" : "a.jar.disabled", id: "a", name: "Alpine", version: "1", enabled, size: 1, modified: 0, modified_str: "", source: "local" }] }))
  await page.route("**/api/instances/*/mods/toggle", (route) => {
    enabled = route.request().postDataJSON().enabled
    changed = true
    return route.fulfill({ json: {} })
  })
  await page.route("**/api/instances/*/mods/changed", (route) => {
    calls.push(route.request().method())
    changed = false
    return route.fulfill({ json: { dismissed: true } })
  })
  for (const action of ["stop", "start"]) {
    await page.route(`**/api/instances/*/${action}`, (route) => {
      calls.push(action)
      changed = false
      return route.fulfill({ json: {} })
    })
  }

  await page.goto("/")
  await page.getByText("Alpha Server").first().click()
  await page.getByRole("button", { name: "Edit" }).first().click()
  await page.getByRole("button", { name: "Plugins", exact: true }).click()
  const row = page.getByRole("row", { name: /Alpine/ })
  const notice = page.getByTestId("mods-changed")
  await expect(row).toBeVisible()
  await expect(notice).toHaveCount(0)

  await row.getByRole("checkbox").click()
  await expect(notice).toContainText("Restart to apply plugin changes")
  await notice.getByRole("button", { name: "Dismiss" }).click()
  await expect(notice).toHaveCount(0)

  await row.getByRole("checkbox").click()
  await notice.getByRole("button", { name: "Restart" }).click()
  await expect(notice).toHaveCount(0)
  await expect.poll(() => calls).toEqual(["DELETE", "stop", "start"])
  expect(errors.problems).toEqual([])
})
